"""T4 验收：四条报告进协议，但绝不进 system 段。

三条硬判据：
  1. yaml 里声明了四键，且能解析
  2. 四键不出现在 build_system() 的任何产物里（红线 1）
  3. 不写报告的信封与旧版字节完全一致（不写就不付费）
"""
import pathlib

import envelope as E

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_four_report_fields_declared():
    keys = [k for k, _ in E.META_FIELDS]
    assert set(E.REPORT_KEYS) <= set(keys)
    assert len(keys) == 11                     # 7 路由前置 + 4 报告
    assert E.MIN_META_LINES == 7


def test_report_keys_parseable():
    """正则必须认得四键，否则 META_FIELDS 加了也解析不到。"""
    for k in E.REPORT_KEYS:
        m = E._META_LINE.match(f"{k}:   值")
        assert m and m.group(1) == k


def test_report_not_in_system():
    """四键不得出现在 build_system() 任何产物 —— 协议红线 1。"""
    import build_system as bs
    for slot in ("v_lean", "v_simple", "v_project", "v_rich", "v_agent", "v_rescue"):
        txt = bs.build_system(slot=slot).decode("utf-8")
        for k in E.REPORT_KEYS:
            assert k not in txt, f"{slot}: system 里出现了 {k}"


def test_absent_report_keeps_envelope_bytes():
    """不写报告时 META 仍是 7 行 —— 旧信封字节不变是这次改造的底线。"""
    env = E.Envelope(s="ok", conf=0.98, next="ME", intent="mutate",
                     tokens_used="312 / 400", verify="PASS(0.981)",
                     artifacts=["hash:3a1f"], delta=["- ok"], note="")
    text = E.emit(env)
    meta_lines = [ln for ln in E.split_zones(text)["META"].strip().splitlines() if ln.strip()]
    assert len(meta_lines) == 7, f"应当 7 行，实为 {len(meta_lines)}"
    for k in E.REPORT_KEYS:
        assert f"{k}:" not in text


def test_present_report_renders_four_lines():
    """写了报告则多出四行，且宽高按 yaml 定义。"""
    env = E.Envelope(s="ok", conf=0.98, next="ME", intent="mutate",
                     tokens_used="1 / 2", verify="PASS(1.0)",
                     artifacts=[], delta=["- ok"], note="",
                     scope="判 g16 归因", function="机制", boundary="没判：推广性",
                     cost="6 次调用")
    text = E.emit(env)
    meta_lines = [ln for ln in E.split_zones(text)["META"].strip().splitlines() if ln.strip()]
    assert len(meta_lines) == 11
    for k in E.REPORT_KEYS:
        assert f"{k}:" in text


def test_check_report_rules():
    ok, fails = E.check_report({})
    assert ok and not fails                        # 全不写 = 合法
    ok, fails = E.check_report({"scope": "x", "function": "y"})
    assert not ok and "只写了" in fails[0]          # 部分写 = 违规
    ok, fails = E.check_report({"scope": "x", "function": "y",
                                "boundary": "都能判", "cost": "z"})
    assert not ok                                   # boundary 缺「没判」= 违规
    ok, fails = E.check_report({"scope": "x", "function": "y",
                                "boundary": "没判：推广性", "cost": "z"})
    assert ok
