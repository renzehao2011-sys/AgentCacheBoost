"""E3 验收：docstring 可以单独替换，函数体零改动。

为什么需要独立路径：任务说「补 docstring」时，模型会给一段字符串而不是整个 def。
用 replace_function 会判「没有 def」→ 正确意图被当成格式错误（g16 实测两次）。
"""
import pathlib

import executor
import runner

IR = {"intent": "mutate", "scope": {"paths": ["src/a.py"]},
      "mandate": {"id": "mnt_t", "intent": "mutate", "risk": "L1", "ttl": 900,
                  "scope": {"paths": ["src/a.py"]}}}
MANDATE = IR["mandate"]

BASE = '''def stack(price, coupons):
    """旧说明。"""
    total = price
    for c in coupons:
        total -= c["amount"]
    return max(total, 0)


def keep():
    return 1
'''


def _ws(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_text(BASE, encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text(
        "import sys, pathlib\n"
        "sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / 'src'))\n"
        "from a import stack\n\n"
        "def test_doc():\n    assert '参数' in (stack.__doc__ or '')\n",
        encoding="utf-8")
    return tmp_path


def test_set_docstring_replaces_only_doc(tmp_path):
    """只换 docstring，函数体与其它函数一字不动。"""
    root = _ws(tmp_path)
    w = executor.Worker(root, MANDATE)
    act = w.set_docstring("src/a.py", "stack",
                          '"""叠加优惠。\n\n参数:\n    coupons: 券列表\n"""', dry_run=False)
    assert act["applied"] and act["docstring_only"]
    body = (root / "src/a.py").read_text()
    assert "参数:" in body
    assert "旧说明" not in body
    assert 'total -= c["amount"]' in body, "函数体不许动"
    assert "def keep():" in body, "别的函数不许动"


def test_end_to_end_docstring_mut(tmp_path):
    """`- mut: src/a.py#/stack.__doc__` + 纯 docstring 代码块 → 通过测试。"""
    root = _ws(tmp_path)
    text = (
        "=== META ===\ns: ok\nconf: 0.9\nnext: ME\nintent: mutate\n"
        "tokens_used: 10 / 400\nverify: NOT_RUN(0)\nartifacts: []\n"
        "=== DELTA ===\n- mut: src/a.py#/stack.__doc__\n=== NOTE ===\n补 docstring\n"
        '```python\n"""叠加优惠。\n\n参数:\n    price: 原价\n    coupons: 券列表\n"""\n```\n')
    res = runner.drive(root=root, task="给 src/a.py 的 stack 补 docstring",
                       ir=IR, mandate=MANDATE, slot="v_lean",
                       call=lambda s, u, m: {"text": text},
                       test_path="tests/test_a.py", max_turns=3)
    assert res.verify.startswith("PASS"), res.line()


def test_docstring_without_content_is_no_code(tmp_path):
    """写了 mut 但既没代码块也没内容 → no_code，不能静默成功。"""
    root = _ws(tmp_path)
    text = ("=== META ===\ns: partial\nconf: 0.5\nnext: ME\nintent: mutate\n"
            "tokens_used: 10 / 400\nverify: NOT_RUN(0)\nartifacts: []\n"
            "=== DELTA ===\n- mut: src/a.py#/stack.__doc__\n=== NOTE ===\n补\n")
    res = runner.drive(root=root, task="补 docstring", ir=IR, mandate=MANDATE, slot="v_lean",
                       call=lambda s, u, m: {"text": text},
                       test_path="tests/test_a.py", max_turns=2)
    assert not res.verify.startswith("PASS")
    assert any(t.kind == "no_code" for t in res.turns)
