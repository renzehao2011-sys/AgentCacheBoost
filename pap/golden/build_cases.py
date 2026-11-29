"""build_cases.py —— 生成金标 20 条。

四个前置决定（G1–G4），先写死在这里，不留给"以后再想"：

G1 来源     ：① ladder 的 L1/L2/L3 现成任务（真实跑过、有对照数字）② demo_ws 的真实任务 ③ 新造变体
              真实来源 ≥8 条，新造 ≤60%（=12 条）
G2 难度分布 ：按起始文件行数分三档，各 ≥6 条 —— L1 <40 行 / L2 40–80 / L3 >80
G3 通过定义 ：只认 `verify PASS`，不认模型自称、不认自然语言验收
G4 五步记录 ：每步一行（模块/输入摘要/输出摘要/判据），任一步缺行即该条不算通过

每条输出 golden/cases/<id>.json：
    {"id", "level", "task", "base": {"src/x.py": "..."}, "test": "pytest 断言源码", "source"}
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(ROOT.parent / "experiments"))

import ab
import ladder_l2 as L2
import ladder_l3 as L3

# ── 复用的基底 ────────────────────────────────────────────────
BASE_SMALL = '''from __future__ import annotations


def stack(price: int, coupons: list[dict]) -> int:
    total = price
    for c in coupons:
        t = c["type"]
        v = c.get("value", 0)
        if t == "amount":
            total -= v
        elif t == "pct":
            total = total * (100 - v) // 100
        total = max(0, total)
    return int(total)
'''

CASES: list[dict] = []


def add(cid: str, level: str, task: str, base: dict[str, str], test: str, source: str):
    CASES.append({"id": cid, "level": level, "task": task, "base": base, "test": test, "source": source})


# ── L1：起始文件 < 40 行 ─────────────────────────────────────
add("g01_threshold", "L1", "改 src/coupon.py：给 stack 增加门槛券支持。" + ab.TASKS[1]["spec"],
    {"src/coupon.py": BASE_SMALL}, ab.TASKS[1]["test"], "ladder-L1")
add("g02_t1_pct", "L1", "改 src/coupon.py：" + ab.TASKS[0]["spec"], {"src/coupon.py": BASE_SMALL},
    ab.TASKS[0]["test"], "ladder-T1")
add("g03_floor_guard", "L1", "修 src/coupon.py：整单优惠后不得为负（当前会返回负数）。",
    {"src/coupon.py": BASE_SMALL.replace("        total = max(0, total)\n", "")},
    'from src.coupon import stack\ndef test_floor(): assert stack(100,[{"type":"amount","value":150}])==0\n'
    'def test_ok(): assert stack(100,[{"type":"amount","value":30}])==70\n', "new")
add("g04_int_return", "L1", "修 src/coupon.py：stack 必须返回 int，当前 pct 分支可能返回 float。",
    {"src/coupon.py": BASE_SMALL.replace("total = total * (100 - v) // 100", "total = total * (100 - v) / 100")},
    'from src.coupon import stack\ndef test_int(): assert isinstance(stack(100,[{"type":"pct","value":10}]),int)\n'
    'def test_val(): assert stack(100,[{"type":"pct","value":10}])==90\n', "new")
add("g05_t3_cap", "L2", "改 src/coupon.py：" + ab.TASKS[2]["spec"],
    {"src/coupon.py": L2.BASE.replace('        elif t == "pct":', '        elif t == "threshold":\n'
                                      '            if total >= c.get("min", 0):\n'
                                      '                total -= v\n        elif t == "pct":')},
    ab.TASKS[2]["test"], "ladder-T3(改编起步态)")
add("g06_coupon_count", "L1", "给 src/coupon.py 增加函数 count_coupons(coupons) 返回券的张数。",
    {"src/coupon.py": BASE_SMALL},
    'from src.coupon import count_coupons\ndef test_n(): assert count_coupons([{"type":"amount","value":1}]*3)==3\n'
    'def test_empty(): assert count_coupons([])==0\n', "new")

# ── L2：起始文件 40–80 行 ────────────────────────────────────
add("g07_threshold_40", "L2", L2.TASK, {"src/coupon.py": L2.BASE}, L2.SPEC["test"], "ladder-L2")
add("g08_cap_40", "L2", "给 src/coupon.py 增加 cap 券（总优惠不超过原价 50%）。",
    {"src/coupon.py": L2.BASE},
    'from src.coupon import stack\ndef test_cap(): assert stack(100,[{"type":"amount","value":80}])==50\n'
    'def test_normal(): assert stack(100,[{"type":"amount","value":20}])==80\n', "new")
add("g09_preview_fix", "L2", "修 src/coupon.py 的 preview：它应返回 '原价 -> 实付'，当前格式不对。",
    {"src/coupon.py": L2.BASE.replace('return f"{price} -> {r}"', 'return f"{r}"')},
    'from src.coupon import preview\ndef test_fmt(): assert preview(100,[{"type":"amount","value":30}])=="100 -> 70"\n',
    "new")
add("g10_discount_floor", "L2", "修 src/coupon.py 的 discount_of：优惠额不得为负。",
    {"src/coupon.py": L2.BASE.replace("return max(0, price - stack(price, coupons))",
                                      "return price - stack(price, coupons)")},
    'from src.coupon import discount_of\ndef test_neg(): assert discount_of(10,[{"type":"amount","value":30}])==0\n'
    'def test_pos(): assert discount_of(100,[{"type":"amount","value":30}])==30\n', "new")
add("g11_strict_order", "L2", "给 src/coupon.py 的 stack 增加 sorted 参数：为 True 时先按 type 排序再应用。",
    {"src/coupon.py": L2.BASE},
    'from src.coupon import stack\n'
    'def test_sorted(): assert stack(100,[{"type":"pct","value":50},{"type":"amount","value":30}],sorted=True)==20\n'
    'def test_plain(): assert stack(100,[{"type":"pct","value":50},{"type":"amount","value":30}])==20\n', "new")

# ── L3：起始文件 > 80 行 ────────────────────────────────────
add("g12_round_half_up", "L3", L3.TASK if "src/coupon.py" in L3.TASK else "改 src/coupon.py：" + L3.TASK, {"src/coupon.py": L3.BASE}, L3.TEST, "ladder-L3")
add("g13_validate_more", "L3", "给 src/coupon.py 的 validate 增加一条：value 不得为负。",
    {"src/coupon.py": L3.BASE},
    'from src.coupon import validate\n'
    'def test_neg(): assert validate([{"type":"amount","value":-5}])\n'
    'def test_ok(): assert validate([{"type":"amount","value":5}])==[]\n', "new")
add("g14_discount_of_fix", "L3", "修 src/coupon.py 的 discount_of：它调用了不存在的函数名。",
    {"src/coupon.py": L3.BASE.replace("return max(0, price - stack(price, coupons))",
                                      "return max(0, price - apply(price, coupons))")},
    'from src.coupon import discount_of\ndef test_v(): assert discount_of(100,[{"type":"amount","value":30}])==30\n',
    "new")
add("g15_add_type", "L3", "给 src/coupon.py 增加新券型 {'type':'gift','value':v}：直接减 v，但不低于 0。",
    {"src/coupon.py": L3.BASE},
    'from src.coupon import stack\ndef test_gift(): assert stack(100,[{"type":"gift","value":30}])==70\n'
    'def test_gift_floor(): assert stack(10,[{"type":"gift","value":30}])==0\n', "new")
add("g16_docstring", "L3", "给 src/coupon.py 的 stack 补充 docstring，写明参数与返回类型（不影响行为）。",
    {"src/coupon.py": L3.BASE.replace('''    """按顺序应用优惠券，返回最终价格。''', '''    """在。''')},
    'from src.coupon import stack\nimport inspect\n'
    'def test_doc(): assert "参数" in (stack.__doc__ or "") or len(stack.__doc__ or "")>40\n'
    'def test_ok(): assert stack(100,[{"type":"amount","value":30}])==70\n', "new")

# ── 真实来源补充：demo_ws 的任务 ─────────────────────────────
sys.path.insert(0, str(ROOT.parent / "demo_ws"))
add("g17_demo_floor", "L1",
    "把优惠券叠加规则从 UI 层下沉到 domain 层：修 src/coupon.py 使满减叠加后不低于 0，"
    "验收 pytest tests/test_coupon.py 全绿；不许动其它文件。",
    {"src/coupon.py": '"""UI 层残留的优惠券叠加逻辑（待下沉）。"""\n\n\n'
                      'def stack(price: int, coupons: list[int]) -> int:\n    total = price\n'
                      '    for c in coupons:\n        total -= c\n    return total\n'},
    'from src.coupon import stack\n'
    'def test_stack_floor(): assert stack(100,[30,30,30,30])==0\n'
    'def test_stack_sum(): assert stack(100,[30,20])==50\n', "demo_ws")

# ── 补齐到 20 条（L1/L2/L3 各 ≥6）────────────────────────────
add("g18_t5_sort", "L3", "改 src/coupon.py：" + ab.TASKS[4]["spec"],
    {"src/coupon.py": L3.BASE}, ab.TASKS[4]["test"], "ladder-T5(改编起步态)")
add("g19_t4_limit3", "L2", "改 src/coupon.py：" + ab.TASKS[3]["spec"], {"src/coupon.py": L2.BASE},
    ab.TASKS[3]["test"], "ladder-T4(改编起步态)")
add("g20_t6_tuple", "L3", "改 src/coupon.py：" + ab.TASKS[5]["spec"], {"src/coupon.py": L3.BASE},
    ab.TASKS[5]["test"], "ladder-T6(改编起步态)")


def main() -> int:
    out = ROOT / "cases"
    out.mkdir(parents=True, exist_ok=True)
    for c in CASES:
        (out / f"{c['id']}.json").write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")
    lv = {}
    src = {}
    for c in CASES:
        lv[c["level"]] = lv.get(c["level"], 0) + 1
        src[c["source"]] = src.get(c["source"], 0) + 1
    print(f"生成 {len(CASES)} 条 → {out}")
    print("难度分布:", lv, "（要求各 ≥6）")
    print("来源分布:", src, "（要求真实来源 ≥8）")
    real = sum(v for k, v in src.items() if k != "new")
    print(f"真实来源 {real}/20（新造 {20-real}，要求 ≤12）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
