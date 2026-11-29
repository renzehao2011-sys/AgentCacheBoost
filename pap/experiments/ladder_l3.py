"""ladder_l3.py —— 难度阶梯第三级：80 行 3 函数，改**现有分支内部逻辑**。

与 L2 的唯一变量是任务性质：L2 是「加一个独立 elif」（看签名就够），
L3 是「改现有分支的算法」（必须看到实现才知道现在怎么算）。

信封配置采用 fmt_placement 的胜者 C（末尾模板 + user 首行硬指令，格式错误轮次 0）。

判据：detail 开/关的差距应 ≥ L2 的 2 条。若反而更小，说明 40 行是分水岭，
锚点阈值该按任务类型定而不是行数。
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile

import ab
import envelope as E
import runner

ROOT = pathlib.Path(__file__).resolve().parent
TEMPLATE = E.ENV_SPEC["literal_template"].rstrip()
HARD = ("# 输出格式\n每一轮回复必须以 `=== META ===` 开头，按下面模板给三区；代码块放在 NOTE 之后。\n"
        + TEMPLATE + "\n\n")
TASK = ("修改 src/coupon.py：pct 券的取整方式从「整数向下取整」改成「四舍五入到整数」"
        "（末位 0.5 向上）。其余分支、顺序、签名都不许动。")
# 80 行：三个函数 + 常量 + 注释，且 stack 内部有完整分支——看不到实现就不知道该改哪行
BASE = '''"""优惠券叠加结算。

按列表顺序依次应用，每步后结果不低于 0。
"""
from __future__ import annotations

# 单张券的减免上限，防止 pct 叠乘溢出
MAX_SINGLE = 1000

# 支持的券类型，顺序即应用顺序
TYPES = ("amount", "pct", "threshold")


def _round_half_down(n: int) -> int:
    """整数除法后不做任何补偿 —— 当前 pct 走这条（向下取整）。"""
    return n


def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券，返回最终价格。

    参数:
        price: 原始价格（元）
        coupons: 每项是 dict，type 取 amount / pct / threshold，value 是数值
    返回:
        int，全程整数运算

    实现说明:
        pct 分支的取整方式见实现本身，改动只许动这一处。
    """
    total = price
    for c in coupons:
        t = c["type"]
        v = c.get("value", 0)
        if t == "amount":
            total -= v
        elif t == "pct":
            total = _round_half_down(total * (100 - v) // 100)
        elif t == "threshold":
            if total >= c.get("min", 0):
                total -= v
        total = max(0, total)
    return int(total)


def preview(price: int, coupons: list[dict]) -> str:
    """给前端的一行预览文本。"""
    r = stack(price, coupons)
    return f"{price} -> {r}"


def discount_of(price: int, coupons: list[dict]) -> int:
    """返回总优惠额，不小于 0。"""
    return max(0, price - stack(price, coupons))


def validate(coupons: list[dict]) -> list[str]:
    """返回问题列表，空表示合法。"""
    errs = []
    for i, c in enumerate(coupons):
        if c.get("type") not in TYPES:
            errs.append(f"#{i} 未知类型 {c.get('type')!r}")
        if not isinstance(c.get("value", 0), int):
            errs.append(f"#{i} value 必须是 int")
    return errs
'''
TEST = '''from coupon import stack


def test_half_rounds_up():
    # 95 * 0.9 = 85.5 → 四舍五入 86（向下取整会是 85）
    assert stack(95, [{"type": "pct", "value": 10}]) == 86


def test_normal_pct():
    assert stack(100, [{"type": "pct", "value": 10}]) == 90


def test_amount_untouched():
    assert stack(100, [{"type": "amount", "value": 30}]) == 70


def test_threshold_untouched():
    assert stack(150, [{"type": "threshold", "min": 100, "value": 20}]) == 130
'''


def once(detail: bool, i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src" / "coupon.py").write_text(BASE, encoding="utf-8")
    (d / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n",
        encoding="utf-8")
    (d / "tests" / "test_coupon.py").write_text(TEST, encoding="utf-8")
    mandate = {"id": f"l3-{i}", "issuer": "p", "risk": "L1",
               "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 6, "wall_sec": 300}, "ttl_sec": 600}
    ir = {"intent": "modify", "mandate": mandate, "scope": {"paths": ["src/coupon.py"]},
          "accept": ["x"]}
    orig = runner._should_detail
    if not detail:
        runner._should_detail = lambda obs_ctx, target: False
    try:
        res = runner.drive(root=d, task=TASK, ir=ir, mandate=mandate, slot="v_lean",
                           call=lambda s, u, m: {"text": ab._call(HARD + s, u, m,
                                                                  "deepseek-flash")["text"]},
                           test_path="tests/test_coupon.py", max_turns=6)
    finally:
        runner._should_detail = orig
    ev = [t.detail for t in res.turns if t.kind == "mutate"][-1:]
    out = {"detail": detail, "run": i, "verify": res.verify,
           "turns": [t.kind for t in res.turns], "evidence": ev,
           "pass": res.verify.startswith("PASS")}
    shutil.rmtree(d)
    return out


def main() -> int:
    rows = []
    for detail in (False, True):
        for i in range(1, 6):
            r = once(detail, i)
            rows.append(r)
            print(f"detail={detail} #{i} {r['verify'][:30]} {r['turns']}", flush=True)
            if r["evidence"] and not r["pass"]:
                print(f"    证据: {r['evidence'][0][:160]}", flush=True)
    print("\n── L3（80 行 / 改现有分支 / 硬指令配置）──")
    for detail in (False, True):
        sel = [r for r in rows if r["detail"] == detail]
        print(f"  detail={detail!s:5s} PASS {sum(r['pass'] for r in sel)}/{len(sel)}")
    a = [r for r in rows if not r["detail"]]
    b = [r for r in rows if r["detail"]]
    d_off, d_on = sum(r["pass"] for r in a), sum(r["pass"] for r in b)
    print(f"\n差距 {d_on - d_off} 条（L2 是 2 条）")
    print("判据：差距应 ≥2。若更小，说明 40 行是分水岭，锚点阈值该按任务类型定。")
    (ROOT / "results" / "ladder_l3.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
