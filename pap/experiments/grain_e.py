"""grain_e.py —— E 组：拆开「位置论」与「脚手架论」。

三档对照（coupon 域，flash，每格 5 次）：
  B  docstring 里 dict 示例写键名 + 完整语义      （已知 25/30）
  D  骨架 + 键名靠 spec，docstring 不写键          （已知 9/30）
  E  骨架 + 键名写成声明槽（K_AMOUNT = "amount"）+ 极简语义

判读：
  E ≈ B → 有可填充的声明槽就够了，语义详略不是关键 → 脚手架论
  E ≈ D → 声明槽也不够，还差语义细节 → 位置/信息量论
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
import granularity as G

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000
REPEATS = 5
MODEL = "deepseek-flash"

E_SKELETONS = {
    "T1_pct": '''K_AMOUNT = "amount"    # value 是减多少钱
K_PCT = "pct"          # value 是减百分之几


def stack(price, coupons):
    """按顺序应用优惠券。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T2_threshold": '''K_AMOUNT = "amount"       # value 是减多少钱
K_PCT = "pct"             # value 是减百分之几
K_THRESHOLD = "threshold"  # min 是门槛，value 是减多少


def stack(price, coupons):
    """按顺序应用优惠券。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T3_cap": '''K_AMOUNT = "amount"
K_PCT = "pct"
K_THRESHOLD = "threshold"


def stack(price, coupons):
    """按顺序应用优惠券，总优惠不超过原价一半。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T4_limit3": '''K_AMOUNT = "amount"
K_PCT = "pct"


def stack(price, coupons):
    """按顺序应用前 3 张券。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T5_sort": '''K_AMOUNT = "amount"
K_PCT = "pct"


def stack(price, coupons):
    """按 value 从大到小应用优惠券。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T6_tuple": '''K_AMOUNT = "amount"
K_PCT = "pct"


def stack(price, coupons):
    """返回 (最终价, 用掉的券数)。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
}


def task_e(spec: dict) -> str:
    sk = E_SKELETONS[spec["id"]]
    return (f"src/coupon.py 现有骨架如下：\n\n```python\n{sk}```\n\n"
            f"{spec['spec']}\n只补 TODO 处的函数体，不要改函数签名和上面的常量。输出完整文件。")


def main() -> int:
    system = bs.build_system("v_lean").decode("utf-8")
    rows = []
    for spec in ab.TASKS:
        for i in range(1, REPEATS + 1):
            r = ab._call(system, task_e(spec), BUDGET, MODEL)
            code = ab._extract_code(r["text"])
            ok, why = ab._apply_and_test(spec, code) if code else (False, "empty")
            drift = G.detect_drift(code) if code else []
            rows.append({"task": spec["id"], "run": i, "code": bool(code), "pass": ok,
                         "drift": drift, "class": G.census(code, ok)})
            print(f"E {spec['id']:12s} #{i} code={'y' if code else 'n'} "
                  f"pass={'y' if ok else 'n'} {rows[-1]['class']}"
                  + (f" drift={drift}" if drift else ""), flush=True)
    n = len(rows)
    print("\n── E 组汇总 ──")
    print(f"  PASS {sum(r['pass'] for r in rows)}/{n} | "
          f"漂移 {sum(1 for r in rows if r['class']=='字段漂移')} | "
          f"不出码 {sum(1 for r in rows if r['class']=='不出码')}")
    print("  对照：B=25/30（不出码 5） D=9/30（不出码 17） ACCEPT=9/30（不出码 19）")
    (ROOT / "grain_e.json").write_text(
        json.dumps({"model": MODEL, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
