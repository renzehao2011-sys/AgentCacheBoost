"""内部状态不许漏进模型上下文。

三处静默缺陷的同一类根因：链路上把「键」当「值」、把「内部状态」当「观测目标」。
这组测试锁死这件事，防止第四次。
"""
import pathlib

import runner

IR = {"intent": "mutate", "scope": {"paths": ["src/a.py"]},
      "mandate": {"id": "mnt_t", "intent": "mutate", "risk": "L1", "ttl": 900,
                  "scope": {"paths": ["src/a.py"]}}}


def _ws(t):
    (t / "src").mkdir()
    (t / "src/a.py").write_text("def stack(p, c):\n    return p\n", encoding="utf-8")
    (t / "tests").mkdir()
    (t / "tests/test_a.py").write_text(
        "import sys,pathlib\n"
        "sys.path.insert(0,str(pathlib.Path(__file__).parent.parent/'src'))\n"
        "from a import stack\ndef test_t():\n    assert stack(1,[]) == 1\n",
        encoding="utf-8")
    return t


def test_obs_has_no_internal_keys(tmp_path):
    """obs= 里只能有真实目标，不能有 __same__ / __error__ / __refuse__。"""
    seen = []

    def call(_s, u, _m):
        seen.append(u)
        return {"text": "=== META ===\ns: need\nconf: 0.5\nnext: ME\nintent: mutate\n"
                        "tokens_used: 1 / 400\nverify: NOT_RUN(0)\nartifacts: []\n"
                        "=== DELTA ===\n- need: observe src/a.py\n=== NOTE ===\n看\n"}

    root = _ws(tmp_path)
    runner.drive(root=root, task="改 src/a.py 的 stack", ir=IR, mandate=IR["mandate"],
                 slot="v_lean", call=call, test_path="tests/test_a.py", max_turns=4)
    # 至少有一次 user 里带了 obs=
    obs_lines = [ln for u in seen for ln in u.splitlines() if ln.startswith("obs=")]
    assert obs_lines, "没有出现 obs= 行"
    for ln in obs_lines:
        assert "__same__" not in ln
        assert "__error__" not in ln
        assert "__refuse__" not in ln


def test_delta_carries_body_not_key(tmp_path):
    """delta= 里必须是文件正文，不能只是路径名。"""
    seen = []

    def call(_s, u, _m):
        seen.append(u)
        return {"text": "=== META ===\ns: need\nconf: 0.5\nnext: ME\nintent: mutate\n"
                        "tokens_used: 1 / 400\nverify: NOT_RUN(0)\nartifacts: []\n"
                        "=== DELTA ===\n- need: observe src/a.py\n=== NOTE ===\n看\n"}

    root = _ws(tmp_path)
    runner.drive(root=root, task="改 src/a.py 的 stack", ir=IR, mandate=IR["mandate"],
                 slot="v_simple", call=call, test_path="tests/test_a.py", max_turns=4)
    delta_lines = [ln for u in seen for ln in u.splitlines() if ln.startswith("delta=")]
    assert delta_lines, "没有出现 delta= 行"
    # 至少有一行里含源码关键字（证明传的是正文不是路径）
    joined = "\n".join(delta_lines)
    assert "def stack" in joined or "return" in joined, \
        f"delta 只传了键没有正文：{delta_lines[:2]}"
