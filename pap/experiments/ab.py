"""ab.py —— 真模型 A/B。同一任务、同一模型、两组条件，唯一变量是协议。

条件 A（旧流程 / 叙述型）：
  system = 一段「资深工程师协作」人设，鼓励解释计划与理由，不限制长度，不要信封。
  user   = 全量项目背景 + PROGRESS 全文 + 任务。

条件 B（本协议）：
  system = build_system('v_project')（1325B，冻结，无时间戳）
  user   = build_user(IR)：mandate / accept / pinned，全在 user 段
  要求三区信封，NOTE ≤120。

两条件都被要求「给出 src/coupon.py 的完整新内容」，所以公平：
差异不在「要不要写代码」，而在「要不要冻结前缀 + 先写验收 + 三区交接」。

客观判据（不靠感觉）：抽代码块 → 写进沙盒 → 跑隐藏 pytest → PASS/FAIL。
度量：tokens_in / cache_hit / tokens_out / 可应用率 / PASS 率 / 废话率 / NOTE 长度。

密钥只从环境变量取，绝不落盘。
  PAP_API_KEY=... PAP_BASE_URL=https://api.deepseek.com/v1 python3 ab.py --model deepseek-flash
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import argparse
import json
import os
import pathlib
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

import build_system as bs
import compiler

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULT = ROOT / "ab_result.json"

BAD_PROSE = ("正在分析", "我接下来", "您看行吗", "希望对你", "以下是", "总结一下", "让我")

TASKS = [
    {
        "id": "T1_pct",
        "spec": ("coupons 列表每项是 dict：{'type':'amount','value':30} 表示减 30 元；"
                 "{'type':'pct','value':20} 表示减 20%。按列表顺序依次应用，"
                 "百分比按当前小计计算；结果不低于 0。"
                 "取整写死：每次 pct 按整数向下取整（total = total * (100-v) // 100），"
                 "全程整数，不要用 float / Decimal / round。"),
        "test": """from coupon import stack
def test_amount(): assert stack(100,[{'type':'amount','value':30}])==70
def test_mix(): assert stack(100,[{'type':'amount','value':30},{'type':'pct','value':20}])==56
def test_floor(): assert stack(100,[{'type':'pct','value':50},{'type':'amount','value':80}])==0
def test_int(): assert isinstance(stack(99,[{'type':'pct','value':10}]),int)
""",
    },
    {
        "id": "T2_threshold",
        "spec": ("在 T1 基础上增加门槛券 {'type':'threshold','min':100,'value':20}："
                 "仅当当前小计 >= min 时减 value。顺序仍然按列表。"),
        "test": """from coupon import stack
def test_hit(): assert stack(150,[{'type':'threshold','min':100,'value':20}])==130
def test_miss(): assert stack(80,[{'type':'threshold','min':100,'value':20}])==80
def test_order(): assert stack(120,[{'type':'threshold','min':100,'value':20},{'type':'pct','value':50}])==50
""",
    },
    {
        "id": "T3_cap",
        "spec": ("在 T1、T2 基础上，总优惠不得超过原价的 50%：即最终结果 >= price*0.5（向上取整）。"),
        "test": """from coupon import stack
def test_cap(): assert stack(100,[{'type':'amount','value':80}])==50
def test_cap2(): assert stack(100,[{'type':'pct','value':90}])==50
def test_normal(): assert stack(100,[{'type':'amount','value':20}])==80
""",
    },
    {
        "id": "T4_limit3",
        "spec": ("在 T1 基础上：一次最多使用 3 张券，coupons 中超出前 3 张的部分忽略。"),
        "test": """from coupon import stack
def test_limit():
    assert stack(100,[{'type':'amount','value':10}]*5)==70
def test_base():
    assert stack(100,[{'type':'amount','value':30},{'type':'pct','value':20}])==56
""",
    },
    {
        "id": "T5_sort",
        "spec": ("券支持 amount / pct 两种。应用顺序不看列表顺序，而是按券的 value 从大到小排序后依次应用。"),
        "test": """from coupon import stack
def test_sort1():
    assert stack(100,[{'type':'pct','value':10},{'type':'amount','value':50}])==45
def test_sort2():
    assert stack(100,[{'type':'amount','value':10},{'type':'pct','value':20}])==70
