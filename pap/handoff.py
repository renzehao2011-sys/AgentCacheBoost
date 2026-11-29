"""handoff.py —— 把人建模成一个会拖期的子 Agent（agent_human）。

人只看到 NOTE(≤120字) + DELTA 折叠块 + 两个按钮：[apply] / [reject + 一句原因]。
reject 的原因自动编译回 IR.on_fail，沉淀成本人的审查口味。
"""
from __future__ import annotations

import json
import time

import compiler
import ledger
import notify
import store


def to_inbox(conn, mandate: dict, env, delta_text: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO inbox(ts,mandate_id,note,delta,risk,decision) VALUES(?,?,?,?,?,?)",
        (int(time.time()), (mandate or {}).get("id", ""), env.note,
         delta_text or "\n".join(env.delta), (mandate or {}).get("risk", "L1"), None))
    conn.commit()
    return cur.lastrowid


def pending(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM inbox WHERE decision IS NULL ORDER BY id").fetchall()]


def apply(conn, item_id: int) -> dict:
    conn.execute("UPDATE inbox SET decision='apply' WHERE id=?", (item_id,))
    conn.commit()
    ledger.record_run(conn, intent="handoff", verify="PASS(apply)", kind="handoff")
    return {"id": item_id, "decision": "apply"}


def reject(conn, item_id: int, reason: str, task: str) -> dict:
    """一次 reject 必须能编译出新的 on_fail 约束，否则回流就是假的。"""
    entry = compiler.reflow_reject(task, reason)
    conn.execute("UPDATE inbox SET decision='reject', reason=? WHERE id=?", (reason, item_id))
    conn.commit()
    ledger.record_run(conn, intent="handoff", verify="FAIL(E2)", note=reason[:120],
                     rejected=True, kind="handoff")
    return {"id": item_id, "decision": "reject", "constraint": entry["constraint"],
            "signature": entry["signature"]}


def notify_if_needed(conn, meta: dict, title: str = "PAP") -> str | None:
    if not notify.should_ring_me(meta):
        return None
    body = notify.three_line_summary(conn)
    notify.desktop_notify(title, body.replace("\n", " | "))
    return body
