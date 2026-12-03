"""runner.py —— 把「模型 + 执行体 + 信封」真正串成闭环（协议 §3 那条线）。

之前 `need: observe` 只写进了协议文本，执行体没有对应实现 —— 模型想看一眼现状时
没有合法出口，只能去输出 <tool_call>，把动作通道当汇报通道。这个文件补上那个出口。

一轮的形状：
    user(任务 + mandate + obs) → 模型 → 信封
      ├ need: observe <path>  → 执行体跑 observe，结果进下一轮 obs（不消耗 mut 步）
      ├ mut: <path> set <json> 或代码块 → act(默认 dry_run) → verify
      └ 其它 / 空 → 计入空转，连续 3 次 abort

执行体一律不接受 tool_call：抓到就当格式错误，按 quirks 的 retry_on_format_error 重试一次，
重试仍带 tool_call 就判 FAIL(E_ACTION_CHANNEL)。这样「谁来动文件」始终由协议决定。
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import build_system as bs
import envelope as E
import executor

OBS_RE = re.compile(r"^\s*-\s*need:\s*observe\s+(\S+)\s*$", re.M)
MUT_SET_RE = re.compile(r"^\s*-\s*mut:\s*(\S+?)#(\S+)\s+set\s+(\{.*\})\s*$", re.M)
# .py 的函数替换不写 set {}：源码来自 NOTE 后的代码块，pointer 就是函数名
# 不要求行尾：模型常顺手写成 `- mut: src/x.py#/func set {...}`（照搬配置文件的格式），
# 那也应当认，源码取 NOTE 后的代码块，`set {...}` 无视。
PY_MUT_RE = re.compile(r"^\s*-\s*mut:\s*(\S+\.py)#(/[\w.]+)", re.M)
ACTION_CHANNEL_RE = re.compile(r"<tool_call>|\"name\"\s*:\s*\"(observe|act|verify)\"")


@dataclass
class Turn:
    n: int
    kind: str                 # observe | mutate | empty | fmt_error
    verify: str = ""
    detail: str = ""
    obs: dict = field(default_factory=dict)
    applied: bool = False


@dataclass
class Result:
    turns: list[Turn] = field(default_factory=list)
    verify: str = "FAIL(E_NO_RUN)"
    obs_rounds: int = 0
    fmt_errors: int = 0
    aborted: str = ""
    # 每轮实际写盘的代码，按轮次顺序保留 —— 复盘「模型到底改了什么」只能靠它，
    # 光看 turns 的类型（mutate/empty）看不到内容。
    mutations: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.verify.startswith("PASS")

    def line(self) -> str:
        kinds = ",".join(t.kind for t in self.turns) or "-"
        return (f"turns={len(self.turns)} [{kinds}] obs_rounds={self.obs_rounds} "
                f"fmt_err={self.fmt_errors} verify={self.verify}"
                + (f" abort={self.aborted}" if self.aborted else ""))


def parse_need(text: str) -> list[str]:
    env = _safe_env(text)
    if env:
        return [m.group(1) for m in OBS_RE.finditer("\n".join(env.delta))]
    return [m.group(1) for m in OBS_RE.finditer(text)]


def _clean_func(name: str) -> str:
    """把 `#/stack` 和 `#stack` 统一成 `stack`。

    实测模型两种写法都会用：`- mut: src/coupon.py#/stack` 与 `#stack`。
    只认后者会把合法请求记成 unsupported（g16 因此白丢两轮）。
    """
    return name.lstrip("/")


def parse_mut_set(text: str) -> list[tuple[str, str, dict]]:
    env = _safe_env(text)
    body = "\n".join(env.delta) if env else text
    out = []
    for m in PY_MUT_RE.finditer(body):
        out.append((m.group(1), m.group(2), {}))
    for m in MUT_SET_RE.finditer(body):
        try:
            out.append((m.group(1), m.group(2), json.loads(m.group(3))))
        except json.JSONDecodeError:
            continue
    return out


def extract_any_code(text: str) -> str:
    """提取任意代码块，不要求含 def。

    用于 docstring：任务说「补 docstring」时模型会给一段字符串，
    extract_code 因为找不到 def 返回空，把正确意图判成 no_code（实测 g16 两次）。
    """
    blocks = re.findall(r"^```(?:\w+)?[ \t]*\n(.*?)^```", text, re.S | re.M)
    return max(blocks, key=len) if blocks else ""


def extract_code(text: str) -> str:
    blocks = re.findall(r"^```(?:\w+)?[ \t]*\n(.*?)^```", text, re.S | re.M)
    good = [b for b in blocks if re.search(r"^(def |class )", b, re.M)]
    return max(good, key=len) if good else ""


def _safe_env(text: str) -> E.Envelope | None:
    try:
        return E.parse(text)
    except Exception:
        return None


def has_action_channel(text: str) -> bool:
    """模型绕过信封直接调工具：协议不允许，执行体不执行。"""
    return bool(ACTION_CHANNEL_RE.search(text)) and _safe_env(text) is None


def invalid_envelope(text: str) -> str:
    """信封格式违规的原因；空串表示没问题。

    E_EMPTY_OK：s=ok 但 DELTA 与 artifacts 都空。模型被封掉 tool_call 后会退化成这种
    「合规的空转」——字面全部合规，但什么都没做。比 tool_call 更隐蔽，必须单独拦。
    """
    if has_action_channel(text):
        return "E_ACTION_CHANNEL"
    env = _safe_env(text)
    if env is None:
        return "E_UNPARSABLE"
    if env.s == "ok" and not env.delta and not env.artifacts:
        return "E_EMPTY_OK"
    return ""


def set_json_pointer(path: Path, pointer: str, value) -> None:
    """极简 JSON pointer set：只支持对象路径 /a/b/c，够 ui.json 这类配置用。"""
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    keys = [k for k in pointer.strip("/").split("/") if k]
    cur = data
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    cur[keys[-1]] = value
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def drive(*, root: str | Path, task: str, ir: dict, mandate: dict, slot: str,
          call, test_path: str, model: str = "deepseek-flash", max_turns: int = 6,
          budget: int = 5000, dry_run: bool = False) -> Result:
    """跑一轮完整闭环。call(system, user, max_tokens) -> {"text": ...} 由调用方注入（便于离线测）。"""
    root = Path(root)
    worker = executor.Worker(root, mandate)
    system = bs.build_system(slot).decode("utf-8")
    quirk = E.quirk(model)
    retries = int(quirk.get("retry_on_format_error", 1))
    res = Result()
    obs_ctx: dict = {}
    expand: dict = {}          # target -> 展开正文，每轮只保留最新一次
    last_verify: dict = {}
    empty_streak = 0
    used_retry = 0

    # effective 只数「有效轮」：bad_source（模型写了违规代码）回填后原地重试，
    # 不消耗预算。实测加了改动范围检查后，bad_source 会占掉一半轮次，
    # 导致检查的收益被轮次成本吃掉（g16 2/3→1/3）。
    # 防死循环：bad_retry 超过 MAX_BAD_RETRY 就中止。
    n = 0
    effective = 0
    bad_retry = 0
    while effective < max_turns:
        n += 1
        effective += 1
        # 只把真正的观测目标放进 obs；以 __ 开头的都是 runner 内部状态
        # （__same__ 计数、__error__ 回填、__refuse__ 标记）。
        # 原写法只排除 __same__，其余内部键会被当成 target 一起发给模型。
        ctx = {k: v for k, v in obs_ctx.items() if not k.startswith("__")}
        ctx_delta: dict = {}
        if ctx:
            ctx_delta["obs"] = ctx
        if last_verify:
            ctx_delta["verify"] = last_verify      # 上一轮测挂了什么，比「你错了」有用
        if expand:
            # 展开正文放段尾，不占 obs 的位置。
            # 注意：必须取 expand 的**值**。原写法 list(expand) 只给出键（路径名），
            # 模型永远收不到正文 —— 实测 g12 第 7 轮自述「obs 只有 exists/lines/sha」，
            # 于是它只能猜分支名，把 amount/threshold 写成 flat/ship。
            ctx_delta["delta"] = [expand[k] for k in expand]
        if obs_ctx.get("__refuse__"):
            ctx_delta["refuse"] = obs_ctx.pop("__refuse__")
        if obs_ctx.get("__error__"):
            ctx_delta["error"] = obs_ctx.pop("__error__")
        user = bs.build_user({**ir, "task": task}, ctx_delta or None)
        # 超大文件禁止整份重写：模型写不完全部（185 行实测输出被预算截断，函数直接丢）。
        # 这条住 user，不进 system —— system 段字节锁定的红线不动。
        big = [(t_, v_.get("lines", 0)) for t_, v_ in ctx.items()
               if isinstance(v_, dict) and v_.get("lines", 0) > BIG_FILE_LINES]
        if big:
            t_, n_ = big[0]
            user += (f"\n# 编辑方式（强制）\n{t_} 有 {n_} 行，禁止整份重写。"
                     f"只允许 DELTA 写 `- mut: {t_}#/<函数名>`，代码块只放那一个函数的完整源码。\n")
        if obs_ctx.get("__same__"):
            blocked = [k for k, v in obs_ctx["__same__"].items() if v > 1]
            if blocked:
                user += ("\n# 约束\n已观察过 " + ", ".join(blocked) +
                         "：本轮禁止再写 need: observe，必须给出 mut 或完整代码块。")
        out = call(system, user, budget)
        text = out.get("text", "")
        bad = invalid_envelope(text)
        res.fmt_errors += int(bool(bad))

        if bad:
            hints = {
                "E_ACTION_CHANNEL": "你输出了 tool_call。禁止调用工具：需要观察写 need: observe <path>，"
                                    "需要改动写 mut: 或代码块。",
                "E_EMPTY_OK": "你的信封 s=ok 却没有 DELTA 也没有 artifacts，这自相矛盾。"
                              "要么本轮产出 mut/代码块，要么把 s 改成 partial 或 need 并写明缺什么。",
                "E_UNPARSABLE": "输出不是三区信封，请逐字照抄模板的 META 七行。",
            }
            if used_retry < retries:
                used_retry += 1
                res.turns.append(Turn(n, "fmt_error", detail=bad))
                out = call(system, user + "\n# 上一轮违规\n" + hints[bad], budget)
                text = out.get("text", "")
                bad = invalid_envelope(text)
                if bad:
                    res.aborted = bad
                    res.verify = f"FAIL({bad})"
                    res.turns.append(Turn(n, "fmt_error", detail=f"重试仍违规 {bad}"))
                    return res
            else:
                res.aborted = bad
                res.verify = f"FAIL({bad})"
                return res

        needs = parse_need(text)
        if needs and not extract_code(text):
            same = obs_ctx.get("__same__", {}).get(needs[0], 0) + 1
            obs_ctx.setdefault("__same__", {})[needs[0]] = same
            if same > int(quirk.get("observe_repeat", 2)):
                # 硬上限：同一目标观察满 2 次后**不再执行 observe**。
                # 原实现拦完还是执行了（"观察循环"只是换个名字），实测 g16 连观察 5 轮，
                # 预算全烧在观察上，动手时只剩 2 轮。
                refuse_target = needs[0]
                obs_ctx["__refuse__"] = refuse_target
                res.turns.append(Turn(n, "observe_refused",
                                      detail=f"{refuse_target} 已观察 {same - 1} 次，本轮不再观察；"
                                             f"必须给出 mut 或说明做不了"))
                if same > 2 * int(quirk.get("observe_repeat", 2)):
                    res.aborted = "E_OBSERVE_LOOP"
                    res.verify = "FAIL(E_OBSERVE_LOOP)"
                    return res
                empty_streak += 1
                continue
            for target in needs:
                o = worker.observe(target, detail=_should_detail(obs_ctx, target))
                obs_ctx[target] = _obs_ctx(o, root / target)
                if o.text:
                    expand[target] = o.text
            res.obs_rounds += 1
            empty_streak = 0
            res.turns.append(Turn(n, "observe", obs=dict(obs_ctx)))
            continue

        code = extract_code(text)
        muts = parse_mut_set(text)
        if not code and not muts:
            # 写了 mut 但一行都解析不出来 = 格式错，不是「什么都没写」。
            # 这两种回填给模型的话术完全不同：格式错要告诉他正确写法，空的要催他输出。
            if re.search(r"^\s*-\s*mut:", text, re.M):
                res.turns.append(Turn(n, "bad_mut_form",
                                      detail="mut 行解析不出目标。正确写法："
                                             "`- mut: src/x.py#/func` 或 `- mut: cfg.json#/a/b set 1`"))
                continue
            empty_streak += 1
            res.turns.append(Turn(n, "empty", detail="无 mut / 无代码块"))
            if empty_streak >= 3:
                res.aborted = "E_EMPTY_DELTA"
                res.verify = "FAIL(E_EMPTY_DELTA)"
                return res
            continue

        cfg_muts = [(p_, ptr, v) for p_, ptr, v in muts
                    if p_.endswith((".json", ".yaml", ".yml"))]
        # 源码的按函数局部替换：mut: src/x.py#/func_name + NOTE 后的代码块。
        # 大文件整份重写会被输出预算截断（L4 实测 185 行两组都丢 load_protocol），
        # 局部替换把「写多少」从文件大小解耦成函数大小。
        py_muts = [(p_, ptr, v) for p_, ptr, v in muts
                   if p_.endswith(".py") and ptr.startswith("/")]
        if not code and not cfg_muts and not py_muts:
            empty_streak += 1
            res.turns.append(Turn(n, "bad_mut_form",
                                  detail=f"不认识的 mut 形式（code={len(code)}B）。"
                                         f"只支持 <path>.py#<func> 或 <path>#<jsonptr> set <json>，"
                                         f"源码改动必须附 ```python 代码块"))
            if empty_streak >= 3:
                res.aborted = "E_UNSUPPORTED"
                res.verify = "FAIL(E_UNSUPPORTED)"
                return res
            continue

        applied_any = False
        if code or py_muts:
            res.mutations.append({"turn": n, "code": code,
                                  "targets": [f"{p_}#{ptr}" for p_, ptr, _ in py_muts]})
        # 大文件整份重写一律拒：不是惩罚，是它写不完 —— 185 行实测会截断并丢函数。
        # 拒掉并回填，模型下一轮通常就会改用 - mut: path#/func。
        if code and not py_muts and big:
            res.turns.append(Turn(n, "rejected_big_rewrite",
                                  detail=f"{big[0][0]} 有 {big[0][1]} 行，必须用 - mut: 路径#/函数名"))
            empty_streak += 1
            if empty_streak >= 4:
                res.aborted = "E_BIG_REWRITE"
                res.verify = "FAIL(E_BIG_REWRITE)"
                return res
            continue
        if code and not py_muts:
            # 有 py_muts 时，代码块是**那个函数的源码**，不是整份文件 —— 交给 replace_function
            path = _guess_target(text, ir) or ""
            try:
                act = worker.act(path, code, dry_run=dry_run)
                applied_any = bool(act.get("applied"))
            except PermissionError:
                # 不在 allowlist 就直接拒绝，不询问（控制律：能 verify 的别问）
                res.turns.append(Turn(n, "denied", detail=f"{path} 不在 allowlist"))
                res.aborted = "E_NOT_ALLOWED"
                res.verify = "FAIL(E_NOT_ALLOWED)"
                return res
        for path, pointer, value in py_muts:
            fname = pointer.lstrip("/").split("/")[0]
            src = code or ""
            # `#stack.__doc__` / `#/stack.__doc__`：只换 docstring，函数体不动。
            # 先于 no_code 判定处理 —— 这类请求本身就不该带 def。
            if fname.endswith("__doc__"):
                base = fname.split(".")[0]
                doc_src = src or extract_any_code(text)
                if not doc_src.strip():
                    res.turns.append(Turn(n, "no_code",
                                          detail=f"{path}#{fname} 没给 docstring 内容"))
                    empty_streak += 1
                    continue
                try:
                    act = worker.set_docstring(path, base, doc_src, dry_run=dry_run)
                    applied_any = applied_any or bool(act.get("applied"))
                    res.turns.append(Turn(n, "mutate_doc", detail=f"{base} 的 docstring 已换"))
                    continue
                except ValueError as exc:
                    res.turns.append(Turn(n, "no_doc_target", detail=str(exc)[:120]))
                    continue
            if not src.strip():
                # 模型会用 `#stack.__doc__` 表达「改 docstring」。那不是函数名，
                # 提示语不能说「把 stack.__doc__ 的源码放进代码块」（实测 8 次都这么失败）。
                if "." in fname:
                    base = fname.split(".")[0]
                    res.turns.append(Turn(n, "no_code",
                                          detail=f"{path}#{fname} 是属性不是函数。改 docstring 也要"
                                                 f"给整个 def {base} 的完整源码（docstring 写在函数体第一行），"
                                                 f"不要只给属性值"))
                else:
                    res.turns.append(Turn(n, "no_code",
                                          detail=f"{path}#{fname} 收到了 mut 但没有代码块——"
                                                 f"请把 def {fname} 的完整源码放进 ```python 块"))
                empty_streak += 1
                continue
            # 代码块里的 def 名字必须与 DELTA 指定的一致。
            # 不加这条时：模型写 `- mut: src/coupon.py#/stack` 却给 `def apply_coupon`，
            # replace_function 会当「新增函数」追加到文件末尾、静默成功，
            # 而测试仍然调 stack —— 看起来像「改了但没改对」，实际是根本没改到目标。
            # 实测 g12：模型连续写了 apply_coupon / apply_discount / pct 三个虚构函数名。
            try:
                _tree = ast.parse(src)
            except SyntaxError:
                _tree = None
            if _tree is not None:
                _defs = [n.name for n in _tree.body
                         if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                if _defs and fname not in _defs:
                    _m = (f"代码块里写的是 def {_defs[0]}，但 DELTA 指定的目标是 {fname}。"
                          f"函数名不许改，请写 def {fname} 的完整源码。")
                    res.turns.append(Turn(n, "wrong_func_name", detail=_m))
                    obs_ctx["__error__"] = _m
                    empty_streak += 1
                    continue

            try:
                # 任务文本里出现「参数」「签名」= 它本来就要求改签名（如 g11「增加 sorted 参数」）。
                # 不加这个判断，检查会把合法改动一起拦住 —— 实测 g11 因此从 2/3 掉到 0/3。
                _allow_sig = ("参数" in task) or ("签名" in task)
                # 模型会写 `#/stack`（带斜杠）：parse 层保留斜杠用于分流
                # （ptr.startswith("/") 才认作函数替换），这里才去掉。
                act = worker.replace_function(path, _clean_func(fname), src, dry_run=dry_run,
                                              allow_signature_change=_allow_sig)
                applied_any = applied_any or bool(act.get("applied"))
            except PermissionError:
                res.turns.append(Turn(n, "denied", detail=f"{path} 不在 allowlist"))
                res.aborted = "E_NOT_ALLOWED"
                res.verify = "FAIL(E_NOT_ALLOWED)"
                return res
            except KeyError as exc:
                res.turns.append(Turn(n, "no_such_func",
                                      detail=f"{path} 里没有 {fname}：{str(exc)[:60]}"))
                continue
            except ValueError as exc:
                # 文件已被写坏 / 越界改动：回填给模型，让它先修好再改函数。
                # 这次不算有效轮（effective 退回），但 bad_retry 计一次防死循环。
                effective -= 1
                bad_retry += 1
                _msg = str(exc)[:150]
                res.turns.append(Turn(n, "bad_source_retry",
                                      detail=f"{_msg}（第 {bad_retry} 次，不占预算轮）"))
                # 关键：被拦的原因必须回填给模型。不回填它就只能瞎猜 ——
                # 实测 g01 连续 5 次把 price 改名成 total/subtotal，因为从没看到「保持原签名」。
                obs_ctx["__error__"] = _msg
                if bad_retry > MAX_BAD_RETRY:
                    res.aborted = "E_BAD_SOURCE"
                    res.verify = "FAIL(E_BAD_SOURCE)"
                    return res
                continue
            except FileNotFoundError as exc:
                # 路径打错（实测出现过 src/coupons.py）—— 报回去让它改，别让整条闭环崩掉
                res.turns.append(Turn(n, "no_target", detail=f"{exc} 不存在"[:100]))
                empty_streak += 1
                continue
        for path, pointer, value in cfg_muts:
            if not dry_run:
                try:
                    set_json_pointer(root / path, pointer, value)
                    applied_any = True
                except json.JSONDecodeError:
                    res.turns.append(Turn(n, "bad_json", detail=f"{path} 不是合法 JSON"))
                    res.aborted = "E_BAD_JSON"
                    res.verify = "FAIL(E_BAD_JSON)"
                    return res
        verdict, detail = worker.verify(test_path)
        res.verify = verdict
        last_verify = {"verdict": verdict, "detail": detail}
        empty_streak = 0
        res.turns.append(Turn(n, "mutate", verify=verdict, detail=detail, applied=applied_any))
        if verdict.startswith("PASS"):
            return res

    if not res.aborted:
        res.aborted = "E_MAX_TURNS"
    return res


BIG_FILE_LINES = 150
MAX_BAD_RETRY = 5        # 同一轮内最多容忍 5 次越界改动。3 太紧：g12 连拦 3 次「大幅删减」后直接中止


def guard_budget(task: str, base: int = 6) -> int:
    """带改动范围检查的任务多给 2 轮。

    检查会消耗一次回填（bad_source → 模型重写一遍），而 max_turns=6 不宽裕。
    实测 g16 因此 2/3→1/3、g05 1/3→0/3：检查的收益被轮次成本吃掉了。
    多 2 轮补回这次消耗。

    任务本身要求改签名（含「参数」「签名」）时不加——那时检查根本不触发。
    """
    needs_guard = not (("参数" in task) or ("签名" in task))
    return base + 2 if needs_guard else base        # 同一轮内最多容忍 3 次越界改动，第 4 次中止防死循环   # 过了这个行数，整份重写在输出预算里写不完


def _should_detail(obs_ctx: dict, target: str) -> bool:
    """同一 target 第二次被观察 → 给全文。

    第一次给锚点是为了「知道改哪里」，第二次给全文是为了「真的能改」。
    只给锚点、不给展开时实测闭环 0/3：模型反复 observe 同一张表，最后改错路径。
    """
    return target in obs_ctx


def _obs_ctx(o, p: Path) -> dict:
    """观测进上下文的形式：sha + 行数 + 大文件的锚点。

    原文只回 sha 和行数；回全文会把模型锚定在旧实现上（实测沿用旧签名）。
    锚点是中间档：够它知道有哪些函数，不够它照抄旧实现。
    """
    d = {"sha": o.sha, "lines": _lines(p), "exists": o.exists}
    if o.anchors:
        d["anchors"] = o.anchors
    # 展开的正文**不进 obs**：obs 在第 5 行，后面还有 verify/delta，
    # 把几千字节的正文塞进这里会把「不命中部分」整体撑大（实测前缀命中只到 obs 之前）。
    # 正文走 delta（段尾），位置变了，字节数不变，但被它顶出去的内容少了。
    return d


def _lines(p: Path) -> int:
    try:
        return len(p.read_text(encoding="utf-8").splitlines())
    except OSError:
        return 0


def _guess_target(text: str, ir: dict) -> str | None:
    for p in ir.get("scope", {}).get("paths", []):
        if p in text:
            return p
    muts = MUT_SET_RE.findall(text)
    return muts[0][0] if muts else None
