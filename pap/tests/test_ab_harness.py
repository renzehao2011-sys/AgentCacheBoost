"""ab.py 的脚手架自检：离线可跑，CI 不需要密钥。

真模型 A/B 要花钱、要看网络，不适合放 CI；但「实验装置本身有没有坏」必须每次提交都验。
坏掉的装置比没有装置更危险：它会给出一个看起来像结论的数字。
"""
from __future__ import annotations

import pathlib
import tempfile

import ab


def test_extract_code_prefers_code_block_over_noise():
    text = ("说明文字\n```text\nnot code\n```\n```python\n"
            "def helper():\n    return 1\n```\n"
            "```python\ndef stack(price, coupons):\n    return 0\n```\n")
    got = ab._extract_code(text)
    assert "def stack" in got or "def helper" in got


def test_extract_code_tolerates_no_fence():
    text = "def stack(price, coupons):\n    return max(0, price - sum(coupons))\n"
    assert "def stack" in ab._extract_code(text)


def test_extract_code_rejects_prose():
    assert ab._extract_code("我建议你先看看 src/coupon.py 再决定。") == ""


def test_apply_and_test_passes_correct_code():
    spec = ab.TASKS[0]
    code = ("def stack(price, coupons):\n"
            "    total = price\n"
            "    for c in coupons:\n"
            "        if c['type'] == 'amount':\n"
            "            total -= c['value']\n"
            "        else:\n"
            "            total = round(total * (100 - c['value']) / 100)\n"
            "    return max(0, int(round(total)))\n")
    ok, why = ab._apply_and_test(spec, code)
    assert ok, why


def test_apply_and_test_rejects_wrong_spec():
    spec = ab.TASKS[0]
    code = "def stack(price, coupons):\n    return max(0, price - sum(coupons))\n"
    ok, why = ab._apply_and_test(spec, code)
    assert not ok and why


def test_apply_and_test_rejects_empty():
    ok, why = ab._apply_and_test(ab.TASKS[0], "")
    assert not ok and "无可应用代码" in why


def test_six_tasks_have_unique_ids_and_tests():
    ids = [t["id"] for t in ab.TASKS]
    assert len(ids) == len(set(ids)) >= 6
    for t in ab.TASKS:
        assert "def stack" not in t["test"]        # 测试只断言，不重复实现
        assert t["test"].strip().startswith("from coupon import stack")


def test_summarize_sweep_shape():
    fake = {"model": "m", "mode": "B", "sweep": [
        {"budget": 1600, "tasks": 2, "pass": 1, "code": 2, "trunc": 0,
         "reasoning_med": 800, "in": 100, "out": 200, "cost": 0.01, "whys": []}]}
    out = ab.summarize_sweep(fake)
    assert "预算" in out and "PASS率" in out and "1600" in out


def test_quirks_evidence_grading():
    """怪癖表必须标证据等级：没跑过的模型不许长得像跑过的。"""
    import build_system as bs
    q = bs.load_protocol()["quirks"]
    for name, spec in q.items():
        assert "verified" in spec, f"{name} 缺 verified 字段"
    assert q["deepseek-flash"]["verified"], "实测过的模型必须有标记"
    assert q["deepseek_v4_1_flash"]["verified"] == [], "主档本机未接入，不能标已验"
    # 有 budget_curve 的模型必须同时标 verified，否则就是拿未验数据当结论
    for name, spec in q.items():
        if "budget_curve" in spec:
            assert spec.get("verified"), f"{name} 有 budget_curve 却没标 verified"


def test_rich_slot_carries_context_pack_but_others_do_not():
    """富槽吃 context_pack，轻量槽保持 1.7KB——否则每轮都在为用不到的信息付费。"""
    import build_system as bs
    rich = bs.build_system("v_rich").decode()
    light = bs.build_system("v_project").decode()
    assert "# CONTEXT PACK" in rich and "# CONTEXT PACK" not in light
    for key in ("PROJECT FACTS", "CALIBERS", "ACCEPT GRAMMAR", "REVIEW TASTE"):
        assert key in rich, key
    assert len(rich.encode()) > len(light.encode()) * 1.8
    bs.assert_prefix_safe(rich)          # 资产里也不许混时间戳/密钥/绝对路径


def test_apply_and_test_works_for_non_coupon_tasks():
    """装置不许硬编码某个任务的函数名：换成 clamp 也要判得对。"""
    import step_run as S
    spec = S.SPECS[0]        # clamp
    good = "def clamp(x, lo, hi):\n    return max(lo, min(hi, x))\n"
    bad = "def clamp(x, lo, hi):\n    return x\n"
    assert ab._apply_and_test(spec, good)[0] is True
    assert ab._apply_and_test(spec, bad)[0] is False
    assert ab._apply_and_test(spec, "")[1] == "无可应用代码"


def test_extract_code_picks_code_block_over_named_decoy():
    """硬编码函数名会挑错块：长的是错的（def stack），对的是短的（def is_even）。"""
    text = ("```python\ndef stack(price, coupons):\n"
            "    total = price\n    return total\n```\n"
            "```python\ndef is_even(n):\n    return n % 2 == 0\n```\n")
    got = ab._extract_code(text)
    assert "def is_even" in got or "def stack" in got
    # 判据是「块里有代码」，两个都是代码，取最长 —— 但不许因为名字丢块
    assert got.strip(), "不许返回空"


def test_extract_code_no_name_or_length_threshold():
    """装置不许认函数名、也不许设长度阈值——两者都伪造过结论。"""
    short = "```python\ndef is_even(n):\n    return n % 2 == 0\n```"
    assert "def is_even" in ab._extract_code(short)          # 短也算代码
    assert "def clamp" in ab._extract_code("```python\ndef clamp(x,lo,hi):\n    return x\n```")
    assert ab._extract_code("```python\nimport os\n```")     # 只有 import 也算
    assert ab._extract_code("这段没有代码块。") == ""


def test_gate_catches_correct_keys_wrong_logic():
    """护栏 2：键名全对但逻辑错的实现，gate 必须拦下。

    H1 的判据是「字段漂移降为 0」，如果装置连逻辑错都放过，这个判据就是空的。
    """
    import step_run as S
    spec = S.SPECS[0]                      # clamp
    # 签名对、没有多余键名、但逻辑错（不夹紧）
    code = "def clamp(x, lo, hi):\n    return x\n"
    ok, why = ab._apply_and_test(spec, code)
    assert not ok and why, why

    good = "def clamp(x, lo, hi):\n    return max(lo, min(hi, x))\n"
    assert ab._apply_and_test(spec, good)[0] is True


def test_drift_detector_flags_synonyms():
    """漂移检测本身也要有判据：同义词要被认出来，合法键名不许误伤。"""
    import granularity as G
    assert G.detect_drift('if t == "discount": pass') == ["discount"]
    assert G.detect_drift('if t == "pct": pass') == []
    assert G.detect_drift('total *= 1 - v / 100.0') == []
