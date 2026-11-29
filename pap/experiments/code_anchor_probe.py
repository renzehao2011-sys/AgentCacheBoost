"""code_anchor_probe.py —— 代码锚点够不够用，按任务类型分。

ui_prune 只需服务「点击」，代码要服务三种活：定位（改哪个）、依赖（影响谁）、改写（怎么改）。
锚点丢掉了函数体，前两种大概够，第三种必然不够 —— 这个实验就是去确认这个猜测，
而不是去证明锚点好。判据写成「哪类够」，不写成总体 PASS 率。
"""
from __future__ import annotations

import json
import pathlib
import sys

import ab
import code_anchors as CA

ROOT = pathlib.Path(__file__).resolve().parent
SRC = (ROOT.parent / "build_system.py").read_text(encoding="utf-8")
ANCHOR = CA.render(SRC)
REPEATS = 3
MODEL = "deepseek-flash"

TASKS = [
    {"id": "T1_定位", "ask": "这个文件里，负责把 protocol 里的 tools 渲染成一段文本的函数叫什么？只回答函数名。",
     "check": lambda a: "render_tools" in a},
    {"id": "T2_依赖", "ask": "如果给 render_tools 增加一个 exclude 参数，这个文件里哪些函数需要跟着改？每行一个函数名，不要解释。",
     "check": lambda a: "build_system" in a},
    {"id": "T3_改写", "ask": "给 render_tools 增加 exclude: set[str] | None = None 参数：为 None 时行为不变，否则跳过 exclude 里的工具名。给出完整的 render_tools 函数。",
     "check": lambda a: ("exclude" in a and "for name in" in a and "continue" in a.lower() or "if name in exclude" in a)},
]


def run(cond: str, ctx: str) -> list[dict]:
    rows = []
    for t in TASKS:
        user = f"文件内容：\n```python\n{ctx}\n```\n\n{t['ask']}"
        for i in range(1, REPEATS + 1):
            r = ab._call("你输出代码，不解释。", user, 2000, MODEL)
            ok = t["check"](r["text"])
            rows.append({"cond": cond, "task": t["id"], "run": i, "out": r["out"], "ok": ok})
            print(f"{cond:6s} {t['id']} #{i} out={r['out']:4d} ok={'y' if ok else 'n'}", flush=True)
    return rows


def main() -> int:
    print(f"── 上下文 ──\n  全文 {len(SRC)}B / {len(SRC.splitlines())} 行\n"
          f"  锚点 {len(ANCHOR)}B / {len(ANCHOR.splitlines())} 行")
    rows = run("全文", SRC) + run("锚点", ANCHOR)
    print("\n── 按任务类型 ──")
    print(f"{'任务':10s} {'全文':>7} {'锚点':>7}")
    for t in TASKS:
        a = sum(r["ok"] for r in rows if r["cond"] == "全文" and r["task"] == t["id"])
        b = sum(r["ok"] for r in rows if r["cond"] == "锚点" and r["task"] == t["id"])
        print(f"{t['id']:10s} {a:4d}/{REPEATS} {b:4d}/{REPEATS}")
    a_out = sum(r["out"] for r in rows if r["cond"] == "全文") / (len(TASKS) * REPEATS)
    b_out = sum(r["out"] for r in rows if r["cond"] == "锚点") / (len(TASKS) * REPEATS)
    print(f"\n  平均输出 token：全文 {a_out:.0f} → 锚点 {b_out:.0f}")
    print("  判据：定位/依赖两类锚点应达标；改写类锚点该掉 —— 掉了不是缺点，是边界。")
    (ROOT / "results" / "code_anchor_probe.json").write_text(
        json.dumps({"ctx": {"full": len(SRC), "anchor": len(ANCHOR)}, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
