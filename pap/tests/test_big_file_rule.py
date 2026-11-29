"""超大文件必须走函数级编辑。

185 行实测：整份重写被输出预算截断，load_protocol 直接丢，两组都 0/5。
约束住 user 段（system 字节不动），所以在这里验证它确实出现在 user 里。
"""
from __future__ import annotations

import build_system as bs
import runner

MANDATE = {"id": "m1", "issuer": "t", "risk": "L1",
           "scope": {"paths": ["src/a.py"], "net": "deny", "fs": "readwrite"},
           "budget": {"tokens_out": 5000, "steps": 2, "wall_sec": 60}, "ttl_sec": 600}
IR = {"intent": "modify", "mandate": MANDATE, "scope": {"paths": ["src/a.py"]}, "accept": ["x"]}


def _ws(tmp_path, n_lines: int):
    (tmp_path / "src").mkdir(); (tmp_path / "tests").mkdir()
    body = "\n".join(f"def f{i}(x):\n    return x + {i}" for i in range(n_lines // 2))
    (tmp_path / "src/a.py").write_text(body + "\n", encoding="utf-8")
    (tmp_path / "tests/test_a.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    return tmp_path


def _capture(tmp_path, n_lines: int) -> str:
    root = _ws(tmp_path, n_lines)
    seen = {}

    def call(s, u, m):
        seen["user"] = u
        return {"text": "=== META ===\ns: ok\nconf: 0.9\nnext: ME\nintent: observe\n"
                        "tokens_used: 1 / 400\nverify: PASS(0.9)\nartifacts: []\n"
                        "=== DELTA ===\n- need: observe src/a.py\n=== NOTE ===\n看。\n"}

    runner.drive(root=root, task="看 src/a.py", ir=IR, mandate=MANDATE, slot="v_lean",
                 call=call, test_path="tests/test_a.py", max_turns=2)
    return seen.get("user", "")


def test_big_file_gets_function_edit_rule(tmp_path):
    user = _capture(tmp_path, 200)
    assert "# 编辑方式（强制）" in user
    assert "禁止整份重写" in user


def test_small_file_has_no_such_rule(tmp_path):
    user = _capture(tmp_path, 20)
    assert "# 编辑方式（强制）" not in user
