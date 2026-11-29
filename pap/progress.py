"""PROGRESS.md —— 下一个 session 的启动寄存器，不是日报。

三条铁律（写进任何生成器的第一行）：
1. 禁止形容词。只允许路径、哈希、数字、断言。
2. 覆盖写，不是追加写。固定字节预算（≤60 行 / ≤3KB）；超了必须删旧的 —— 它是最热的前缀块。
3. 判据：删掉所有散文后，新 Agent 只读这张表能否在 3 个动作内接手。不能 → 重写。

槽位说明（协议正文写「六段」，实指 G/DONE/NOW/NEXT/BLOCK/DEBT/CUT 七个固定槽，顺序即优先级）：
  G      一行 goal 防漂移；改动必须写 REVISE（Watchdog 的比对源）
  DONE   带 hash，治「我好像做过这个」
  NOW    带 step n/N 与 budget 仪表盘
  NEXT   带 verify:，验收先写
  BLOCK  给「问人」一个正式工位
  DEBT   UNBACKED 挂墙示众
  CUT    本次明确不做（唯一能对抗 scope 蠕变的东西）
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
from dataclasses import dataclass, field

MAX_BYTES = 3072
MAX_LINES = 60

BANNED = ("优雅", "完善", "进一步提升", "大幅", "显著", "较好", "优化了一下", "顺便")
SLOTS = ("G", "DONE", "NOW", "NEXT", "BLOCK", "DEBT", "CUT")
_DONE_RE = re.compile(r"^- (c_\d{3}) ✓ (.+?) hash:([0-9a-f]{4,12})( .+)?$")
_NEXT_RE = re.compile(r"^- (c_\d{3}) → verify: (.+)$")


@dataclass
class Progress:
    pid: str
    ts: str                                   # 由调用方传入（render 内不取 now()）
    goal: str
    done: list[str] = field(default_factory=list)     # 已渲染行
    now: str = ""
    next: list[str] = field(default_factory=list)
    block: str = "无"
    debt: str = "无"
    cut: list[str] = field(default_factory=list)
    revise: str = ""                          # "旧G → 新G：原因"

    # 构造器：调用方通常直接用下面两个 helper
    def set_goal(self, new_goal: str, reason: str) -> None:
        if new_goal != self.goal:
            self.revise = f"{self.goal} → {new_goal}：{reason}"
            self.goal = new_goal

    def add_done(self, cid: str, path: str, h: str, stat: str = "") -> None:
        self.done.append(f"- {cid} ✓ {path} hash:{h}" + (f" {stat}" if stat else ""))

    def add_next(self, cid: str, verify: str) -> None:
        self.next.append(f"- {cid} → verify: {verify}")


def lint(prog: Progress) -> list[str]:
    errs = []
    for seg in [prog.goal, prog.now, prog.block, prog.debt, *prog.done, *prog.next, *prog.cut]:
        for w in BANNED:
            if w in str(seg):
                errs.append(f"形容词/废话「{w}」出现在: {str(seg)[:40]}")
    if "\n" in prog.goal:
        errs.append("G 必须是单行")
    if prog.now and "step" in prog.now and "[" not in prog.now:
        errs.append("NOW 缺 step n/N 或 budget 仪表盘")
    for ln in prog.done:
        if not _DONE_RE.match(ln):
            errs.append(f"DONE 行必须带 c_xxx / 路径 / hash：{ln[:50]}")
    for ln in prog.next:
        if not _NEXT_RE.match(ln):
            errs.append(f"NEXT 行必须带 verify:：{ln[:50]}")
    return errs


def render(prog: Progress, strict: bool = True) -> bytes:
    errs = lint(prog) if strict else []
    if errs:
        raise ValueError("PROGRESS lint 失败: " + " | ".join(errs))
    done, nxt, cut = list(prog.done), list(prog.next), list(prog.cut)
    g = prog.goal if not prog.revise else f"{prog.goal}  REVISE: {prog.revise}"

    def build(d, n, c) -> str:
        lines = [f"# P: {prog.pid} @ {prog.ts}", f"G: {g}", "DONE:"]
        lines += d or ["- (空)"]
        lines += [f"NOW: {prog.now or '(未开始)'}", "NEXT:"]
        lines += n or ["- (空)"]
        lines += [f"BLOCK: {prog.block}", f"DEBT: {prog.debt}", "CUT:"]
        lines += [f"- {x}" for x in c] or ["- (空)"]
        return "\n".join(lines) + "\n"

    body = build(done, nxt, cut)
    # 覆盖写的代价：超预算先删最旧的 DONE，再删 CUT，最后砍 NOW 尾巴
    while len(body.encode("utf-8")) > MAX_BYTES or len(body.splitlines()) > MAX_LINES:
        if len(done) > 1:
            done.pop(0)
        elif len(cut) > 1:
            cut.pop()
        elif len(nxt) > 1:
            nxt.pop()
        elif len(prog.now) > 40:
            prog.now = prog.now[:37] + "..."
        else:
            break
        body = build(done, nxt, cut)
    return body.encode("utf-8")


def write(path: str | pathlib.Path, prog: Progress, strict: bool = True) -> str:
    """原子覆盖写，返回 sha。绝不 append。"""
    data = render(prog, strict)
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(p)
    return hashlib.sha256(data).hexdigest()[:12]


_KEYMAP = {"G": "G", "NOW": "NOW", "BLOCK": "BLOCK", "DEBT": "DEBT",
           "DONE": "done", "NEXT": "next", "CUT": "cut"}
_LISTS = ("done", "next", "cut")


def parse(text: str) -> dict:
    out: dict = {"done": [], "next": [], "cut": []}
    cur = None
    for ln in text.splitlines():
        m = re.match(r"^(G|DONE|NOW|NEXT|BLOCK|DEBT|CUT):\s?(.*)$", ln)
        if m:
            cur, val = _KEYMAP[m.group(1)], m.group(2)
            if cur not in _LISTS:
                out[cur] = val
            continue
        if ln.startswith("# P: "):
            out["P"] = ln[5:]
            continue
        if cur in _LISTS and ln.strip().startswith("- ") and ln.strip() != "- (空)":
            out[cur].append(ln.strip())
    return out


def takeover_ok(text: str) -> bool:
    """判据：新 Agent 读这张表能否在 3 个动作内接手。"""
    d = parse(text)
    if not d.get("G") or not d.get("NOW"):
        return False
    if len(d.get("next", [])) < 1:
        return False
    if "verify:" not in " ".join(d.get("next", [])):
        return False
    if "cut" not in d:
        return False
    return True


def from_claims(conn, prog: Progress, root=".") -> Progress:
    """用 CLAIMS 账本重刷 DONE/DEBT 两段，避免手抄漂移。"""
    import claims as C
    prog.done = []
    for r in C.backed_rows(conn):
        ev = C.Evidence.from_json(r["evidence"])
        path = ev.files[0] if ev.files else (ev.node or "-")
        prog.add_done(r["id"], path, (r["hash"] or "")[:12])
    prog.debt = C.debt_line(conn)
    return prog
