"""CLAIMS：证据哈希绑定、STALE 自动降级、只重跑失配那一个、ttl 到点。"""
from __future__ import annotations

import json
import sqlite3

import claims as C
import store


def _ws(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    return tmp_path


def test_append_backed_and_reuse_without_rerun(tmp_path):
    root = _ws(tmp_path)
    conn = store.connect(tmp_path / "app.db")
    ev = C.Evidence("test", ["src/a.py", "tests/test_a.py"], node="tests/test_a.py")
    cid = C.append(conn, "a.py 里的 x 恒为 1", ev=ev, root=root)
    assert conn.execute("SELECT status FROM claims WHERE id=?", (cid,)).fetchone()["status"] == C.BACKED
    assert C.needs_rerun(conn, cid) is False          # 文件没动 → 重跑是浪费，禁止
    assert C.verify(conn, cid, root) == C.BACKED


def test_file_change_marks_stale_and_only_one_test(tmp_path):
    root = _ws(tmp_path)
    conn = store.connect(tmp_path / "app.db")
    cid = C.append(conn, "x 恒为 1", ev=C.Evidence("test", ["src/a.py"]), root=root)
    (root / "src/a.py").write_text("x = 2\n", encoding="utf-8")
    swept = C.sweep(conn, root)
    assert swept == [cid]
    assert C.needs_rerun(conn, cid) is True
    assert len(C.stale_rows(conn)) == 1


def test_revert_restores_backed(tmp_path):
    root = _ws(tmp_path)
    conn = store.connect(tmp_path / "app.db")
    cid = C.append(conn, "x 恒为 1", ev=C.Evidence("test", ["src/a.py"]), root=root)
    (root / "src/a.py").write_text("x = 2\n", encoding="utf-8")
    assert C.verify(conn, cid, root) == C.STALE
    (root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
    assert C.verify(conn, cid, root) == C.BACKED


def test_hash_is_order_independent(tmp_path):
    root = _ws(tmp_path)
    a = C.evidence_hash(root, ["src/a.py", "tests/test_a.py"])
    b = C.evidence_hash(root, ["tests/test_a.py", "src/a.py"])
    assert a == b


def test_ttl_expiry_for_unbacked(tmp_path):
    conn = store.connect(tmp_path / "app.db")
    cid = C.append(conn, "设置页改成两栏（未做）", kind="intent", ttl_steps=2, status=C.UNBACKED)
    assert C.due(conn) == [] or C.due(conn)[0]["id"] == cid
    store.bump(conn, 3)
    due = C.due(conn)
    assert [d["id"] for d in due] == [cid]
    assert "ttl 已过" in C.debt_line(conn)


def test_claim_ids_sequential(tmp_path):
    conn = store.connect(tmp_path / "app.db")
    ids = [C.append(conn, f"claim {i}", status=C.UNBACKED) for i in range(3)]
    assert ids == ["c_001", "c_002", "c_003"]


def test_rebind_keeps_claim_id(tmp_path):
    """修复后重绑：同一 claim_id，hash 更新，回 BACKED。"""
    root = _ws(tmp_path)
    conn = store.connect(tmp_path / "app.db")
    cid = C.append(conn, "x 恒为 1", ev=C.Evidence("test", ["src/a.py"]), root=root)
    (root / "src/a.py").write_text("x = 2\n")
    assert C.verify(conn, cid, root) == C.STALE
    (root / "src/a.py").write_text("x = 1\n")
    assert C.rebind(conn, cid, root) == C.BACKED
    rows = conn.execute("SELECT id,status FROM claims").fetchall()
    assert [r["id"] for r in rows] == [cid]          # 没有新增，账本没被灌满


def test_evidence_expands_transitive_deps(tmp_path):
    """a.py import b.py 时，只列 a.py 会漏降级（实测：测试已红仍判 BACKED）。"""
    (tmp_path / "b.py").write_text("K = 1\n")
    (tmp_path / "a.py").write_text("from b import K\n\ndef f():\n    return K\n")
    conn = store.connect(tmp_path / "app.db")
    cid = C.append(conn, "a.f() == 1", ev=C.Evidence("test", ["a.py"]), root=tmp_path)
    files = json.loads(conn.execute("SELECT files FROM claims WHERE id=?", (cid,)).fetchone()["files"])
    assert "b.py" in files, files                       # 自动展开
    (tmp_path / "b.py").write_text("K = 2\n")
    assert C.sweep(conn, tmp_path) == [cid]
