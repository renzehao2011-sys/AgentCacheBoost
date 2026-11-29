"""金标 20 条 × 4 模型回归：verify 失败率涨 1pt 即 block merge 的那道闸。"""
from __future__ import annotations

import regress


def test_golden_regression_all_models():
    r = regress.run(quiet=True)
    assert r["fails"] == [], r["fails"][:5]
    assert r["loop_rate"] < 0.08
    assert r["yuan"] < 0.5
    assert r["checks"] == r["cases"] * r["models"]


def test_golden_single_model_subset():
    r = regress.run(["deepseek_v4_1_flash"], quiet=True)
    assert r["ok"]
