"""Router：L0 快筛零 token、订阅直通、Watchdog 四规则、Mandate TTL。"""
from __future__ import annotations

import router as R
import store


def _conn(tmp_path):
    return store.connect(tmp_path / "app.db")


def test_allowlist_and_denylist(tmp_path):
    r = R.Router(_conn(tmp_path))
    assert r.in_allowlist("src/coupon.py")
    assert r.in_allowlist("tests/test_x.py")
    assert not r.in_allowlist("docs/drafts/a.md")
    assert not r.in_allowlist(".env")
    assert not r.in_allowlist("README.md")


def test_fastpath_spawns_without_l1(tmp_path):
    r = R.Router(_conn(tmp_path), sem=None)
    out = r.dispatch(R.Event(thread_id="t1", path="src/a.py", intent="mutate"))
    assert out.verdict == "fastpath"
    assert out.mandate and out.mandate["ttl_sec"] == 900
    assert r.counters["l1_calls"] == 0


def test_subscription_direct_dispatch_zero_router(tmp_path):
    r = R.Router(_conn(tmp_path))
    ev = R.Event(thread_id="t2", path="src/a.py", intent="mutate")
    r.dispatch(ev)
    l1_before = r.counters["l1_calls"]
    out = r.dispatch(ev)
    assert out.verdict == "direct"
    assert r.counters["direct"] == 1
    assert r.counters["l1_calls"] == l1_before          # 直通命中时 Router 零调用
    assert len(r.mailboxes[out.worker_id].items) == 1


def test_dedup_window_blocks_second_eval(tmp_path):
    conn = _conn(tmp_path)
    r = R.Router(conn)
    ev = R.Event(thread_id="t3", path="src/a.py", intent="mutate", payload={"k": 1})
    r.dispatch(ev)
    conn.execute("DELETE FROM subs")                    # 模拟没有订阅者
    conn.commit()
    out = r.dispatch(ev)
    assert out.verdict == "rejected" and out.reason == "dedup_window"


def test_denylisted_path_never_spawns(tmp_path):
    r = R.Router(_conn(tmp_path))
    out = r.dispatch(R.Event(thread_id="t4", path="docs/drafts/x.md"))
    assert out.verdict != "fastpath"
    assert r.counters["l0_reject"] == 1


def test_sem_only_three_answers(tmp_path):
    seen = {}

    def sem(ev):
        seen["called"] = seen.get("called", 0) + 1
        return (True, "L2", True)
    conn = _conn(tmp_path)
    r = R.Router(conn, sem=sem)
    out = r.dispatch(R.Event(thread_id="t5", path="infra/deploy.py"))
    assert out.verdict == "sem_pass" and out.mandate["risk"] == "L2"
    assert conn.execute("SELECT COUNT(*) c FROM inbox").fetchone()["c"] == 1


def test_watchdog_four_rules():
    mandate = {"intent": "mutate", "risk": "L1"}
    st = R.RunState(meta={"s": "ok", "intent": "mutate", "tokens_used": "100 / 400"},
                    mandate=mandate, empty_streak=3)
    assert "abort:empty_delta" in R.watchdog(st)

    st = R.RunState(meta={"intent": "mutate", "tokens_used": "100 / 400"}, mandate=mandate,
                    verify_fail_code="E2", verify_fail_streak=2)
    assert "degrade_to_readonly+ask_ME" in R.watchdog(st)

    st = R.RunState(meta={"intent": "mutate", "tokens_used": "380 / 400"}, mandate=mandate)
    assert "force_finish:emit_partial" in R.watchdog(st)

    st = R.RunState(meta={"intent": "query", "tokens_used": "10 / 400"}, mandate=mandate)
    assert "revoke:drift" in R.watchdog(st)      # 活儿变了，不是超时


def test_watchdog_clean_state():
    st = R.RunState(meta={"intent": "mutate", "tokens_used": "100 / 400"},
                    mandate={"intent": "mutate"}, accept_passed=True)
    assert R.watchdog(st) == []
