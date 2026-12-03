import pathlib
import runner

IR = {"intent": "mutate", "scope": {"paths": ["src/a.py"]},
      "mandate": {"id": "mnt_t", "intent": "mutate", "risk": "L1", "ttl": 900,
                  "scope": {"paths": ["src/a.py"]}}}

def _ws(t):
    (t/"src").mkdir(); (t/"src/a.py").write_text("def stack(p, c):\n    return p\n", encoding="utf-8")
    (t/"tests").mkdir()
    (t/"tests/test_a.py").write_text(
        "import sys,pathlib\nsys.path.insert(0,str(pathlib.Path(__file__).parent.parent/'src'))\n"
        "from a import stack\ndef test_t():\n    assert stack(1,[]) == 1\n", encoding="utf-8")
    return t

def test_wrong_name_caught(tmp_path):
    root = _ws(tmp_path)
    text = ("=== META ===\ns: ok\nconf: 0.9\nnext: ME\nintent: mutate\n"
            "tokens_used: 10 / 400\nverify: NOT_RUN(0)\nartifacts: []\n"
            "=== DELTA ===\n- mut: src/a.py#/stack\n=== NOTE ===\nx\n"
            "```python\ndef apply_coupon(price, coupon):\n    return price\n```\n")
    res = runner.drive(root=root, task="改 src/a.py 的 stack", ir=IR, mandate=IR["mandate"],
                       slot="v_lean", call=lambda s,u,m: {"text": text},
                       test_path="tests/test_a.py", max_turns=2)
    kinds = [t.kind for t in res.turns]
    print("kinds:", kinds)
    assert "wrong_func_name" in kinds, kinds
    # 文件里不该出现 apply_coupon
    assert "apply_coupon" not in (root/"src/a.py").read_text(), "错名字的函数被写进文件了"
