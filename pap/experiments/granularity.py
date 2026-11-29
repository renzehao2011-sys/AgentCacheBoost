"""granularity.py —— 任务粒度改造：H1（字段漂移）与 H2（不出码）分开测。

假设见 HYPOTHESES_GRAIN.md，跑前已定死。这里只负责把两类失败数清楚，不许合并成一个 PASS。

三个条件，唯一变量是「给模型多少结构」：

  A 原粒度：给完整文件让模型重写
  B 骨架：给签名 + docstring（键名写死）+ 只补函数体
  C 骨架 + 显式授权：追加「函数体内可自由实现」

Census 三类，互斥：
  字段漂移  出码了，但代码里出现 spec 不允许的键名（模型把 amount 换成 discount）
  不出码    没有可抽取的代码块
  其它      出码且键名对，但测试不过 / PASS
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

import ab
import build_system as bs
import step_run as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000
REPEATS = 5
MODEL = "deepseek-flash"

# spec 允许的券类型；出现表外的词就算字段漂移
ALLOWED_TYPES = {"amount", "pct", "threshold", "bogo"}
DRIFT_WORDS = {"discount", "percent", "percentage", "fixed", "rate", "value_type",
               "flat", "minus", "ratio"}

COUPON_SKELETONS = {
    "T1_pct": '''def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券，返回 int。

    coupon 是 dict，type 只能是 "amount" 或 "pct"：
      {"type": "amount", "value": 30}   减 30 元
      {"type": "pct", "value": 20}      减 20%（按当前小计）
    结果不低于 0，四舍五入取整。
    """
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T2_threshold": '''def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券，返回 int。

    coupon 是 dict，type 只能是 "amount"、"pct"、"threshold"：
      {"type": "amount", "value": 30}                  减 30 元
      {"type": "pct", "value": 20}                     减 20%（按当前小计）
      {"type": "threshold", "min": 100, "value": 20}   当前小计 >= min 时才减 value
    结果不低于 0，四舍五入取整。
    """
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T3_cap": '''def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券，返回 int。

    type 只能是 "amount"、"pct"、"threshold"，语义同上一条任务。
    额外限制：总优惠不超过原价 50%，即返回值 >= ceil(price * 0.5)。
    """
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T4_limit3": '''def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券，返回 int。

    type 只能是 "amount"、"pct"。一次最多使用前 3 张券，超出部分忽略。
    结果不低于 0。
    """
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T5_sort": '''def stack(price: int, coupons: list[dict]) -> int:
    """应用优惠券，返回 int。

    type 只能是 "amount"、"pct"。应用顺序不看列表顺序，按每张券的 value 从大到小排序。
    结果不低于 0。
    """
    # TODO: 只补这里
    raise NotImplementedError
''',
    "T6_tuple": '''def stack(price: int, coupons: list[dict]) -> tuple[int, int]:
    """应用优惠券，返回 (最终价, 实际用掉的券数)。

    type 只能是 "amount"、"pct"；未知 type 直接忽略且不计入用掉的券数。
    结果不低于 0。
    """
    # TODO: 只补这里
    raise NotImplementedError
''',
}

NUM_SKELETONS = {
    "mod_1.py": '''def clamp(x, lo, hi):
    """返回被夹在 [lo, hi] 之间的 x。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
    "mod_2.py": '''def is_even(n):
    """偶数返回 True，奇数返回 False。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
    "mod_3.py": '''def safe_div(a, b):
    """b 为 0 时返回 0.0，否则返回 a / b。"""
    # TODO: 只补这里
    raise NotImplementedError
