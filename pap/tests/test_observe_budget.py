"""E1 验收：同一目标最多观察 2 次，第 3 次起拒绝执行。

原实现"观察循环"只是换名字——拦完还是执行了 observe，实测 g16 连观察 5 轮。
"""
import runner

IR = {"intent": "mutate", "scope": {"paths": ["src/a.py"]},
      "mandate": {"id": "mnt_t", "intent": "mutate", "risk": "L1", "ttl": 900,
                  "scope": {"paths": ["src/a.py"]}}}
MANDATE = IR["mandate"]


def _ws(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_text("def target(n):\n    return n\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text(
        "import sys, pathlib\n"
        "sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / 'src'))\n"
        "from a import target\n\ndef test_t():\n    assert target(1) == 1\n",
        encoding="utf-8")
    return tmp_path


def _obs_env():
    return ("=== META ===\ns: need\nconf: 0.6\nnext: ME\nintent: mutate\n"
            "tokens_used: 10 / 400\nverify: NOT_RUN(0)\nartifacts: []\n"
            "=== DELTA ===\n- need: observe src/a.py\n=== NOTE ===\n先看\n")


def test_observe_capped_at_two(tmp_path):
    """连发 need: observe，最多执行 2 次。"""
    root = _ws(tmp_path)
    res = runner.drive(root=root, task="改 src/a.py 的 target", ir=IR, mandate=MANDATE,
                       slot="v_lean", call=lambda s, u, m: {"text": _obs_env()},
                       test_path="tests/test_a.py", max_turns=8)
    executed = sum(1 for t in res.turns if t.kind == "observe")
    assert executed <= 2, f"实际观察了 {executed} 次"
    assert any(t.kind == "observe_refused" for t in res.turns)


def test_refusal_appears_in_user_prompt(tmp_path):
    """拒绝之后必须在 user 段明说「禁止再观察」，不能只记在被拒的 turn 里。"""
    seen = []

    def call(_s, u, _m):
        seen.append(u)
        return {"text": _obs_env()}

    root = _ws(tmp_path)
    runner.drive(root=root, task="改 src/a.py 的 target", ir=IR, mandate=MANDATE,
                 slot="v_lean", call=call, test_path="tests/test_a.py", max_turns=6)
    assert any("禁止再写 need: observe" in u for u in seen), \
        "refuse 没有回填到 user 段，模型不会知道被拒"
