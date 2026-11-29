"""claims.py —— 把「我觉得做完了」变成可赖账的欠条。

规则（唯一真相源，append-only）：
- 证据有效 ⟺ 被验证文件的 hash 未变。文件没动 → 断言成立 → 重跑是浪费，直接复用。
- 文件动了 → 该断言自动降级 STALE → 只允许重跑这一个测试，不是全套。
- ttl_steps 是第二根刺：UNBACKED 活不过 N 步，到点强制二选一（降级进 BACKLOG 或删除）。
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sqlite3
import time
from dataclasses import dataclass

import store

BACKED, STALE, UNBACKED = "BACKED", "STALE", "UNBACKED"


@dataclass
class Evidence:
    type: str                       # test | grep | diff
    files: list[str]                # 被验证文件（hash 绑定对象）
    node: str = ""                  # test 节点 id / grep pattern
    count: int | None = None

    def as_json(self) -> str:
        d = {"type": self.type, "files": sorted(self.files), "node": self.node}
        if self.count is not None:
            d["count"] = self.count
        return json.dumps(d, sort_keys=True, ensure_ascii=False)

    @staticmethod
    def from_json(s: str | None) -> "Evidence":
        if not s:
            return Evidence("none", [])
        d = json.loads(s)
        return Evidence(d.get("type", "none"), d.get("files", []),
                        d.get("node", ""), d.get("count"))


_IMPORT_RE = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.M)


def expand_deps(root: str | pathlib.Path, files: list[str], max_depth: int = 3) -> list[str]:
    """把本地 import 展开进证据集。

    不做这步，a.py import b.py 时改 b.py 不会降级 —— 断言在陈旧状态下继续通过（实测漏判）。
    只展开项目内存在的模块；标准库与第三方不动。
    """
    root = pathlib.Path(root)
    seen: set[str] = set()
    queue = [(f, 0) for f in files]
    while queue:
        rel, depth = queue.pop()
        if rel in seen:
            continue
        seen.add(rel)
        if depth >= max_depth or not rel.endswith(".py") or not (root / rel).exists():
            continue
        src = (root / rel).read_text(encoding="utf-8", errors="ignore")
        for m in _IMPORT_RE.finditer(src):
            mod = (m.group(1) or m.group(2) or "").split(".")[0]
            if not mod:
                continue
            for cand in (f"{mod}.py", f"{mod}/__init__.py"):
                if (root / cand).exists():
                    queue.append((cand, depth + 1))
    return sorted(seen)


def evidence_hash(root: str | pathlib.Path, files: list[str]) -> str:
    """排序后拼内容再哈希：与文件系统遍历顺序、时间戳无关。"""
    root = pathlib.Path(root)
    h = hashlib.sha256()
    for rel in sorted(files):
        p = root / rel
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(p.read_bytes() if p.exists() else b"<missing>")
        h.update(b"\x1e")
    return h.hexdigest()[:12]


def append(conn: sqlite3.Connection, claim: str, kind: str = "behavior",
           ev: Evidence | None = None, root: str | pathlib.Path = ".",
           ttl_steps: int = 8, status: str | None = None) -> str:
    st = store.step(conn)
    cur = conn.execute("SELECT COUNT(*) c FROM claims").fetchone()["c"]
    cid = f"c_{cur + 1:03d}"
    h = evidence_hash(root, ev.files) if ev and ev.files else None
    if status is None:
        status = BACKED if h else UNBACKED
    if ev and ev.files and ev.type in ("test", "grep", "diff"):
        expanded = expand_deps(root, sorted(ev.files))
        if expanded != sorted(ev.files):
            ev = Evidence(ev.type, expanded, ev.node, ev.count)
            h = evidence_hash(root, ev.files)
    conn.execute(
        "INSERT INTO claims(id,ts,step,kind,claim,evidence,files,hash,ttl_steps,status,last_verified)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (cid, int(time.time()), st, kind, claim,
         ev.as_json() if ev else None,
         json.dumps(sorted(ev.files)) if ev else None,
         h, ttl_steps, status, int(time.time()) if h else None))
    conn.commit()
    return cid


def verify(conn: sqlite3.Connection, cid: str, root: str | pathlib.Path = ".") -> str:
    """重算 hash；变了 → STALE（只重跑这一个），没变 → BACKED（禁止重跑）。"""
    row = conn.execute("SELECT * FROM claims WHERE id=?", (cid,)).fetchone()
    if row is None:
        raise KeyError(cid)
    ev = Evidence.from_json(row["evidence"])
    if not ev.files:
        return row["status"]
    h = evidence_hash(root, ev.files)
    new = BACKED if h == row["hash"] else STALE
    conn.execute("UPDATE claims SET status=?, last_verified=? WHERE id=?",
                 (new, int(time.time()), cid))
    conn.commit()
    return new


def rebind(conn: sqlite3.Connection, cid: str, root: str | pathlib.Path = ".") -> str:
    """修复后重验通过：同一断言、同一 claim_id，证据哈希更新为当前值并回 BACKED。

    与 append 的区别：append 是新增一条断言，rebind 是「这条断言仍然成立，证据已刷新」。
    没有它，Agent 每修一次就得新建 claim，账本会被同一句话灌满。
    """
    row = conn.execute("SELECT * FROM claims WHERE id=?", (cid,)).fetchone()
    if row is None:
        raise KeyError(cid)
    ev = Evidence.from_json(row["evidence"])
    if not ev.files:
        return row["status"]
    h = evidence_hash(root, ev.files)
    conn.execute("UPDATE claims SET hash=?, status=?, last_verified=?, step=? WHERE id=?",
                 (h, BACKED, int(time.time()), store.step(conn), cid))
    conn.commit()
    return BACKED


def sweep(conn: sqlite3.Connection, root: str | pathlib.Path = ".") -> list[str]:
    """整表回收：任何证据文件变动 → 对应断言降 STALE。返回降级清单。"""
    out = []
    for row in conn.execute("SELECT id FROM claims WHERE status=?", (BACKED,)).fetchall():
        if verify(conn, row["id"], root) == STALE:
            out.append(row["id"])
    return out


def needs_rerun(conn: sqlite3.Connection, cid: str) -> bool:
    """只有 STALE 才允许重跑；BACKED 重跑是明令禁止的浪费。"""
    row = conn.execute("SELECT status FROM claims WHERE id=?", (cid,)).fetchone()
    return row is not None and row["status"] != BACKED


def due(conn: sqlite3.Connection) -> list[dict]:
    """ttl 到点的 UNBACKED/STALE：意图不许冒充进度。"""
    st = store.step(conn)
    rows = conn.execute("SELECT * FROM claims WHERE status!=?", (BACKED,)).fetchall()
    return [dict(r) for r in rows if st - int(r["step"]) >= int(r["ttl_steps"])]


def count(conn: sqlite3.Connection, status: str | None = None) -> int:
    if status:
        return conn.execute("SELECT COUNT(*) c FROM claims WHERE status=?",
                            (status,)).fetchone()["c"]
    return conn.execute("SELECT COUNT(*) c FROM claims").fetchone()["c"]


def backed_rows(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM claims WHERE status=? ORDER BY id", (BACKED,))]


def stale_rows(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM claims WHERE status=? ORDER BY id", (STALE,))]


def debt_line(conn: sqlite3.Connection) -> str:
    rows = due(conn)
    if not rows:
        return "无"
    return "; ".join(f"{r['id']} {r['claim']} (ttl 已过 → 处理或删除)" for r in rows)
