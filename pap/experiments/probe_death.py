"""probe_death.py —— 0/3 的仪器化归因。

假设见 HYPOTHESES.md，跑前已定死。这里只做一件事：把「死在哪一环」变成五个可数的数字。

同一批任务、单跳、G1 裸指令、每任务重复 N 次（靠重复次数而不是任务条数）。

五个埋点：
  code        有代码块且含 def
  sig_ok      输出里的函数名 == spec 的函数名（否则就是「任务正文被挤掉」）
  tool_call   是否调了工具；若调了，target 是否等于 spec 文件
  truncated   finish == length
  sec         单跳耗时

三种死法：
  不出码            → 模型拒绝产出，协议救不了
  出码但签名/工具错 → 说明不足，唯一值得投 B 层的情形
  签名对但答错      → 能力不足
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import json
import pathlib
import re
import sys
import time

import ab
import step_run as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000
REPEATS = 5
MODEL = "deepseek-flash"

SYSTEM = "你输出代码，不解释。"
USER = "实现这个 Python 文件，只输出一个 ```python 代码块：\n"


def probe_one(spec: dict, i: int) -> dict:
    t0 = time.time()
    r = ab._call(SYSTEM, USER + spec["task"], BUDGET, MODEL)
    sec = round(time.time() - t0, 1)
    text = r["text"]
    code = ab._extract_code(text)
    code_present = bool(code) and "def " in code
    sig_ok = bool(re.search(rf"def\s+{re.escape(spec['func'])}\s*\(", text))
    tools = re.findall(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", text, re.S)
    tool_call = bool(tools)
    tool_target_ok = None
    if tools:
        try:
            args = json.loads(tools[0]).get("arguments") or {}
        except json.JSONDecodeError:
            args = {}
        target = str(args.get("target") or args.get("path") or "")
        tool_target_ok = target.endswith(spec["file"])
    ok, why = ab._apply_and_test(spec, code) if code else (False, "无可应用代码")
    return {"task": spec["file"], "run": i, "code": code_present, "sig_ok": sig_ok,
            "tool_call": tool_call, "tool_target_ok": tool_target_ok,
            "truncated": r["finish"] == "length", "sec": sec,
            "pass": ok, "why": why[:48],
            "reasoning": r["reasoning"], "out": r["out"]}


def classify(row: dict) -> str:
    if not row["code"]:
        return "A_不出码"
    if not row["sig_ok"] or row["tool_target_ok"] is False:
        return "B_说明不足"
    return "C_能力不足" if not row["pass"] else "D_成功"


def main() -> int:
    rows = []
    for spec in S.SPECS:
        for i in range(1, REPEATS + 1):
            r = probe_one(spec, i)
            r["class"] = classify(r)
            rows.append(r)
            print(f"{spec['file']:10s} #{i} code={'y' if r['code'] else 'n'} "
                  f"sig={'y' if r['sig_ok'] else 'n'} tool={r['tool_call']} "
                  f"trunc={'y' if r['truncated'] else 'n'} {r['sec']:5.1f}s "
                  f"pass={'y' if r['pass'] else 'n'} {r['class']}", flush=True)

    print("\n── 五埋点汇总 ──")
    n = len(rows)
    for key, label in (("code", "出码率"), ("sig_ok", "签名正确率"),
                       ("truncated", "截断率"), ("pass", "PASS 率")):
        c = sum(1 for x in rows if x[key])
        print(f"  {label:10s} {c}/{n} = {c / n:.2f}")
    tc = [x for x in rows if x["tool_call"]]
    print(f"  {'工具调用率':10s} {len(tc)}/{n} = {len(tc) / n:.2f}"
          + (f"（target 正确 {sum(1 for x in tc if x['tool_target_ok'])}/{len(tc)}）" if tc else ""))
    print(f"  {'单跳耗时':10s} 中位 {sorted(x['sec'] for x in rows)[n // 2]}s")

    print("\n── 死法分布 ──")
    for cls in ("A_不出码", "B_说明不足", "C_能力不足", "D_成功"):
        c = sum(1 for x in rows if x["class"] == cls)
        print(f"  {cls:12s} {c}/{n}")

    b_share = sum(1 for x in rows if x["class"] == "B_说明不足") / n
    print(f"\n判定：B（说明不足，协议唯一能救的一类）占 {b_share:.0%}。"
          + ("→ 达到可投入门槛（≥30%），B 层值得修。"
             if b_share >= 0.3 else "→ 未达门槛，先修任务粒度或换样本，别投 B 层。"))

    (ROOT / "probe_death.json").write_text(
        json.dumps({"model": MODEL, "budget": BUDGET, "repeats": REPEATS, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
