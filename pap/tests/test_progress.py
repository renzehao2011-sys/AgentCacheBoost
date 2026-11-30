"""PROGRESS：固定槽、覆盖写、3KB/60 行硬截、禁形容词、3 动作接手。"""
from __future__ import annotations

import progress as P


def _prog(n_done=1, n_cut=1):
    p = P.Progress(pid="checkout-refactor", ts="step-run",
                   goal="把优惠券叠加规则从 UI 层下沉到 domain 层")
    p.now = "c_001 迁移 Coupon [step 3/6] budget 210/400"
    for i in range(n_done):
        p.add_done(f"c_{i + 1:03d}", "domain/Coupon.kt", f"a3f{i % 10}")
    p.add_next("c_002", "CartTest 全绿 + 无 UI 层 import Coupon")
    p.cut = ["动画过渡", "老版本兼容", "i18n"][:n_cut]
    return p


def test_render_slots_in_fixed_order():
    body = P.render(_prog()).decode()
    order = [body.index(f"{k}:") for k in ("G", "DONE", "NOW", "NEXT", "BLOCK", "DEBT", "CUT")]
    assert order == sorted(order)


def test_three_kb_hard_cap():
    p = _prog(n_done=120)
    body = P.render(p)
    assert len(body) <= P.MAX_BYTES
    assert len(body.splitlines()) <= P.MAX_LINES


def test_lint_rejects_adjectives():
    p = _prog()
    p.now = "优雅地迁移 Coupon [step 3/6]"
    try:
        P.render(p)
    except ValueError as exc:
        assert "形容词" in str(exc)
    else:
        raise AssertionError("应拒绝形容词")


def test_done_line_requires_hash():
    p = _prog()
    p.done = ["- 迁移了 Coupon"]
    try:
        P.render(p)
    except ValueError as exc:
        assert "hash" in str(exc)
    else:
        raise AssertionError("DONE 必须带 hash")


def test_next_requires_verify():
    p = _prog()
    p.next = ["- c_003 再看看"]
    try:
        P.render(p)
    except ValueError as exc:
        assert "verify" in str(exc)
    else:
        raise AssertionError("NEXT 必须带 verify:")


def test_revise_records_reason():
    p = _prog()
    p.set_goal("把叠加规则下沉到 domain 层并补 2 条边界单测", "UI 层仍有引用")
    body = P.render(p).decode()
    assert "REVISE:" in body and "UI 层仍有引用" in body


def test_overwrite_not_append(tmp_path):
    f = tmp_path / "PROGRESS.md"
    P.write(f, _prog(n_done=3))
    first = f.read_text(encoding="utf-8")
    P.write(f, _prog(n_done=1))
    second = f.read_text(encoding="utf-8")
    assert second.count("# P:") == 1
    assert len(first) > len(second)


def test_takeover_in_three_actions():
    body = P.render(_prog()).decode()
    assert P.takeover_ok(body)
    broken = body.replace("verify:", "看看:")
    assert not P.takeover_ok(broken)


def test_template_bytes_frozen():
    """有人给 PROGRESS 加段 / 改顺序 → 这里先炸。"""
    import hashlib
    import json
    import pathlib
    from tests.snapshot_tool import canonical_progress
    snap = json.loads((pathlib.Path(__file__).resolve().parent.parent /
                       "snapshots/system_sha256.json").read_text(encoding="utf-8"))
    tpl = canonical_progress()
    assert hashlib.sha256(tpl).hexdigest() == snap["progress_template"]["sha256"]
    assert len(tpl) <= P.MAX_BYTES and len(tpl.splitlines()) <= P.MAX_LINES


def test_session_export_at_70_percent(tmp_path):
    import session
    assert session.must_export(0.71) and not session.must_export(0.70)
    import store
    conn = store.connect(tmp_path / "app.db")
    p = _prog()
    import pipeline
    out = session.export_state(conn, tmp_path, p, 0.82, io=pipeline.session_io())
    assert out["exported"] and out["bytes"] <= P.MAX_BYTES
    assert out["pinned"].startswith("hash:")
    assert out["takeover_ok"] and out["actions_to_takeover"] == 3
