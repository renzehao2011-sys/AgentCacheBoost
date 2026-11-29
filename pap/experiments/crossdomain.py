"""crossdomain.py —— 换域重测：v_lean 的优势是不是只在数值工具域成立。

已知（数值工具域，step_run.SPECS）：
  v_simple 2100B（带信封）0/3；v_lean 686B 3/3。

这里换到 coupon 域（ab.TASKS，6 个递进任务），只改 system，user 用裸任务
（user 结构已证明无损：6/6）。

两域都成立 → 结论可以写成「跨两个域」；只有一域成立 → 结论必须限定域。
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
import build_system as bs

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000


def main() -> int:
    variants = [("v_lean 686B", bs.build_system("v_lean").decode("utf-8")),
                ("v_simple 2100B", bs.build_system("v_simple").decode("utf-8"))]
    rows = []
    print(f"{'system':16s} {'任务':12s} {'出码':>4} {'PASS':>4} 说明")
    for name, system in variants:
        for spec in ab.TASKS:
            nl = ("修改 src/coupon.py 的 stack(price, coupons)。" + spec["spec"] +
                  "\n给出 src/coupon.py 的完整新内容。")
            r = ab._call(system, nl, BUDGET, "deepseek-flash")
            code = ab._extract_code(r["text"])
            ok, why = ab._apply_and_test(spec, code) if code else (False, "无可应用代码")
            rows.append({"system": name, "task": spec["id"], "code": bool(code),
                         "pass": ok, "why": why[:40], "out": r["out"]})
            print(f"{name:16s} {spec['id']:12s} {'y' if code else 'n':>4} "
                  f"{'y' if ok else 'n':>4} {why[:36]}", flush=True)
    print("\n── 汇总（coupon 域，6 任务）──")
    for name, _ in variants:
        sel = [x for x in rows if x["system"] == name]
        print(f"  {name:16s} 出码 {sum(x['code'] for x in sel)}/{len(sel)} "
              f"PASS {sum(x['pass'] for x in sel)}/{len(sel)}")
    (ROOT / "crossdomain.json").write_text(
        json.dumps({"rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
