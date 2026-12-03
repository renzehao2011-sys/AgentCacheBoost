"""need: observe 通道的离线验证：不烧钱，验的是「执行体有没有照协议办事」。

七个行为，每个都是真实失败里出现过的：
  1. need: observe → 执行体代跑，不回文件全文
  2. tool_call 第一次 → 拒绝 + 重试一次
  3. tool_call 重试仍犯 → FAIL(E_ACTION_CHANNEL)，绝不执行
  4. 空 DELTA 连续 3 次 → abort(E_EMPTY_DELTA)
  5. mut: x.json#/a/b set {...} → 真写进 JSON
  6. 代码块 → 应用 + verify PASS
  7. 观察与 mutate 交替 → 跳数正确，obs 只在观察轮出现
"""
from __future__ import annotations

import json
import pathlib

import envelope as E
import build_system as bs
import executor
import runner


def _env(delta: list[str], note: str = "", verify: str = "PENDING", s: str | None = None) -> str:
    return E.emit(E.Envelope(s=s or ("ok" if delta else "partial"), conf=0.9, next="ME", intent="mutate",
                             tokens_used="200 / 1200", verify=verify,
                             artifacts=[], delta=delta, note=note))


def _script(*texts):
    """按顺序返回预设输出；用完后重复最后一个。"""
    seq = list(texts)
    state = {"i": 0}

    def call(system, user, max_tokens):
        i = min(state["i"], len(seq) - 1)
        state["i"] += 1
        return {"text": seq[i]}
    return call


def _ws(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "src/__init__.py").write_text("")
    (tmp_path / "src/a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "tests/test_a.py").write_text(
        "from src.a import f\n\ndef test_f():\n    assert f() == 2\n", encoding="utf-8")
    (tmp_path / "ui.json").write_text('{"theme": {"mode": "light"}}\n', encoding="utf-8")
    return tmp_path


IR = {"intent": "mutate", "scope": {"paths": ["src/a.py"]}, "accept": ["test:tests/test_a.py PASS"],
      "mandate": {"id": "mnt_t", "risk": "L1", "ttl_sec": 900,
                  "budget": {"tokens_out": 1200, "steps": 6, "wall_sec": 90}}}
MANDATE = dict(IR["mandate"], intent="mutate")


def test_need_observe_is_executed_by_worker(tmp_path):
    root = _ws(tmp_path)
    obs = _env(["- need: observe src/a.py"])
    fixed = _env(["- mut: src/a.py# set fix"],
                 note="改好了") + "```python\ndef f():\n    return 2\n```\n"
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(obs, fixed), test_path="tests/test_a.py")
    assert res.turns[0].kind == "observe"
    assert res.obs_rounds == 1
    assert res.turns[0].obs["src/a.py"]["lines"] == 2
    assert res.ok, res.line()


def test_observe_gives_anchor_not_body_for_big_file(tmp_path):
    """大文件只回锚点：回全文会锚定旧接口（踩过）。

    小文件是例外 —— 见 tests/test_observe_anchors.py::test_small_py_gives_full_text。
    小文件不给正文时模型看不到原签名，会自己编一个（实测闭环 0/6）。
    """
    root = _ws(tmp_path)
    big = "\n".join(f"def g{i}(x):\n    return x + {i}\n" for i in range(30))
    (root / "src/a.py").write_text(big, encoding="utf-8")
    res = runner.drive(root=root, task="看 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(_env(["- need: observe src/a.py"])),
                       test_path="tests/test_a.py", max_turns=1)
    payload = json.dumps(res.turns[0].obs, ensure_ascii=False)
    assert "|F|g0|" in payload, "大文件该给锚点"
    assert "return x + 0" not in payload, "但别给函数体"


def test_observe_gives_body_for_small_file(tmp_path):
    """小文件必须给正文（否则模型看不到签名只能猜），但正文不进 obs。

    obs 在 user 第 5 行，后面还有 verify/delta；把几千字节正文塞进这里，
    会把「不命中前缀」整体撑大。正文改走 delta（段尾），观察层照给不误。
    """
    root = _ws(tmp_path)
    o = executor.Worker(root, MANDATE).observe("src/a.py")
    assert o.text, "观察层必须给正文"
    ctx = runner._obs_ctx(o, root / "src/a.py")
    assert "text" not in ctx, "正文不该出现在 obs 里"
    assert ctx["lines"] > 0


def test_expand_body_goes_to_delta(tmp_path):
    """展开正文要出现在 user 的 delta 段里。"""
    ctx_delta = {"obs": {"src/a.py": {"sha": "x", "lines": 3, "exists": True}},
                 "delta": ["def f():\n    return 1\n"]}
    user = bs.build_user({"intent": "modify", "mandate": MANDATE, "task": "t"}, ctx_delta)
    assert "delta=" in user and "def f" in user


def test_tool_call_is_rejected_then_retried(tmp_path):
    root = _ws(tmp_path)
    bad = '<tool_call>{"name": "observe", "arguments": {"target": "a.py"}}</tool_call>'
    good = _env(["- mut: src/a.py# set ok"]) + "```python\ndef f():\n    return 2\n```\n"
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(bad, good), test_path="tests/test_a.py")
    assert res.turns[0].kind == "fmt_error"
    assert res.ok, res.line()


