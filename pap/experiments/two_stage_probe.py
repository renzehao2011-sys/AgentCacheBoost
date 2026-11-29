"""two_stage_probe.py —— 两段式：锚点导航 → 按需展开。

单段锚点在改写任务上 0/3（code_anchor_probe），因为它看不到函数体。
但改写任务不是「必须给全文」，是「必须先知道改哪个」——这两件事可以分两次给。

第一段：锚点（1220B）。模型要么直接答，要么输出 NEED: <函数名>。
第二段：只给那个函数的源码（约 400B），不是整个文件（6178B）。

判据：改写任务两段式应追平全文，且总上下文明显低于全文。
"""
from __future__ import annotations

import ast
import json
import pathlib
import re
import sys

import ab
import code_anchors as CA

ROOT = pathlib.Path(__file__).resolve().parent
SRC = (ROOT.parent / "build_system.py").read_text(encoding="utf-8")
ANCHOR = CA.render(SRC)
REPEATS = 3
MODEL = "deepseek-flash"
ASK = ("给 render_tools 增加 exclude: set[str] | None = None 参数：为 None 时行为不变，"
       "否则跳过 exclude 里的工具名。给出完整的 render_tools 函数。")


def func_src(src: str, name: str) -> str:
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return "\n".join(src.splitlines()[node.lineno - 1:node.end_lineno])
    return ""


def check(text: str) -> bool:
    return "exclude" in text and ("continue" in text or "if name in exclude" in text
                                  or "not in exclude" in text)


def run(mode: str) -> list[dict]:
    rows = []
    for i in range(1, REPEATS + 1):
        ctx = 0
        if mode == "两段式":
            u1 = (f"文件锚点：\n```\n{ANCHOR}\n```\n\n{ASK}\n\n"
                  "如果需要某个函数的完整源码，只输出一行 `NEED: <函数名>`，不要猜。")
            r1 = ab._call("你是代码助手。", u1, 1200, MODEL)
            ctx += len(ANCHOR) + r1["out"]
            m = re.search(r"NEED:\s*(\w+)", r1["text"])
            if not m:
                rows.append({"mode": mode, "run": i, "out": r1["out"], "ok": check(r1["text"]),
                             "ctx": ctx, "stage": 1})
                print(f"{mode} #{i} 一轮完成 ok={'y' if check(r1['text']) else 'n'}", flush=True)
                continue
            name = m.group(1)
            body = func_src(SRC, name) or SRC
            u2 = f"```python\n{body}\n```\n\n{ASK}"
            r2 = ab._call("你输出代码，不解释。", u2, 2000, MODEL)
            ctx += len(body) + r2["out"]
            ok = check(r2["text"])
            rows.append({"mode": mode, "run": i, "out": r2["out"], "ok": ok, "ctx": ctx,
                         "stage": 2, "need": name})
            print(f"{mode} #{i} NEED={name} 二轮 ok={'y' if ok else 'n'} ctx={ctx}B", flush=True)
        else:
            u = f"文件内容：\n```python\n{SRC}\n```\n\n{ASK}"
            r = ab._call("你输出代码，不解释。", u, 2000, MODEL)
            ctx = len(SRC) + r["out"]
            rows.append({"mode": mode, "run": i, "out": r["out"], "ok": check(r["text"]),
                         "ctx": ctx, "stage": 1})
            print(f"{mode} #{i} ok={'y' if check(r['text']) else 'n'} ctx={ctx}B", flush=True)
    return rows


def main() -> int:
    rows = run("全文") + run("两段式")
    print("\n── 改写任务：全文 vs 两段式 ──")
    for mode in ("全文", "两段式"):
        sel = [r for r in rows if r["mode"] == mode]
        ok = sum(r["ok"] for r in sel)
        print(f"  {mode:6s} {ok}/{len(sel)}  上下文均值 {sum(r['ctx'] for r in sel)/len(sel):.0f} B")
    (ROOT / "results" / "two_stage_probe.json").write_text(
        json.dumps({"rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
