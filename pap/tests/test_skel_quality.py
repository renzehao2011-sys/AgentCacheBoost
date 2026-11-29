"""骨架质量判据的护栏：只列键名不许过关。"""
from __future__ import annotations

import skel_quality as Q

SLOT_STYLE = '''
K_AMOUNT = "amount"
K_PCT = "pct"

def stack(price, coupons):
    """应用优惠券。"""
    # TODO
'''

LISTING_STYLE = '''
def stack(price, coupons):
    """应用优惠券。

    允许的 type：amount、pct。
    """
    # TODO
'''

PLAIN = '''
def stack(price, coupons):
    """应用优惠券。"""
    # TODO
'''


def test_slot_style_passes():
    assert Q.grade(SLOT_STYLE) == "slots"
    Q.assert_product_grade(SLOT_STYLE)          # 不抛


def test_listing_only_is_rejected():
    """护栏：只把键名列进 docstring = D 组水平，必须判不达标。"""
    assert Q.grade(LISTING_STYLE) == "listing_only"
    try:
        Q.assert_product_grade(LISTING_STYLE)
    except ValueError as exc:
        assert "声明槽" in str(exc)
    else:
        raise AssertionError("只列键名不该过关")


def test_plain_skeleton_is_rejected():
    assert Q.grade(PLAIN) == "none"
    try:
        Q.assert_product_grade(PLAIN)
    except ValueError:
        pass
    else:
        raise AssertionError("空骨架不该过关")


def test_decl_slots_extracted():
    slots = Q.decl_slots(SLOT_STYLE)
    assert slots == {"K_AMOUNT": "amount", "K_PCT": "pct"}


def test_prohibition_style_is_not_product_grade():
    """护栏：把键名写成禁令句（ACCEPT 形态）必须判不达标，不许被当成 slots。"""
    PROHIBIT = '''
def stack(price, coupons):
    """应用优惠券。

    禁用 amount、pct 以外的键名；出现其它取值即判不合格。
    """
    # TODO
'''
    assert Q.grade(PROHIBIT) == "listing_only"
    try:
        Q.assert_product_grade(PROHIBIT)
    except ValueError:
        pass
    else:
        raise AssertionError("禁令形态不该被判为 product-grade")
