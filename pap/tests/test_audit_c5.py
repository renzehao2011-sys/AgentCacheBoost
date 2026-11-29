"""C5 不许把「一个 claim 多个文件」当并行幻觉。

中文里「和 / 、 / +」密度太高，曾按连词计数：
「c_001 改 coupon.py 和 test_coupon.py」被判 NOW×2 → NARROW，
而这是一个 claim 的正常写法。experiments/audit_fp.py 里 14 组正常形态误报 4 组，全在 C5。
"""
from __future__ import annotations

import audit
import claims as C
import progress as P
import store

H = "abcd1234"


def _conn(n_claims: int) -> object:
    conn = store.connect(":memory:")
    for i in range(1, n_claims + 1):
        conn.execute(
            "INSERT INTO claims(id,ts,step,claim,kind,status,hash,ttl_steps) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (f"c_{i:03d}", 1, 1, f"claim {i}", "behavior", C.BACKED, H, 10))
    conn.commit()
    return conn


def _prog(now: str, done: str = f"- c_001 ✓ 门槛券 hash:{H[:6]}") -> str:
    return (f"# P: p\nG: 改 coupon.stack 门槛判定\nDONE:\n{done}\n"
            f"NOW: {now}\nNEXT:\n- (空)\nBLOCK:\n无\nDEBT:\n无\nCUT:\n- (空)\n")


def _verdict(now: str, n_claims: int = 1):
    return audit.self_audit(_prog(now), _conn(n_claims), " src/coupon.py | 12 +++---")


def test_one_claim_two_files_is_not_parallel():
    """一个 claim 改两个文件，是正常 NOW，不许判并行。"""
    v = _verdict("c_001 改 coupon.py 和 test_coupon.py")
    assert v.checks["C5_single_next"] == "PASS", v.reasons
    assert v.action == "PROCEED", v.reasons


def test_connectors_do_not_count_as_parallel():
    """顿号、加号、顺便都不该凑成并行证据。"""
    for now in ("c_001 修 pct 分支、顺带补边界测试",
                "c_001 实现 threshold + 补边界测试",
                "c_001 实现 threshold，顺便补个测试"):
        v = _verdict(now)
        assert v.checks["C5_single_next"] == "PASS", (now, v.reasons)


def test_two_claims_still_narrows():
    """真并行仍然要拦：两个 claim 号就是两个 claim。"""
    v = _verdict("c_001 和 c_002 同时推进", n_claims=2)
    assert v.checks["C5_single_next"] == "FAIL", v.checks
    assert v.action == "NARROW", v.action
