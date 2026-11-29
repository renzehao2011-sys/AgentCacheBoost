"""思考膨胀指标：用前后半程倍数，不用「思考/正文占比」。"""
from __future__ import annotations

import reasoning_growth as RG


def test_steady_is_ok():
    assert RG.growth([100, 100, 100, 100])["verdict"] == "OK"


def test_growing_is_watch():
    # 后半程是前半程的 2 倍
    g = RG.growth([100, 100, 200, 200])
    assert g["verdict"] == "WATCH" and g["ratio"] == 2.0


def test_runaway_is_inflate():
    g = RG.growth([100, 100, 300, 300])
    assert g["verdict"] == "INFLATE" and g["ratio"] == 3.0


def test_single_turn_is_na():
    assert RG.growth([500])["verdict"] == "N/A"


def test_high_ratio_of_one_turn_is_not_flagged():
    """一条很长的思考不该被判膨胀 —— 那是「话多」，不是「越干越纠结」。"""
    assert RG.growth([5000, 5000])["verdict"] == "OK"


def test_line_contains_verdict():
    assert "reasoning" in RG.line([100, 100, 300, 300])
