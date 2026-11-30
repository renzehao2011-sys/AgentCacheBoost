"""T3 验收：session 是 L1，不 import claims/progress（L3）。

判据用 AST，不查字符串 —— docstring 里提到 progress 是说明，不是依赖。
"""
import ast
import pathlib

import pytest

import session

ROOT = pathlib.Path(__file__).resolve().parent.parent
L3 = {"ledger", "claims", "progress", "store", "audit", "handoff", "notify"}


def _imports(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text())
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])
        elif isinstance(n, ast.Import):
            mods.update(a.name.split(".")[0] for a in n.names)
    return mods


def test_session_has_no_l3_imports():
    got = _imports(ROOT / "session.py")
    assert not (got & L3), f"session 仍依赖 {got & L3}"


def test_export_state_requires_injection():
    """不注入必须显式报错 —— 不能静默降级成「不导出」。"""
    with pytest.raises(TypeError) as ei:
        session.export_state(None, "/tmp", None, 0.82)
    assert "注入 io" in str(ei.value)


def test_export_state_works_with_injection(tmp_path):
    """注入后行为与改前一致：写出 PROGRESS.md 并返回起手包。"""
    import pipeline
    import progress
    import store

    conn = store.connect(":memory:")
    prog = progress.Progress(pid="p1", ts="2026-11-30T23:30", goal="验证注入")
    out = session.export_state(conn, tmp_path, prog, 0.82, io=pipeline.session_io())
    assert out["exported"] is True
    assert out["bytes"] > 0
    assert out["pinned"].startswith("hash:")
    assert (tmp_path / ".agent" / "PROGRESS.md").exists()
    conn.close()


def test_below_threshold_still_skips():
    """70% 以下不导出 —— 注入改造不能改变这条判据。"""
    assert session.must_export(0.70) is False
    assert session.must_export(0.71) is True
