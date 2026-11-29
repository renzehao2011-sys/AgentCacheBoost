"""grain_pro.py —— 换模型复验：B（docstring 声明槽+完整语义）vs ACCEPT（末尾禁止条款）。

同族换模型（flash → v4-pro）只能回答「能力档是否相关」，不回答「跨架构是否成立」。
本机只有 deepseek 的 key，非 deepseek 那格做不了，如实标注。

v4-pro 单次 45-170s，所以每格缩到 2 任务 × 5 次（T2 漂移关键 + T1 对照），
重复次数优先于任务条数。
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import json
import pathlib
import sys

import ab
import accept_probe as A
import build_system as bs
import granularity as G

ROOT = pathlib.Path(__file__).resolve().parent.parent
# 5000 实测 7/7 全部 finish=length（reasoning 吃满）→ 预算错配，按 quirks 的 min 抬到 8000
BUDGET = 8000
REPEATS = 5
# 预算抬高后单次更慢：缩到漂移关键的一个任务，把 5 次重复跑满
TASKS = [ab.TASKS[1]]                   # T2_threshold


def main() -> int:
    system = bs.build_system("v_lean").decode("utf-8")
    rows = []
    for cond in ("B", "ACCEPT"):
        for spec in TASKS:
            task = G.coupon_task(spec, "B") if cond == "B" else A.coupon_task(spec)
            for i in range(1, REPEATS + 1):
                r = ab._call(system, task, BUDGET, "deepseek-v4-pro")
                code = ab._extract_code(r["text"])
                ok, why = ab._apply_and_test(spec, code) if code else (False, "empty")
                drift = G.detect_drift(code) if code else []
                row = {"cond": cond, "task": spec["id"], "run": i, "code": bool(code),
                       "pass": ok, "drift": drift, "class": G.census(code, ok),
                       "finish": r["finish"], "reasoning": r["reasoning"]}
                rows.append(row)
                print(f"{cond:7s} {spec['id']:12s} #{i} code={'y' if row['code'] else 'n'} "
                      f"pass={'y' if ok else 'n'} {row['class']} "
                      f"finish={r['finish']} rsn={r['reasoning']}", flush=True)
    print("\n── v4-pro 对照 ──")
    for cond in ("B", "ACCEPT"):
        sel = [r for r in rows if r["cond"] == cond]
        print(f"  {cond:7s} PASS {sum(r['pass'] for r in sel)}/{len(sel)} | "
              f"漂移 {sum(1 for r in sel if r['class']=='字段漂移')} | "
              f"不出码 {sum(1 for r in sel if r['class']=='不出码')}")
    (ROOT / "grain_pro.json").write_text(
        json.dumps({"model": "deepseek-v4-pro", "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
