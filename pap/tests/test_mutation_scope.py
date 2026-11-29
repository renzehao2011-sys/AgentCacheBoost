"""改动范围检查：模型不许「顺手改不该改的」。

实测的三种失控（见 README 0.39）：
  g05  把 stack 改名/删掉        → ImportError: cannot import name 'stack'
  g16  任务是补 docstring，它改签名 → stack() takes 1 positional argument
  g12  改一处取整，重写并删分支    → KeyError: 'threshold'
"""
from __future__ import annotations

import pathlib
import tempfile

import pytest

from executor import Worker

BASE = '''from __future__ import annotations


def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券。"""
    total = price
    for c in coupons:
        if c["type"] == "amount":
            total -= c["value"]
        elif c["type"] == "threshold":
            if total >= c.get("min", 0):
                total -= c["value"]
        elif c["type"] == "pct":
            total = total * (100 - c["value"]) // 100
        total = max(0, total)
    return int(total)


def other(x: int) -> int:
    return x * 2
'''


def _worker(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/coupon.py").write_text(BASE, encoding="utf-8")
    return Worker(tmp_path, {"risk": "L1", "scope": {"paths": ["src/coupon.py"]}})


def test_rename_is_rejected(tmp_path):
    """g05 的失败模式：把 stack 改名。"""
    w = _worker(tmp_path)
    src = "def apply(price, coupons):\n    return 1\n"
    with pytest.raises(ValueError, match="没有 def stack"):
        w.replace_function("src/coupon.py", "stack", src, dry_run=False)


def test_signature_change_is_rejected(tmp_path):
    """g16 的失败模式：任务是补文档，它改签名。"""
    w = _worker(tmp_path)
    src = 'def stack(value, pct=None):\n    """在。"""\n    return 0\n'
    with pytest.raises(ValueError, match="参数列表被改了"):
        w.replace_function("src/coupon.py", "stack", src, dry_run=False)


def test_signature_change_allowed_when_asked(tmp_path):
    """任务真要改签名时必须放行，否则拦住的就是正确行为（如 g11 要加 sorted 参数）。"""
    w = _worker(tmp_path)
    src = BASE[BASE.index("def stack"):BASE.index("def other")].replace(
        "def stack(price: int, coupons: list[dict]) -> int:",
        "def stack(price: int, coupons: list[dict], sorted: bool = False) -> int:")
    act = w.replace_function("src/coupon.py", "stack", src,
                             dry_run=False, allow_signature_change=True)
    assert act["applied"]
    assert "sorted: bool = False" in (tmp_path / "src/coupon.py").read_text()


def test_wholesale_shrink_is_rejected(tmp_path):
    """g12 的失败模式：18 行的函数被 4 行取代，删掉了别人的分支。"""
    w = _worker(tmp_path)
    src = "def stack(price, coupons):\n    return sum(c.get('value', 0) for c in coupons)\n"
    with pytest.raises(ValueError, match="行"):
        w.replace_function("src/coupon.py", "stack", src, dry_run=False)


def test_normal_body_edit_passes(tmp_path):
    """只改函数体里一处，应当放行。"""
    w = _worker(tmp_path)
    src = '''def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券。"""
    total = price
    for c in coupons:
        if c["type"] == "amount":
            total -= c["value"]
        elif c["type"] == "threshold":
            if total >= c.get("min", 0):
                total -= c["value"]
        elif c["type"] == "pct":
            total = total * (100 - c["value"]) // 100
        total = max(0, total)
    lo = (price + 1) // 2
    return int(max(total, lo))
'''
    act = w.replace_function("src/coupon.py", "stack", src, dry_run=False)
    assert act["applied"]
    assert "lo = (price + 1) // 2" in (tmp_path / "src/coupon.py").read_text()
