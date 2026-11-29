"""编译器 + reject 回流：一次 reject 必须能编译出新的 on_fail 约束。"""
from __future__ import annotations

import json

import compiler
import handoff
import store


def test_compile_extracts_paths_and_accept(tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "REJECT_LOG", tmp_path / "reject_log.jsonl")
    ir = compiler.compile_intent("修 src/coupon.py，验收 pytest tests/test_coupon.py 全绿")
    assert "src/coupon.py" in ir["scope"]["paths"]
    assert "test:tests/test_coupon.py PASS" in ir["accept"]
    assert ir["mandate"]["risk"] == "L1" and ir["mandate"]["ttl_sec"] == 900
    assert ir["on_fail"] in ("retry_once_then_ask", "abort", "degrade_to_readonly")


def test_risk_l2_keywords():
    for task in ("发送邮件通知用户", "删除 src/legacy.py", "把 .env 的密钥换掉", "给同事转账"):
        assert compiler.compile_intent(task)["mandate"]["risk"] == "L2", task


def test_readonly_query_is_l0():
    ir = compiler.compile_intent("查 src/auth.py 的登录态判定", readonly=True)
    assert ir["intent"] == "query" and ir["mandate"]["risk"] == "L0"
    assert ir["mandate"]["scope"]["fs"] == "readonly"


def test_signature_stable_across_paths():
    a = compiler.signature("修 src/coupon.py 的叠加规则")
    b = compiler.signature("修 src/other.py 的叠加规则")
    assert a == b


def test_reject_reflows_into_on_fail(tmp_path, monkeypatch):
    log = tmp_path / "reject_log.jsonl"
    monkeypatch.setattr(compiler, "REJECT_LOG", log)
    task = "修 src/coupon.py 的叠加规则"
    entry = compiler.reflow_reject(task, "一次改太多文件了，先只改一个")
    assert entry["constraint"] == "narrow_to_one_file"
    ir = compiler.compile_intent(task)
    assert ir["on_fail"] == "narrow_to_one_file"      # 人的口味沉淀进下次编译
    assert json.loads(log.read_text(encoding="utf-8").splitlines()[0])["signature"] == entry["signature"]


def test_handoff_reject_and_apply(tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "REJECT_LOG", tmp_path / "reject_log.jsonl")
    conn = store.connect(tmp_path / "app.db")
    import envelope as E
    env = E.Envelope(s="need", note="缺真实订单样本 3 条", next="ME",
                     intent="mutate", verify="FAIL(E2)")
    item = handoff.to_inbox(conn, {"id": "mnt_1", "risk": "L2"}, env)
    assert len(handoff.pending(conn)) == 1
    out = handoff.reject(conn, item, "没跑测试就交上来了", "修 src/coupon.py")
    assert out["decision"] == "reject" and out["constraint"] == "verify_first"
    assert handoff.pending(conn) == []


def test_should_ring_me_only_four_cases():
    import notify
    assert notify.should_ring_me({"s": "need"})
    assert notify.should_ring_me({"s": "ok", "risk": "L2"})
    assert notify.should_ring_me({"s": "ok", "verify": "FAIL(E2)"})
    assert notify.should_ring_me({"s": "ok", "tokens_used": "390 / 400", "accept_passed": False})
    assert not notify.should_ring_me({"s": "ok", "risk": "L1", "verify": "PASS(1.0)",
                                      "tokens_used": "100 / 400", "accept_passed": True})
