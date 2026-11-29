"""audit：七问、四动作、默认刀是 NARROW、裁判禁读 chat history、C6 熔断。"""
from __future__ import annotations

import audit
import claims as C
import ledger
import progress as P
import store


def _setup(tmp_path, *, stale=False, adjectives=False):
    root = tmp_path
    (root / "src").mkdir(exist_ok=True)
    (root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
    conn = store.connect(tmp_path / "app.db")
    cid = C.append(conn, "x 恒为 1", ev=C.Evidence("test", ["src/a.py"]), root=root)
    if stale:
        (root / "src/a.py").write_text("x = 2\n", encoding="utf-8")
        C.sweep(conn, root)
    p = P.Progress(pid="p", ts="t", goal="把规则下沉到 domain 层")
    p.now = "c_001 迁移 Coupon [step 3/6] budget 210/400"
    row = conn.execute("SELECT * FROM claims WHERE id=?", (cid,)).fetchone()
    p.add_done(cid, "src/a.py", row["hash"])
    p.add_next("c_002", "CartTest 全绿")
    p.cut = ["动画过渡"]
    return conn, P.render(p).decode(), cid


def test_all_seven_checks_pass(tmp_path):
    conn, body, _ = _setup(tmp_path)
    ledger.record_test(conn, "tests/test_x.py", "PASS", informative=True)
    v = audit.self_audit(body, conn, " src/a.py | 4 +-", mandate={"intent": "mutate"})
    assert set(v.checks) == {"C1_goal_live", "C2_evidence", "C3_no_stale", "C4_unbacked_ttl",
                             "C5_single_next", "C6_test_roi", "C7_cut_respected"}
    assert v.action == audit.PROCEED and v.score == 1.0


def test_stale_forces_revert(tmp_path):
    conn, body, _ = _setup(tmp_path, stale=True)
    v = audit.self_audit(body, conn, "", mandate={"intent": "mutate"})
    assert v.checks["C3_no_stale"] == "FAIL"
    assert v.action == audit.REVERT


def test_cut_touched_forces_revert(tmp_path):
    conn, body, _ = _setup(tmp_path)
    v = audit.self_audit(body, conn, " 动画过渡/transition.kt | 10 ++", mandate={})
    assert v.checks["C7_cut_respected"] == "FAIL" and v.action == audit.REVERT


def test_parallel_hallucination_narrows(tmp_path):
    conn, body, _ = _setup(tmp_path)
    body = body.replace("NOW: c_001 迁移 Coupon [step 3/6] budget 210/400",
                        "NOW: c_001 迁移 Coupon 和 c_002 补测试")
    v = audit.self_audit(body, conn, "", mandate={})
    assert v.checks["C5_single_next"] == "FAIL"
    assert v.action == audit.NARROW          # 默认刀


def test_goal_drift_asks_me(tmp_path):
    conn, body, _ = _setup(tmp_path)
    body = body.replace("G: 把规则下沉到 domain 层", "G:")
    v = audit.self_audit(body, conn, "", mandate={"intent": "mutate"})
    assert v.checks["C1_goal_live"] == "DRIFT" and v.action == audit.ASK_ME


def test_c6_anxiety_freezes_tests(tmp_path):
    conn, body, _ = _setup(tmp_path)
    for i in range(4):
        ledger.record_test(conn, f"tests/test_{i}.py", "PASS", informative=False)
    assert ledger.test_roi(conn) == 0.0
    v = audit.self_audit(body, conn, "", mandate={})
    assert v.checks["C6_test_roi"] == "ANXIETY"
    assert ledger.may_run_tests(conn) is False           # 接下来 3 步禁测
    store.bump(conn, 3)
    assert ledger.may_run_tests(conn) is False           # 第 3 步仍在冻结窗内
    store.bump(conn, 1)
    assert ledger.may_run_tests(conn) is True            # 4 步解冻


def test_action_enum_is_four():
    assert audit.PROTO["audit"]["actions"] == ["PROCEED", "NARROW", "REVERT", "ASK_ME"]
    assert audit.A["default_action"] == "NARROW"


def test_judge_cannot_see_chat_history():
    import inspect
    params = list(inspect.signature(audit.self_audit).parameters)
    assert params == ["progress_text", "conn", "diff_stat", "mandate"]
    assert not any("chat" in p or "history" in p for p in params)


def test_c5_counts_claims_even_with_budget_gauge(tmp_path):
    """带 [step n/N] 仪表盘的并行 NOW 也要判 FAIL（曾漏判）。"""
    conn, body, _ = _setup(tmp_path)
    body = body.replace("NOW: c_001 迁移 Coupon [step 3/6] budget 210/400",
                        "NOW: c_001 迁移 Coupon 和 c_002 补测试 [step 3/6] budget 210/400")
    v = audit.self_audit(body, conn, "", mandate={})
    assert v.checks["C5_single_next"] == "FAIL" and v.action == audit.NARROW


def test_empty_done_is_not_fabricated_evidence(tmp_path):
    """DONE 段的 '- (空)' 占位不是证据，不许判 FAIL（曾误判 NARROW）。"""
    conn = store.connect(tmp_path / "app.db")
    p = P.Progress(pid="p", ts="t", goal="把规则下沉到 domain 层")
    p.now = "c_001 迁移 Coupon [step 3/6] budget 210/400"
    p.add_next("c_002", "CartTest 全绿")
    p.cut = ["动画过渡"]
    v = audit.self_audit(P.render(p).decode(), conn, "", mandate={})
    assert v.checks["C2_evidence"] == "EMPTY"
    assert v.action == audit.PROCEED
