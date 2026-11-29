"""v_lean 的防护：不带信封、默认生效。

实测（fix_probe.py）：ENVELOPE + TOOLS 两段共约 1.4KB，产出率 3/3 → 0/3。
所以「lean 不带信封」不是风格偏好，是实验结论，必须有测试盯着。
"""
from __future__ import annotations

import build_system as bs


def test_default_slot_is_lean():
    assert bs.build_system() == bs.build_system("v_lean")


def test_lean_has_no_envelope_or_tools():
    s = bs.build_system("v_lean").decode("utf-8")
    assert "# ENVELOPE" not in s
    assert "# TOOLS" not in s
    assert "# CONTROL LAW" in s and "# SYSTEM SLOT: v_lean" in s


def test_lean_is_small():
    """686B 是实测最优档；涨到 1.4KB 以上就该怀疑信封段又混进来了。"""
    assert len(bs.build_system("v_lean")) < 1000


def test_carries_envelope_slots_do_have_envelope():
    proto = bs.load_protocol()
    for slot in proto["slots"]["carries_envelope"]:
        body = bs.build_system(slot).decode("utf-8")
        assert "# ENVELOPE" in body, slot
        assert "# TOOLS" in body, slot


def test_lean_still_carries_control_law():
    """控制律是不可让步的那部分，瘦身也不许丢。"""
    body = bs.build_system("v_lean").decode("utf-8")
    assert "能 verify 的，别问" in body
    assert "没有 verify 返回结构化 PASS" in body
