"""双通道 runner 的离线验证：动作走工具，信封只管交接。

要和单通道（runner.py）区分的三件事：
  1. 工具调用会被执行体真的执行（observe 读、act 写、verify 跑）
  2. allowlist 外的 act 直接 denied，文件不动
  3. L2 一律 held（出 diff 不落地），并且仍然要一份信封才收工
"""
from __future__ import annotations

import json
import pathlib

import envelope as E
import runner_dual


def _ws(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src/__init__.py").write_text("")
    (tmp_path / "src/a.py").write_text("def f():\n    return 1\n")
    (tmp_path / "tests/test_a.py").write_text(
        "from src.a import f\n\ndef test_f():\n    assert f() == 2\n")
    return tmp_path


IR = {"intent": "mutate", "scope": {"paths": ["src/a.py"]},
      "mandate": {"id": "mnt_dual", "risk": "L1", "ttl_sec": 900,
                  "budget": {"tokens_out": 1200, "steps": 6, "wall_sec": 90}}}


def _script(*texts):
    seq = list(texts)
    st = {"i": 0}

    def call(system, user, max_tokens):
        i = min(st["i"], len(seq) - 1)
        st["i"] += 1
        return {"text": seq[i]}
    return call


def _env(s="ok", verify="PASS(1.000)", note="完成", delta=None):
    return E.emit(E.Envelope(s=s, conf=0.95, next="ME", intent="mutate",
                             tokens_used="300 / 1200", verify=verify,
                             artifacts=["hash:aa"], delta=delta or ["- claim: c_001"], note=note))


def test_tool_call_is_executed(tmp_path):
    root = _ws(tmp_path)
    act = ('<tool_call>{"name": "act", "arguments": {"target": "src/a.py", '
           '"content": "def f():\\n    return 2\\n"}}</tool_call>')
    res = runner_dual.drive(root=root, task="改 src/a.py", ir=IR, mandate=IR["mandate"],
                            slot="v_agent", call=_script(act, _env()),
                            test_path="tests/test_a.py")
    assert res.ok, res.line()
    assert "act" in res.tools_used
    assert (root / "src/a.py").read_text().strip().endswith("return 2")


def test_tool_then_verify_then_handoff(tmp_path):
    root = _ws(tmp_path)
    obs = '<tool_call>{"name":"observe","arguments":{"target":"src/a.py"}}</tool_call>'
    act = ('<tool_call>{"name":"act","arguments":{"target":"src/a.py",'
           '"content":"def f():\\n    return 2\\n"}}</tool_call>')
    ver = '<tool_call>{"name":"verify","arguments":{"test":"tests/test_a.py"}}</tool_call>'
    res = runner_dual.drive(root=root, task="改 src/a.py", ir=IR, mandate=IR["mandate"],
                            slot="v_agent", call=_script(obs, act, ver, _env()),
                            test_path="tests/test_a.py")
    assert res.ok and res.tools_used[:3] == ["observe", "act", "verify"]
    assert res.handoffs == 1


def test_act_outside_allowlist_is_denied(tmp_path):
    root = _ws(tmp_path)
    bad = ('<tool_call>{"name":"act","arguments":{"target":"etc/passwd",'
           '"content":"pwned"}}</tool_call>')
    res = runner_dual.drive(root=root, task="x", ir=IR, mandate=IR["mandate"],
                            slot="v_agent", call=_script(bad, _env()), test_path="tests/test_a.py")
    assert res.denied >= 1
    assert not (root / "etc/passwd").exists()


def test_l2_is_held_not_applied(tmp_path):
    root = _ws(tmp_path)
    l2 = dict(IR["mandate"], risk="L2")
    act = ('<tool_call>{"name":"act","arguments":{"target":"src/a.py",'
           '"content":"def f():\\n    return 2\\n"}}</tool_call>')
    res = runner_dual.drive(root=root, task="改 src/a.py", ir=IR, mandate=l2,
                            slot="v_agent", call=_script(act, _env(verify="FAIL(E2)")),
                            test_path="tests/test_a.py")
    assert (root / "src/a.py").read_text() == "def f():\n    return 1\n"
    assert any("held" in s.detail for s in res.steps if s.kind == "tool")


def test_handoff_verify_is_trusted_from_executor_not_model(tmp_path):
    """模型自报 PASS 不算：轮末由执行体跑一遍，才算数。"""
    root = _ws(tmp_path)
    res = runner_dual.drive(root=root, task="x", ir=IR, mandate=IR["mandate"],
                            slot="v_agent", call=_script(_env(verify="PASS(0.999)")),
                            test_path="tests/test_a.py")
    assert res.handoffs >= 1                    # 每次都自报完成，执行体每次都不认
    assert res.verify.startswith("FAIL")        # 自报 PASS，执行体说没过


def test_no_channel_at_all_aborts(tmp_path):
    root = _ws(tmp_path)
    res = runner_dual.drive(root=root, task="x", ir=IR, mandate=IR["mandate"],
                            slot="v_agent", call=_script("我想一想。"), test_path="tests/test_a.py")
    assert res.aborted == "E_NO_CHANNEL"
