"""notify.py —— 出声资格白名单。主动性不是勇气问题，是「什么情况下才有资格出声」没定义。

四条正面判据之外：闭嘴，写 NOTE，落 SQLite，只给一条三行摘要。
永不输出「正在分析…」「我接下来打算…」「您看行吗」。
渠道：本机桌面通知 + 一个读 SQLite 的本地 HTML 页。不接企微 / 飞书 / 钉钉 / Telegram bot。
"""
from __future__ import annotations

import html
import pathlib
import shutil
import subprocess

import ledger
import store

THREE_LINE_FORBIDDEN = ("正在分析", "我接下来打算", "您看行吗", "请稍候")


def should_ring_me(meta: dict) -> bool:
    """meta 是 META 前缀或 Envelope.meta()。"""
    s = str(meta.get("s", "")).lower()
    risk = str(meta.get("risk", "")).upper()
    verify = str(meta.get("verify", ""))
    try:
        used, budget = [int(x) for x in str(meta.get("tokens_used", "0 / 0")).split("/")]
    except ValueError:
        used, budget = 0, 0
    budget_left = 1.0 if not budget else max(0.0, 1 - used / budget)
    accept_passed = bool(meta.get("accept_passed", False))
    return (s == "need"
            or risk == "L2"
            or verify.upper().startswith("FAIL(E2)")
            or (budget_left < 0.2 and not accept_passed))


def next_needs_cost(env, prev_next: str | None) -> str | None:
    """填 ME 要付代价：NOTE 必须写明「我缺的是 X，不是缺 permission」；
    且不允许连续 2 轮填 ME。"""
    if env.next != "ME":
        return None
    if prev_next == "ME":
        raise ValueError("连续 2 轮 next=ME：下一步提案权被弃用")
    if "缺" not in env.note:
        return "next=ME 的 NOTE 必须写明缺什么（X），而不是缺 permission"
    return None


def three_line_summary(conn, limit: int = 3) -> str:
    """一屏三行：结果可用 / 要拍板 / 走不下去。"""
    rows = conn.execute("SELECT * FROM runs WHERE kind='exec' ORDER BY id DESC LIMIT 50").fetchall()
    usable = [r for r in rows if (r["verify"] or "").startswith("PASS") and not r["rejected"]]
    judge = [r for r in rows if r["rejected"]]
    stuck = [r for r in rows if (r["verify"] or "").startswith("FAIL") and not r["rejected"]]
    lines = [
        f"可用 {len(usable)} 条 | 最近: {(usable[0]['intent'] if usable else '-')}",
        f"要拍板 {len(judge)} 条 | 最近: {(judge[0]['note'] if judge else '-') or '-'}"[:160],
        f"走不下去 {len(stuck)} 条 | {ledger.summary_line(conn)}",
    ]
    return "\n".join(lines[:limit])


def desktop_notify(title: str, body: str) -> bool:
    """本机桌面通知；没有 notify-send 就静默落库（不引外部依赖）。"""
    exe = shutil.which("notify-send")
    if not exe:
        return False
    try:
        subprocess.run([exe, title, body], check=False, timeout=5)
        return True
    except Exception:
        return False


def render_html(conn, out: str | pathlib.Path = "inbox.html") -> pathlib.Path:
    rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 40").fetchall()
    esc = html.escape
    tr = "\n".join(
        f"<tr><td>{esc(str(r['id']))}</td><td>{esc(str(r['intent']))}</td>"
        f"<td>{esc(str(r['verify']))}</td><td>{esc(str(r['note'] or ''))}</td>"
        f"<td>{esc(str(r['hit_rate']))}</td><td>{esc(str(r['tokens_out']))}</td></tr>"
        for r in rows)
    p = pathlib.Path(out)
    p.write_text(
        "<!doctype html><meta charset=utf-8><title>PAP 收件箱</title>"
        "<style>body{font:13px/1.5 ui-monospace,monospace;margin:24px}"
        "td,th{padding:2px 10px;border-bottom:1px solid #ddd;text-align:left}"
        "</style><h3>需你点头的三类：结果可用 / 要拍板 / 走不下去</h3>"
        f"<pre>{esc(three_line_summary(conn))}</pre>"
        "<table><tr><th>#</th><th>intent</th><th>verify</th><th>note</th>"
        f"<th>hit</th><th>out</th></tr>{tr}</table>", encoding="utf-8")
    return p
