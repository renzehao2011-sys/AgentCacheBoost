"""session.py —— 上下文 > 70% 强制「状态导出 + 开新 session」。

这是白拿的大奖：有了三文件，上下文压缩不再是摘要（有损，且摘要本身会绕圈），
而是状态导出（无损、可校验）。新 session 读 3KB 起手，远快于读 40k 历史，
且起手前缀冻结 → 命中率吃满。PIN 的就是 PROGRESS.md 的哈希。
"""
from __future__ import annotations

import pathlib

import claims as C
import progress as P

THRESHOLD = 0.70


def fill_ratio(used_tokens: int, context_limit: int) -> float:
    return round(used_tokens / context_limit, 3) if context_limit else 0.0


def must_export(ctx_fill: float) -> bool:
    return ctx_fill > THRESHOLD


def export_state(conn, root: str | pathlib.Path, prog: P.Progress,
                 ctx_fill: float, agent_dir: str | pathlib.Path = ".agent") -> dict:
    """三文件重写一遍（覆盖写），返回新 session 的起手包。"""
    if not must_export(ctx_fill):
        return {"exported": False, "ctx_fill": ctx_fill}
    d = pathlib.Path(root) / agent_dir
    d.mkdir(parents=True, exist_ok=True)
    P.from_claims(conn, prog, root)
    sha = P.write(d / "PROGRESS.md", prog)
    body = (d / "PROGRESS.md").read_text(encoding="utf-8")
    return {
        "exported": True,
        "ctx_fill": ctx_fill,
        "bytes": len(body.encode("utf-8")),
        "pinned": f"hash:{sha}",
        "takeover_ok": P.takeover_ok(body),
        "backed": C.count(conn, C.BACKED),
        "resume": "新 session 读 .agent/PROGRESS.md 起手；CLAIMS 复用已验断言，不重跑",
        "actions_to_takeover": 3,
    }
