"""信封：定长、只读前缀、封顶、adapter、预算硬卡。"""
from __future__ import annotations

import envelope as E


def _env(**kw):
    base = dict(s="ok", conf=0.981, next="w:a@stage1", intent="mutate",
                tokens_used="312 / 400", verify="PASS(0.981)",
                artifacts=["hash:3a1f", "hash:7c2e"],
                delta=["- mut: ui.json#/a/b set {x:1}"], note="改了登录态判定，2 个边界用例未过，已挂起。")
    base.update(kw)
    return E.Envelope(**base)


def test_meta_field_order_and_width_fixed():
    a = E.emit(_env())
    b = E.emit(_env(s="fail", conf=0.2, next="END", intent="query", tokens_used="9 / 400",
                    verify="FAIL(E2)", artifacts=[]))
    lines_a = [l for l in a.split("=== DELTA ===")[0].splitlines() if l.strip() and not l.startswith("===")]
    lines_b = [l for l in b.split("=== DELTA ===")[0].splitlines() if l.strip() and not l.startswith("===")]
    assert len(lines_a) == len(lines_b) == 7
    # 键列宽度恒定（E.KEYW）→ 值列起点固定，路由层可直接切片
    assert E.KEYW == 13
    assert all(l[E.KEYW:].strip() for l in lines_a)
    assert [l[:E.KEYW] for l in lines_a] == [l[:E.KEYW] for l in lines_b]
    meta_bytes_a = sum(len(l) for l in lines_a)
    meta_bytes_b = sum(len(l) for l in lines_b)
    # 报告四键可选（不写就不渲染），所以字节基数只算路由前置那 7 行
    assert meta_bytes_a == meta_bytes_b == sum(
        E.KEYW + w for k, w in E.META_FIELDS if k not in E.REPORT_KEYS)
    # 每行长度上界 = 键列 + 该字段宽度，与内容无关
    widths = dict(E.META_FIELDS)
    for l in lines_a:
        key = l.split(":", 1)[0]
        assert len(l) == E.KEYW + widths[key]      # 真·定长


def test_note_hard_clip():
    env = _env(note="废话" * 200)
    out = E.emit(env)
    note = out.split("=== NOTE ===")[1].strip()
    assert len(note) <= E.NOTE_LIMIT


def test_parse_roundtrip():
    env = _env()
    back = E.parse(E.emit(env))
    assert back.s == "ok" and back.intent == "mutate"
    assert back.verify_pass and back.tokens == (312, 400)
    assert abs(back.budget_left - 0.22) < 0.01
    assert back.artifacts == ["hash:3a1f", "hash:7c2e"]
    assert back.delta and back.delta[0].startswith("- mut:")


def test_meta_prefix_reads_six_without_body():
    text = E.emit(_env())
    prefix = E.meta_prefix(text)
    assert list(prefix) == ["s", "conf", "next", "intent", "tokens_used", "verify"]
    assert "DELTA" not in prefix


def test_three_adapters_parse_same():
    text = E.emit(_env())
    for kind in ("strict_json", "xml_wrapped", "responses_api_parse"):
        assert E.parse(E.wrap_for_model(text, kind), kind).intent == "mutate"


def test_banned_prose_rejected():
    bad = E.emit(_env(note="正在分析当前进度"), strict_meta=False)
    try:
        E.check(bad)
    except ValueError as exc:
        assert "废话文案" in str(exc)
    else:
        raise AssertionError("应拒绝「正在分析」类文案")


def test_zone_order_enforced():
    text = E.emit(_env()).replace("=== DELTA ===", "=== NOTE ===", 1)
    try:
        E.check(text)
    except ValueError:
        pass
    else:
        raise AssertionError("缺 DELTA 区应报错")


def test_hard_clip_respects_model_budget():
    env = E.hard_clip(_env(tokens_used="900 / 400"), "deepseek_v4_1_flash")
    assert env.tokens == (400, 400)
    assert env.s == "partial"


def test_drift_detection():
    env = _env(intent="query")
    assert E.drift(env, {"intent": "mutate"}) is True
    assert E.drift(_env(intent="mutate"), {"intent": "mutate"}) is False


def test_reasoning_budget_floor():
    """预算栏是防呆：reasoning 模型给小预算 = 买回一个空信封。"""
    import llm
    assert llm.effective_budget("deepseek-flash", 400) == 5000     # 抬到实测饱和点
    assert llm.effective_budget("deepseek-flash", 8000) == 8000    # 不砍用户的上限
    assert llm.effective_budget("deepseek_v4_1_flash", 400) == 400  # 非 reasoning 不动
    assert llm.quirk("deepseek-flash")["reasoning_model"] is True


def test_empty_ok_is_invalid():
    """s=ok + 无 DELTA + 无 artifacts = 合规的空转，必须当成格式违规。"""
    import pytest as _pytest
    with _pytest.raises(ValueError, match="E_EMPTY_OK"):
        E.emit(E.Envelope(s="ok", intent="mutate", delta=[], artifacts=[], note="干完了"))
    E.emit(E.Envelope(s="ok", intent="mutate", delta=["- mut: a b set c"], note="x"))
    E.emit(E.Envelope(s="ok", intent="mutate", delta=[], artifacts=["hash:1"], note="x"))
    E.emit(E.Envelope(s="partial", intent="mutate", delta=[], note="差一步"))