def test_tool_call_twice_aborts_without_touching_file(tmp_path):
    root = _ws(tmp_path)
    bad = '<tool_call>{"name": "act"}</tool_call>'
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(bad), test_path="tests/test_a.py")
    assert res.aborted == "E_ACTION_CHANNEL"
    assert res.verify == "FAIL(E_ACTION_CHANNEL)"
    assert (root / "src/a.py").read_text() == "def f():\n    return 1\n"   # 一个字节没动


def test_empty_delta_streak_aborts(tmp_path):
    root = _ws(tmp_path)
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(_env([])), test_path="tests/test_a.py")
    assert res.aborted == "E_EMPTY_DELTA"
    assert len(res.turns) == 3


def test_mut_set_writes_json(tmp_path):
    root = _ws(tmp_path)
    text = _env(["- mut: ui.json#/theme/mode set {\"dark\": true}"])
    runner.drive(root=root, task="改 ui.json", ir=IR, mandate=MANDATE, slot="v_simple",
                 call=_script(text), test_path="tests/test_a.py", max_turns=1, dry_run=False)
    data = json.loads((root / "ui.json").read_text())
    assert data["theme"]["mode"] == {"dark": True}


def test_code_block_applied_and_verified(tmp_path):
    root = _ws(tmp_path)
    good = _env(["- mut: src/a.py# set"]) + "```python\ndef f():\n    return 2\n```\n"
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(good), test_path="tests/test_a.py", dry_run=False)
    assert res.ok and res.turns[-1].kind == "mutate"
    assert (root / "src/a.py").read_text().strip().endswith("return 2")


def test_dry_run_does_not_write(tmp_path):
    root = _ws(tmp_path)
    good = _env([]) + "```python\ndef f():\n    return 2\n```\n"
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(good), test_path="tests/test_a.py", dry_run=True)
    assert not res.ok
    assert (root / "src/a.py").read_text() == "def f():\n    return 1\n"


def test_observe_loop_is_broken_up(tmp_path):
    """反复 observe 同一文件 → 强制 mut 提示；仍不改就 abort，不无限烧钱。"""
    root = _ws(tmp_path)
    obs = _env(["- need: observe src/a.py"])
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(obs), test_path="tests/test_a.py", max_turns=8)
    assert res.aborted == "E_OBSERVE_LOOP"
    kinds = [t.kind for t in res.turns]
    # 第 3 次请求同一文件起改为 observe_refused（不再执行 observe），
    # 超过 2×observe_repeat 才 abort —— 这是 E1 的硬上限
    assert "observe_refused" in kinds, kinds
    # 关键判据：同一目标最多只观察 2 次
    assert sum(1 for t in res.turns if t.kind == "observe") <= 2, kinds


def test_watchdog_flags_observe_loop():
    import router as R
    st = R.RunState(meta={"intent": "mutate", "tokens_used": "10 / 400"},
                    mandate={"intent": "mutate"}, obs_same_path=2)
    assert "force_mut_or_abort:observe_loop" in R.watchdog(st)


def test_empty_ok_envelope_is_rejected(tmp_path):
    """合规但空转：s=ok 却没有 DELTA —— 必须当成格式违规并要求重写。"""
    root = _ws(tmp_path)
    empty_ok = ('=== META ===\ns:           ok\nconf:        0.90\nnext:        ME\n'
                'intent:      mutate\ntokens_used: 200 / 1200\nverify:      PENDING\n'
                'artifacts:   []\n=== DELTA ===\n- (empty)\n=== NOTE ===\n已完成\n')
    good = _env(["- mut: src/a.py# set"]) + "```python\ndef f():\n    return 2\n```\n"
    res = runner.drive(root=root, task="改 src/a.py", ir=IR, mandate=MANDATE, slot="v_simple",
                       call=_script(empty_ok, good), test_path="tests/test_a.py", dry_run=False)
    assert res.turns[0].kind == "fmt_error"
    assert res.turns[0].detail == "E_EMPTY_OK"
    assert res.ok, res.line()


def test_unchanged_sha_gives_identical_obs_bytes(tmp_path):
    """sha 未变时 obs 上下文必须逐字节相同 —— 这是缓存能复用的唯一条件。

    实测真实闭环里模型常连续 observe 两次（它在找东西），这两轮之间文件没变，
    只要 obs 行字节相同，整个 user 就相同，前缀自然全命中。
    C2 把展开正文移出 obs 之后，这一点才成立：正文体积大且每次都可能不同。
    """
    root = _ws(tmp_path)
    w = executor.Worker(root, MANDATE)
    o1 = w.observe("src/a.py")
    o2 = w.observe("src/a.py")
    assert o1.sha == o2.sha
    c1 = runner._obs_ctx(o1, root / "src/a.py")
    c2 = runner._obs_ctx(o2, root / "src/a.py")
    assert json.dumps(c1, sort_keys=True) == json.dumps(c2, sort_keys=True)


def test_changed_file_gives_different_obs_bytes(tmp_path):
    """反过来：文件变了，obs 必须跟着变，不能为了命中率掩盖真实状态。"""
    root = _ws(tmp_path)
    w = executor.Worker(root, MANDATE)
    c1 = runner._obs_ctx(w.observe("src/a.py"), root / "src/a.py")
    (root / "src/a.py").write_text("def f():\n    return 42\n", encoding="utf-8")
    c2 = runner._obs_ctx(w.observe("src/a.py"), root / "src/a.py")
    assert c1["sha"] != c2["sha"]
