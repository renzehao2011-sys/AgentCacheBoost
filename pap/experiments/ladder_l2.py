"""ladder_l2.py —— 难度阶梯第二级：50 行单函数，触发锚点。

与 L1 的唯一差别是文件从 14 行撑到 50 行（越过 ANCHOR_MIN_LINES=40），任务完全相同。
于是第一次能测到「detail 开/关」的净效果：

  detail=False → 第一次锚点，之后一直锚点：模型看得到有哪些函数，看不到函数体
  detail=True  → 第一次锚点，第二次全文：模型看得到函数体

判据：detail=True 应明显好于 detail=False。若两者一样，说明锚点白给。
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
SPEC = ab.TASKS[1]
TASK = "给 src/coupon.py 的 stack 增加门槛券支持：" + SPEC["spec"]
# 50 行：docstring + 常量 + 三个函数，越过 ANCHOR_MIN_LINES 但不至于难到分不出信号
BASE = '''"""优惠券叠加结算。

按列表顺序依次应用，每步后结果不低于 0。
"""
from __future__ import annotations

# 单张券的减免上限，防止 pct 叠乘溢出
MAX_SINGLE = 1000


def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券，返回最终价格。

    参数:
        price: 原始价格（元）
        coupons: 每项是 dict，type 取 amount / pct，value 是数值
    返回:
        int，全程整数运算，pct 用 // 向下取整
    """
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


def preview(price: int, coupons: list[dict]) -> str:
    """给前端的一行预览文本。"""
    r = stack(price, coupons)
    return f"{price} -> {r}"


def discount_of(price: int, coupons: list[dict]) -> int:
    """返回总优惠额，不小于 0。"""
    return max(0, price - stack(price, coupons))
'''
ENV_HINT = ("\n\n完成后按下面模板给一份三区信封，代码块放在 NOTE 之后：\n"
            + E.ENV_SPEC["literal_template"].rstrip() + "\n\nNOTE 不超过 120 字。")


def once(detail: bool, i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src" / "coupon.py").write_text(BASE, encoding="utf-8")
    (d / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n",
        encoding="utf-8")
    (d / "tests" / "test_coupon.py").write_text(SPEC["test"], encoding="utf-8")
    mandate = {"id": f"l2-{i}", "issuer": "probe", "risk": "L1",
               "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 6, "wall_sec": 300}, "ttl_sec": 600}
    ir = {"intent": "modify", "mandate": mandate, "scope": {"paths": ["src/coupon.py"]},
          "accept": ["x"]}
    orig = runner._should_detail
    if not detail:
        runner._should_detail = lambda obs_ctx, target: False
    try:
        res = runner.drive(root=d, task=TASK, ir=ir, mandate=mandate, slot="v_lean",
                           call=lambda s, u, m: {"text": ab._call(s, u + ENV_HINT, m,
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
            if r["evidence"]:
                print(f"    证据: {r['evidence'][0][:150]}", flush=True)
    print("\n── L2（50 行 / 触发锚点 / 同一任务）──")
    for detail in (False, True):
        sel = [r for r in rows if r["detail"] == detail]
        print(f"  detail={detail!s:5s} PASS {sum(r['pass'] for r in sel)}/{len(sel)}")
    a = [r for r in rows if not r["detail"]]
    b = [r for r in rows if r["detail"]]
    print(f"\n判据：detail=True 应优于 detail=False。"
          f"当前 {sum(r['pass'] for r in b)}/{len(b)} vs {sum(r['pass'] for r in a)}/{len(a)}")
    (ROOT / "results" / "ladder_l2.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
