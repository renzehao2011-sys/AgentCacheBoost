"""E2 验收：三种「说不清」的失败必须能区分。

原来它们共用 `unsupported` 一句话，日志看不出是模型没写代码、还是格式写错、
还是函数根本不存在——三种的处置方式完全不同。
"""
import pathlib

import runner

IR = {"intent": "mutate", "scope": {"paths": ["src/a.py"]},
      "mandate": {"id": "mnt_test", "intent": "mutate", "risk": "L1",
                  "ttl": 900, "scope": {"paths": ["src/a.py"]}}}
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


def _env(delta: str, code: str = "") -> str:
    body = ("=== META ===\ns: partial\nconf: 0.7\nnext: ME\nintent: mutate\n"
            "tokens_used: 10 / 400\nverify: NOT_RUN(0)\nartifacts: []\n"
            f"=== DELTA ===\n{delta}\n=== NOTE ===\n做\n")
    if code:
        body += f"```python\n{code}\n```\n"
    return body


def _run(tmp_path, text):
    root = _ws(tmp_path)
    return runner.drive(root=root, task="改 src/a.py 的 target", ir=IR, mandate=MANDATE,
                        slot="v_lean", call=lambda s, u, m: {"text": text},
                        test_path="tests/test_a.py", max_turns=1)


def test_no_code_when_mut_but_no_block(tmp_path):
    """写了 mut 但没代码块 → no_code（不是 bad_mut_form）。"""
    res = _run(tmp_path, _env("- mut: src/a.py#/target"))
    kinds = [t.kind for t in res.turns]
    assert "no_code" in kinds, kinds
    assert "bad_mut_form" not in kinds


def test_bad_mut_form_when_unrecognized(tmp_path):
    """mut 形式不认识 → bad_mut_form（不是 no_code）。"""
    res = _run(tmp_path, _env("- mut: src/a.py 随便改"))
    kinds = [t.kind for t in res.turns]
    assert "bad_mut_form" in kinds, kinds
    assert "no_code" not in kinds


def test_kinds_are_mutually_exclusive(tmp_path):
    """两种失败不能同时标 —— 否则又回到一锅粥。"""
    res = _run(tmp_path, _env("- mut: src/a.py#/target"))
    kinds = [t.kind for t in res.turns if t.kind in {"no_code", "bad_mut_form", "no_such_func"}]
    assert len(set(kinds)) <= 1, kinds


def test_no_bare_unsupported_left():
    """runner.py 里不该再有裸的 "unsupported" —— 全部换成具体 kind。"""
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath("runner.py").read_text()
    assert '"unsupported"' not in src