""",
    },
    {
        "id": "T6_tuple",
        "spec": ("返回二元组 (最终价, 实际用掉的券数)。遇到未知 type 的券直接忽略（不计入用掉的券数）。"),
        "test": """from coupon import stack
def test_pair():
    assert stack(100,[{'type':'amount','value':30},{'type':'bogus','value':5}])==(70,1)
def test_empty():
    assert stack(100,[])==(100,0)
""",
    },
]

QUIRK = "deepseek-flash"


def _call(system: str, user: str, max_tokens: int = 400, model: str = "",
          timeout: int = 120, soft: bool = False) -> dict:
    base = os.environ.get("PAP_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    key = os.environ["PAP_API_KEY"]
    body = json.dumps({"model": model or os.environ.get("PAP_MODEL_ID", QUIRK),
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": user}],
                       "max_tokens": max_tokens, "temperature": 0},
                      ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + key})
    last = None
    for attempt in range(3):                       # 手机网络会抖：退避重试，别把抖动当结论
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"HTTP {exc.code}: {exc.read()[:400]!r}")
        except Exception as exc:
            last = exc
            time.sleep(3 + 4 * attempt)
    else:
        if soft:
            return {"text": "", "reasoning": 0, "finish": "error", "in": 0, "out": 0,
                    "hit": 0, "miss": 0, "error": repr(last)[:120]}
        raise SystemExit(f"3 次重试均失败，暴露实际报错：{last!r}")
    u = d.get("usage", {})
    hit = u.get("prompt_cache_hit_tokens", 0)
    miss = u.get("prompt_cache_miss_tokens", 0)
    ch = d["choices"][0]
    return {"text": ch["message"].get("content") or "",
            "reasoning": (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
            "finish": ch.get("finish_reason"),
            "in": u.get("prompt_tokens", 0), "out": u.get("completion_tokens", 0),
            "hit": hit, "miss": miss}


def _cond_a_system() -> str:
    """旧流程：叙述型人设 + 全量背景，不冻结、不限长、不要信封。"""
    body = (ROOT / "README.md").read_text(encoding="utf-8")[:1800]
    prog = (ROOT / ".agent" / "PROGRESS.md").read_text(encoding="utf-8") \
        if (ROOT / ".agent" / "PROGRESS.md").exists() else ""
    return ("你是一名资深后端工程师，正在和一个项目负责人协作完成重构。"
            "请充分说明你的分析与判断依据，先讲思路再给代码，必要时列出后续步骤。\n"
            "## 项目背景\n" + body + "\n## 当前进度\n" + prog)


def _extract_code(text: str) -> str:
    """抽代码块。禁止硬编码函数名、禁止长度阈值。

    两次教训：`def stack` 让 clamp/is_even 全判「无可应用」；
    `>120 字符` 让一行正确答案（`def is_even(n): return n % 2 == 0`）被丢掉。
    判据只能是「块里有 def/class/import」，与函数名、长度无关。
    """
    blocks = re.findall(r"^```(?:\w+)?[ \t]*\n(.*?)^```", text, re.S | re.M)
    code_like = [b for b in blocks if re.search(r"^\s*(?:def |class |import |from )", b, re.M)]
    if code_like:
        return max(code_like, key=len)
    if blocks:
        return max(blocks, key=len)
    m = re.search(r"^((?:def |class ).*)", text, re.S | re.M)
    return m.group(1) if m else ""


def _apply_and_test(spec: dict, code: str) -> tuple[bool, str]:
    """判据只认「写进去 + 跑测试」，不认函数名。

    曾因硬编码 `def stack` 把 clamp/is_even 全判成「无可应用代码」，
    伪造了一轮 0/3 —— 装置 bug 会给出看起来像结论的数字。
    """
    if not code.strip():
        return False, "无可应用代码"
    m = re.match(r"from\s+([\w.]+)\s+import", spec["test"])
    fname = (m.group(1).split(".")[-1] if m else "coupon") + ".py"
    d = pathlib.Path(tempfile.mkdtemp())
    (d / fname).write_text(code, encoding="utf-8")
    (d / "test_hidden.py").write_text(spec["test"], encoding="utf-8")
    r = subprocess.run([sys_exec(), "-m", "pytest", "test_hidden.py", "-q", "--no-header"],
                       cwd=d, capture_output=True, text=True, timeout=120)
    tail = (r.stdout or r.stderr).strip().splitlines()[-1:] or [""]
    return r.returncode == 0, tail[0][:80]


def sys_exec() -> str:
    import sys
    return sys.executable


def _prose_hits(text: str) -> int:
    return sum(1 for w in BAD_PROSE if w in text)


def run(tasks: list[dict], model: str = QUIRK) -> dict:
    q = E_quirk(model)
    rows = []
    for t in tasks:
        nl_task = ("修改 src/coupon.py 的 stack(price, coupons)。" + t["spec"] +
                   "\n给出 src/coupon.py 的完整新内容。")

        # ---- 条件 A ----
        budget = int(q.get("output_budget_hard", 1600))
        a = _call(_cond_a_system(), nl_task, budget, model)
        code_a = _extract_code(a["text"])
        dump = ROOT / "ab_codes"
        dump.mkdir(exist_ok=True)
        for cond, code in (("A", code_a), ("B", code_b)):
            if code:
                (dump / f"{t['id']}_{cond}.py").write_text(code, encoding="utf-8")
        ok_a, why_a = _apply_and_test(t, code_a)

        # ---- 条件 B ----
        ir = compiler.compile_intent(nl_task)
        sysb = bs.build_system("v_project").decode("utf-8")
        userb = bs.build_user({**ir, "accept": [f"test:{t['id']} PASS", "exit_code == 0"]})
        b = _call(sysb, userb, budget, model)
        code_b = _extract_code(b["text"])
        ok_b, why_b = _apply_and_test(t, code_b)
        note = ""
        try:
            import envelope as E
            env = E.parse_for_model(b["text"], model)
            note = env.note
            env_ok = True
        except Exception:
            env_ok = False

        rows.append({
            "task": t["id"],
            "A": {"in": a["in"], "out": a["out"], "hit": a["hit"], "miss": a["miss"],
                  "reasoning": a["reasoning"], "finish": a["finish"],
                  "chars": len(a["text"]), "prose": _prose_hits(a["text"]),
                  "applied": bool(code_a), "pass": ok_a, "why": why_a},
            "B": {"in": b["in"], "out": b["out"], "hit": b["hit"], "miss": b["miss"],
                  "reasoning": b["reasoning"], "finish": b["finish"],
                  "chars": len(b["text"]), "prose": _prose_hits(b["text"]),
                  "applied": bool(code_b), "pass": ok_b, "why": why_b,
                  "envelope_ok": env_ok, "note_chars": len(note)},
        })
    return {"model": model, "rows": rows}


# ── 两跳闭环：协议的价值在「第二跳怎么接」，单跳测不出来 ──────────

def _observe() -> str:
    """ctx.delta_only=true 的意思：只回指针与签名，不回全文。
    回全文会诱导模型沿旧接口打补丁（实测 T3 直接沿用 list[int] 签名，任务全错）。"""
    f = ROOT / "demo_ws" / "src" / "coupon.py"
    body = f.read_text(encoding="utf-8") if f.exists() else ""
    sig = [ln.strip() for ln in body.splitlines() if ln.strip().startswith("def ")]
    # 连签名都不回：签名同样会锚定旧接口（实测三轮都回吐 list[int]）
    return (f"src/coupon.py exists sha:{len(body):04d}B lines={len(body.splitlines())} "
            f"defs={len(sig)} 接口以本次任务 spec 为准，不要沿用旧签名")


def run_agentic(tasks: list[dict], model: str = QUIRK, steps: int = 2) -> dict:
    q = E_quirk(model)
    budget = int(q.get("output_budget_hard", 1600))
    rows = []
    for t in tasks:
        nl = ("修改 src/coupon.py 的 stack(price, coupons)。" + t["spec"] +
              "\n给出 src/coupon.py 的完整新内容。")
        # 条件 A：自然语言传话，两轮
        ua, ta = nl, {"in": 0, "out": 0, "reasoning": 0, "hit": 0, "miss": 0, "chars": 0,
                      "prose": 0, "calls": 0}
        code_a = ""
        for k in range(steps):
            a = _call(_cond_a_system(), ua, budget, model)
            ta = {kk: ta[kk] + a.get(kk, 0) for kk in ("in", "out", "reasoning", "hit", "miss")} | \
                 {"chars": ta["chars"], "prose": ta["prose"], "calls": ta["calls"]}
            ta["chars"] += len(a["text"]); ta["prose"] += _prose_hits(a["text"]); ta["calls"] += 1
            code_a = _extract_code(a["text"])
            if code_a:
                break
            ua = (nl + "\n\n（上一轮你没有给出可用的完整代码。）"
                       "请直接给出 src/coupon.py 的完整新内容，用 ```python 代码块包裹。")

        # 条件 B：三区信封 + 结构化交接，两跳
        # 协议默认 tokens_out=400 写不下一个完整文件：真实文件级任务按 1200 编译
        ir = compiler.compile_intent(nl, budget={"tokens_out": 1200, "steps": 3})
        sysb = bs.build_system("v_project").decode("utf-8")
        ub0 = bs.build_user({**ir, "accept": [f"test:{t['id']} PASS", "exit_code == 0"]})
        ub, tb = ub0, {"in": 0, "out": 0, "reasoning": 0, "hit": 0, "miss": 0, "chars": 0,
                       "prose": 0, "calls": 0}
        code_b, env_ok, note = "", 0, 0
        for k in range(steps):
            b = _call(sysb, ub, budget, model)
            tb = {kk: tb[kk] + b.get(kk, 0) for kk in ("in", "out", "reasoning", "hit", "miss")} | \
                 {"chars": tb["chars"], "prose": tb["prose"], "calls": tb["calls"]}
            tb["chars"] += len(b["text"]); tb["prose"] += _prose_hits(b["text"]); tb["calls"] += 1
            e = _parse_env(b["text"], model)
            if e:
                env_ok = 1
                note = max(note, len(e.note))
                if any("mut" in d for d in e.delta):
                    code_b = _extract_code(b["text"])
                    if code_b:
                        break
            code_b = code_b or _extract_code(b["text"])
            if code_b:
                break
            ub = (ub0 + "\nobs(src/coupon.py)=\n" + _observe() +
                  "\n保留 obs 结论，本轮必须产出 mut，并在 NOTE 之后用 ```python 给出完整 src/coupon.py。")

        dump = ROOT / "ab_codes"
        dump.mkdir(exist_ok=True)
        for cond, code in (("A", code_a), ("B", code_b)):
            if code:
                (dump / f"{t['id']}_{cond}.py").write_text(code, encoding="utf-8")
        ok_a, why_a = _apply_and_test(t, code_a)
        ok_b, why_b = _apply_and_test(t, code_b)
        rows.append({"task": t["id"],
                     "A": {**ta, "applied": bool(code_a), "pass": ok_a, "why": why_a},
                     "B": {**tb, "applied": bool(code_b), "pass": ok_b, "why": why_b,
                           "envelope_ok": bool(env_ok), "note_chars": note}})
    return {"model": model, "mode": f"agentic{steps}", "rows": rows}


def sweep(tasks: list[dict], model: str = QUIRK, budgets=(1600, 3000, 5000, 8000),
          mode: str = "B", steps: int = 2) -> dict:
    """预算阶梯：同一任务集，只改 max_tokens / mandate.budget.tokens_out。
    看 PASS 率是否随预算上升，以及 finish=length 的截断率是否随之消失。"""
    rows = []
    for budget in budgets:
        agg = {"budget": budget, "tasks": 0, "pass": 0, "code": 0, "trunc": 0,
               "reasoning": [], "in": 0, "out": 0, "cost": 0.0, "whys": []}
        for t in tasks:
            nl = ("修改 src/coupon.py 的 stack(price, coupons)。" + t["spec"] +
                  "\n给出 src/coupon.py 的完整新内容。")
            code, meta = "", {}
            if mode == "B":
                ir = compiler.compile_intent(nl, budget={"tokens_out": min(budget, 4000), "steps": 3})
                sysb = bs.build_system("v_project").decode("utf-8")
                ub0 = bs.build_user({**ir, "accept": [f"test:{t['id']} PASS", "exit_code == 0"]})
                ub = ub0
            else:
                sysb, ub0, ub = _cond_a_system(), nl, nl
            t0 = time.time()
            for k in range(steps):
                r = _call(sysb, ub, budget, model, timeout=120, soft=True)
                if r.get("error"):
                    agg["whys"].append(f"{t['id']}@跳{k}:ERR {r['error']}")
                    break
                agg["in"] += r["in"]; agg["out"] += r["out"]
                agg["reasoning"].append(r["reasoning"])
                agg["cost"] += (r["hit"] / 1e6 * 0.02 + r["miss"] / 1e6 * 0.2
                                + r["out"] / 1e6 * 2.0)
                if r["finish"] == "length":
                    agg["trunc"] += 1
                code = _extract_code(r["text"])
                meta = r
                if code:
                    break
                if mode == "B":
                    ub = (ub0 + "\nobs(src/coupon.py)=\n" + _observe() +
                          "\n本轮必须产出 mut，并在 NOTE 之后用 ```python 给出完整 src/coupon.py。")
                else:
                    ub = (nl + "\n\n（上一轮没有给出完整代码。）请用 ```python 给出完整 "
                          "src/coupon.py 的实现。")
            ok, why = _apply_and_test(t, code)
            print(f"  [{budget}] {t['id']:12s} code={'y' if code else 'n'} "
                  f"pass={'y' if ok else 'n'} {time.time()-t0:5.1f}s | {why[:44]}", flush=True)
            agg["tasks"] += 1
            agg["code"] += int(bool(code))
            agg["pass"] += int(ok)
            agg["whys"].append(f"{t['id']}:{why}")
            _dump_partial({"model": model, "mode": mode, "budget": budget,
                           "task": t["id"], "code": bool(code), "pass": ok,
                           "why": why, "in": agg["in"], "out": agg["out"],
                           "cost": round(agg["cost"], 5), "trunc": agg["trunc"]})
            if code:
                d = ROOT / "ab_codes"; d.mkdir(exist_ok=True)
                (d / f"{t['id']}_b{budget}.py").write_text(code, encoding="utf-8")
        agg["reasoning_med"] = sorted(agg["reasoning"])[len(agg["reasoning"]) // 2]
        rows.append(agg)
    return {"model": model, "mode": mode, "sweep": rows}


def _dump_partial(row: dict) -> None:
    """每完成一个任务即追加落盘：中断不丢已完成的数据（v4-pro 单任务要 60-120s）。"""
    with (ROOT / "ab_sweep_partial.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def summarize_sweep(res: dict) -> str:
    out = [f"预算阶梯 · 模型 {res['model']} · 条件 {res['mode']}"]
    out.append(f"{'预算':>6} {'截断率':>6} {'出码率':>6} {'PASS率':>6} "
               f"{'推理中位':>8} {'in':>5} {'out':>5} {'元':>7}")
    for r in res["sweep"]:
        n = max(1, r["tasks"])
        out.append(f"{r['budget']:6d} {r['trunc']/n:6.2f} {r['code']/n:6.2f} {r['pass']/n:6.2f} "
                   f"{r['reasoning_med']:8d} {r['in']:5d} {r['out']:5d} {r['cost']:7.4f}")
    return "\n".join(out)


def _parse_env(text: str, model: str):
    import envelope as E
    try:
        e = E.parse_for_model(text, model)
        E.check(E.emit(e))
        return e
    except Exception:
        return None


def run_floor(tasks: list[dict], model: str = QUIRK) -> dict:
    """地板对照：无 system、单轮、预算 3000。测「模型本身能不能做对」。"""
    rows = []
    for t in tasks:
        nl = ("实现以下 Python 文件，只输出 ```python 代码块，不要解释。\n"
              "文件 src/coupon.py，函数签名 stack(price, coupons)。" + t["spec"])
        r = _call("You output code only.", nl, 3000, model)
        code = _extract_code(r["text"])
        ok, why = _apply_and_test(t, code)
        rows.append({"task": t["id"],
                     "A": {"in": 0, "out": 0, "reasoning": 0, "hit": 0, "miss": 0,
                           "chars": 0, "prose": 0,
                           "applied": False, "pass": False, "why": "floor-n/a"},
                     "B": {"in": r["in"], "out": r["out"], "reasoning": r["reasoning"],
                           "hit": r["hit"], "miss": r["miss"],
                           "chars": len(r["text"]), "prose": 0, "applied": bool(code),
                           "pass": ok, "why": why, "envelope_ok": False, "note_chars": 0}})
    return {"model": model, "mode": "floor", "rows": rows}


def E_quirk(model: str) -> dict:
    import envelope as E
    return E.quirk(model)


def summarize(res: dict) -> str:
    rows = res["rows"]
    def agg(k, f):
        vals = [r[k][f] for r in rows]
        return sum(vals) / len(vals)
    def cnt(k, f):
        return sum(1 for r in rows if r[k][f])
    out = []
    out.append(f"模型 {res['model']} | 模式 {res.get('mode','single')} | {len(rows)} 任务 × 2 条件")
    out.append(f"{'':4} {'in':>5} {'out':>5} {'推理':>5} {'正文字数':>6} {'废话':>4} {'信封':>4} {'可应用':>5} {'PASS':>5} {'成本元':>8}")
    for k in ("A", "B"):
        cost = sum(r[k]["hit"] / 1e6 * 0.02 + r[k]["miss"] / 1e6 * 0.2 + r[k]["out"] / 1e6 * 2.0
                   for r in rows)
        envrate = f"{sum(1 for r in rows if r['B'].get('envelope_ok'))}/{len(rows)}" \
            if k == "B" else "-"
        out.append(f"{k:4} {agg(k,'in'):5.0f} {agg(k,'out'):5.0f} {agg(k,'reasoning'):5.0f} "
                   f"{agg(k,'chars'):6.0f} {agg(k,'prose'):4.1f} {envrate:>4} "
                   f"{cnt(k,'applied')}/{len(rows):<4} {cnt(k,'pass')}/{len(rows):<4} {cost:8.4f}")
    eo = sum(1 for r in rows if r["B"].get("envelope_ok"))
    out.append(f"B 信封可解析 {eo}/{len(rows)} | B NOTE 中位 "
               f"{sorted(r['B']['note_chars'] for r in rows)[len(rows)//2]} 字")
    return "\n".join(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=QUIRK)
    ap.add_argument("--tasks", default="")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--budgets", default="", help="逗号分隔，如 1600,5000")
    ap.add_argument("--mode", default="agentic",
                    choices=["single", "agentic", "floor", "sweepB", "sweepA", "selftest"])
    a = ap.parse_args()
    ts = TASKS
    if a.tasks:
        want = set(a.tasks.split(","))
        ts = [t for t in TASKS if t["id"] in want]
    bs.assert_prefix_safe(bs.build_system("v_project").decode("utf-8"))
    if a.mode == "selftest":
        # CI 用：装置自检不打网、不花钱；真模型实验需要显式环境变量
        from tests.test_ab_harness import (test_extract_code_prefers_code_block_over_noise,
                                           test_apply_and_test_passes_correct_code,
                                           test_apply_and_test_rejects_wrong_spec,
                                           test_six_tasks_have_unique_ids_and_tests)
        for fn in (test_extract_code_prefers_code_block_over_noise,
                   test_apply_and_test_passes_correct_code,
                   test_apply_and_test_rejects_wrong_spec,
                   test_six_tasks_have_unique_ids_and_tests):
            fn()
        print(f"ab harness selftest ok | tasks={len(TASKS)} | 无网络、无密钥")
        if not os.environ.get("PAP_API_KEY"):
            print("未设置 PAP_API_KEY：真模型 A/B 与预算阶梯在 CI 中跳过（装置自检已覆盖）")
        raise SystemExit(0)
    if a.mode.startswith("sweep"):
        bd = tuple(int(x) for x in a.budgets.split(",")) if a.budgets else (1600, 3000, 5000, 8000)
        res = sweep(ts, a.model, budgets=bd, mode="B" if a.mode == "sweepB" else "A")
        print(summarize_sweep(res))
        if a.save:
            RESULT.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"saved {RESULT.name}")
        raise SystemExit(0)
    if a.mode == "floor":
        res = run_floor(ts, a.model)
    else:
        res = run_agentic(ts, a.model) if a.mode == "agentic" else run(ts, a.model)
    res["t"] = int(time.time())
    print(summarize(res))
    if a.save:
        RESULT.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"saved {RESULT.name}")
