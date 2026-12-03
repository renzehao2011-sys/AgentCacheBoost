"""按函数局部替换：大文件不必整份重写。

L4 实测：185 行文件让模型整份重写，输出被预算截断，load_protocol 直接丢，两组都 0/5。
这条路径把「写多少」从文件大小解耦成函数大小。
"""
from __future__ import annotations

import json

import runner

MANDATE = {"id": "m1", "issuer": "t", "risk": "L1",
           "scope": {"paths": ["src/a.py"], "net": "deny", "fs": "readwrite"},
           "budget": {"tokens_out": 5000, "steps": 3, "wall_sec": 60}, "ttl_sec": 600}
IR = {"intent": "modify", "mandate": MANDATE, "scope": {"paths": ["src/a.py"]}, "accept": ["x"]}


def _ws(tmp_path):
    (tmp_path / "src").mkdir(); (tmp_path / "tests").mkdir()
    (tmp_path / "src/a.py").write_text(
        "def keep():\n    return 1\n\n\ndef target(n):\n    return n\n", encoding="utf-8")
    (tmp_path / "tests/test_a.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent.parent / 'src'))\n"
        "from a import target\n\ndef test_t():\n    assert target(1) == 2\n", encoding="utf-8")
    return tmp_path


def _env(mut: str, code: str) -> str:
    return ("=== META ===\ns: ok\nconf: 0.9\nnext: ME\nintent: mutate\n"
            "tokens_used: 10 / 400\nverify: PASS(0.9)\nartifacts: []\n"
            f"=== DELTA ===\n{mut}\n=== NOTE ===\n改 target。\n```python\n{code}\n```\n")


def test_py_mut_replaces_only_that_function(tmp_path):
    root = _ws(tmp_path)
    text = _env("- mut: src/a.py#/target", "def target(n):\n    return n + 1\n")
    res = runner.drive(root=root, task="改 src/a.py 的 target", ir=IR, mandate=MANDATE,
                       slot="v_lean", call=lambda s, u, m: {"text": text},
                       test_path="tests/test_a.py", max_turns=2)
    assert res.verify.startswith("PASS"), res.line()
    body = (root / "src/a.py").read_text()
    assert "def keep():\n    return 1" in body, "别的函数不许被重写"
    assert "return n + 1" in body


def test_py_mut_unknown_function_adds_it(tmp_path):
    """函数不存在时是「新增」，不是错误。

    原实现直接 KeyError，把「任务要求增加函数」误判成模型不会写 —— 实测 g06 撞了 6 次。
    """
    root = _ws(tmp_path)
    text = _env("- mut: src/a.py#/nope", "def nope():\n    return 0\n")
    res = runner.drive(root=root, task="改", ir=IR, mandate=MANDATE, slot="v_lean",
                       call=lambda s, u, m: {"text": text}, test_path="tests/test_a.py", max_turns=2)
    # 函数不存在是「新增」不是错误：不许出现三种失败 kind 中的任何一种
    bad = {"bad_mut_form", "no_code", "no_such_func", "unsupported"}
    assert not any(t.kind in bad for t in res.turns), [t.kind for t in res.turns]
    assert "def nope" in (root / "src/a.py").read_text()


def test_py_mut_new_function_bad_syntax_is_rejected(tmp_path):
    """新增函数的语法错误仍然要拦住，不能写坏文件。"""
    root = _ws(tmp_path)
    text = _env("- mut: src/a.py#/bad", "def bad(:\n    return\n")
    res = runner.drive(root=root, task="改", ir=IR, mandate=MANDATE, slot="v_lean",
                       call=lambda s, u, m: {"text": text}, test_path="tests/test_a.py", max_turns=2)
    assert "def bad(:" not in (root / "src/a.py").read_text()