''',
}


MIN_SKELETON = """def stack(price, coupons):
    # TODO: 按任务说明实现
    raise NotImplementedError
"""


def coupon_task(spec: dict, cond: str) -> str:
    head = "修改 src/coupon.py 的 stack(price, coupons)。"
    body = spec["spec"]
    if cond == "A":
        return f"{head}{body}\n给出 src/coupon.py 的完整新内容。"
    sk = MIN_SKELETON if cond == "D" else COUPON_SKELETONS[spec["id"]]
    txt = (f"src/coupon.py 现有骨架如下：\n\n```python\n{sk}```\n\n"
           f"{body}\n只补 TODO 处的函数体，不要改函数签名。输出完整文件。")
    if cond == "C":
        txt += "\n函数体内可以自由实现，不必受现有注释约束。"
    return txt


def num_task(spec: dict, cond: str) -> str:
    if cond == "A":
        return spec["task"]
    sk = NUM_SKELETONS[spec["file"]]
    txt = (f"src/{spec['file']} 现有骨架如下：\n\n```python\n{sk}```\n\n"
           f"只补 TODO 处的函数体，不要改函数签名和 docstring。输出完整文件。")
    if cond == "C":
        txt += "\n函数体内可以自由实现，不必受现有注释约束。"
    return txt


def detect_drift(code: str) -> list[str]:
    words = set(re.findall(r"[\"']([a-zA-Z_]{3,})[\"']", code))
    return sorted(words & DRIFT_WORDS)


def census(code: str, ok: bool) -> str:
    if not code.strip():
        return "不出码"
    if not ok and detect_drift(code):
        return "字段漂移"
    return "其它"


def run_domain(name: str, cases: list[dict], task_mk, conds=("A", "B", "C")) -> list[dict]:
    system = bs.build_system("v_lean").decode("utf-8")   # 红线：system 锁定
    rows = []
    for cond in conds:
        for spec in cases:
            for i in range(1, REPEATS + 1):
                r = ab._call(system, task_mk(spec, cond), BUDGET, MODEL)
                code = ab._extract_code(r["text"])
                ok, why = ab._apply_and_test(spec, code) if code else (False, "empty")
                drift = detect_drift(code) if code else []
                row = {"domain": name, "cond": cond, "task": spec.get("id") or spec["file"],
                       "run": i, "code": bool(code), "pass": ok,
                       "drift": drift, "class": census(code, ok), "why": why[:40]}
                rows.append(row)
                print(f"{name:6s} {cond} {row['task']:12s} #{i} "
                      f"code={'y' if row['code'] else 'n'} pass={'y' if ok else 'n'} "
                      f"{row['class']}" + (f" drift={drift}" if drift else ""), flush=True)
    return rows


def summary(rows: list[dict]) -> None:
    print("\n── Census（三类互斥计数）──")
    print(f"{'域':8s} {'条件':4s} {'PASS':>6} {'字段漂移':>7} {'不出码':>6} {'其它':>5} {'样本':>5}")
    for domain in ("coupon", "numeric"):
        for cond in ("A", "B", "C", "D"):
            sel = [r for r in rows if r["domain"] == domain and r["cond"] == cond]
            if not sel:
                continue
            n = len(sel)
            c = {k: sum(1 for r in sel if r["class"] == k) for k in ("其它", "字段漂移", "不出码")}
            print(f"{domain:8s} {cond:4s} {sum(r['pass'] for r in sel):6d} "
                  f"{c['字段漂移']:7d} {c['不出码']:6d} {c['其它']:5d} {n:5d}")

    def count(domain, cond, cls):
        return sum(1 for r in rows if r["domain"] == domain and r["cond"] == cond and r["class"] == cls)

    print("\n── H1：字段漂移（判据：T2 类降为 0，且不得新增签名/键名改动）──")
    for cond in ("A", "B", "C", "D"):
        print(f"  {cond}: coupon 字段漂移 {count('coupon', cond, '字段漂移')}"
              f"/{sum(1 for r in rows if r['domain']=='coupon' and r['cond']==cond)}")
    a = count("coupon", "A", "字段漂移")
    b = count("coupon", "B", "字段漂移")
    print(f"  → H1 {'成立' if a > 0 and b == 0 else ('部分' if 0 < b < a else '不成立')}"
          f"（A={a} → B={b}）")

    print("\n── H2：不出码（三态，不许合并）──")
    for domain in ("coupon", "numeric"):
        a_n = count(domain, "A", "不出码")
        b_n = count(domain, "B", "不出码")
        c_n = count(domain, "C", "不出码")
        # B 是「粒度改造」本身；C 是附加的显式授权，单独报告，不许用它盖住 B 的改善
        state = "被治好" if b_n < a_n else ("变差" if b_n > a_n else "无变化")
        extra = "" if c_n == b_n else f"（C 相对 B {'更好' if c_n < b_n else '更差'}，单列）"
        print(f"  {domain:8s} A={a_n} → B={b_n} → C={c_n}  ⇒ {state}{extra}")


def main() -> int:
    # A 原粒度 / B 骨架+完整 docstring / C B+显式授权 / D 骨架+原 spec（极简 docstring）
    rows = run_domain("coupon", ab.TASKS, coupon_task, conds=("A", "B", "C", "D"))
    rows += run_domain("numeric", S.SPECS, num_task)
    summary(rows)
    (ROOT / "granularity.json").write_text(
        json.dumps({"model": MODEL, "budget": BUDGET, "repeats": REPEATS, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
