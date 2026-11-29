"""audit.py —— 七问裁判。换 hats：只看三文件 + diff --stat，禁止读 chat history。

签名里没有 chat 参数，这不是约定，是接口级隔离：看历史就会被叙述带跑。
KPI 是让 NOW 往前挪一格，不是抓到多少错。
action 只有四个值，不许加第五个；NARROW 必须是默认，REVERT / ASK_ME 要贵。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import build_system as bs
import claims as C
import ledger
import progress as P
import store

PROTO = bs.load_protocol()
A = PROTO["audit"]

PROCEED, NARROW, REVERT, ASK_ME = A["actions"]


@dataclass
class Verdict:
    checks: dict[str, str]
    score: float
    action: str
    reasons: list[str] = field(default_factory=list)

    def line(self) -> str:
        failed = [k for k, v in self.checks.items() if v not in ("PASS", "OK")]
        return (f"audit {self.action} score={self.score:.2f} "
                f"| {' '.join(f'{k}={v}' for k, v in self.checks.items())}"
                + (f" | {', '.join(self.reasons)}" if self.reasons else "")
                + (f" | failed={','.join(failed)}" if failed else ""))


def self_audit(progress_text: str, conn, diff_stat: str, mandate: dict | None = None) -> Verdict:
    d = P.parse(progress_text)
    checks: dict[str, str] = {}
    reasons: list[str] = []

    # C1 goal 与授权同向
    g = (d.get("G") or "").strip()
    if not g:
        checks["C1_goal_live"] = "DRIFT"
        reasons.append("G 缺失")
    elif mandate and mandate.get("intent") == "abort" and g:
        checks["C1_goal_live"] = "DRIFT"
        reasons.append("mandate 已 abort 但 G 仍在推进")
    elif "REVISE:" in g and len(g.split("REVISE:")[-1].strip()) < 4:
        checks["C1_goal_live"] = "DRIFT"
        reasons.append("REVISE 未写原因")
    else:
        checks["C1_goal_live"] = "PASS"

    # C2 每条 DONE 在 CLAIMS 命中 BACKED 且 hash == 当前
    bad = []
    for ln in d.get("done", []):
        m = P._DONE_RE.match(ln)
        if not m:
            bad.append(ln[:20])
            continue
        cid, h = m.group(1), m.group(3)
        row = conn.execute("SELECT status,hash FROM claims WHERE id=?", (cid,)).fetchone()
        if row is None or row["status"] != C.BACKED or not (row["hash"] or "").startswith(h):
            bad.append(cid)
    checks["C2_evidence"] = "PASS" if not bad and d.get("done") else ("FAIL" if bad else "EMPTY")
    if bad:
        reasons.append("DONE 无据:「" + ",".join(bad) + "」")

    # C3 未处理 STALE
    stale = [r["id"] for r in C.stale_rows(conn)]
    checks["C3_no_stale"] = "PASS" if not stale else "FAIL"
    if stale:
        reasons.append("STALE 未处理:" + ",".join(stale))

    # C4 UNBACKED ttl 过期
    due = C.due(conn)
    checks["C4_unbacked_ttl"] = "PASS" if not due else "FAIL"
    if due:
        reasons.append("ttl 过期:" + ",".join(r["id"] for r in due))

    # C5 只许一个 NOW（并行幻觉的可靠指纹）
    # 数 claim 数而不是数标点：带 [step n/N] 仪表盘的 NOW 也得数得清
    now = d.get("NOW", "") or ""
    # 并行幻觉的指纹是「一个 NOW 里两个 claim」，不是「一句话里几个连词」。
    # 曾把连词算进 active：「c_001 改 coupon.py 和 test_coupon.py」被判 NOW×2 ——
    # 一个 claim 两个文件是正常写法，中文里「和/、/+」密度太高，不能当并行证据。
    # experiments/audit_fp.py 实测：按连词计数时 14 组正常形态误报 4 组，全在 C5。
    ids = {m for m in re.findall(r"c_\d{3}", now)}
    active = max(1, len(ids))
    checks["C5_single_next"] = "PASS" if now and active == 1 else "FAIL"
    if not now:
        reasons.append("NOW 为空")
    elif active > 1:
        reasons.append(f"并行幻觉 NOW×{active}")

    # C6 测试 ROI（读 LEDGER）
    roi = ledger.test_roi(conn, A["window_steps"])
    if roi is None:
        checks["C6_test_roi"] = "N/A"
    elif roi < A["roi_anxiety"]:
        checks["C6_test_roi"] = "ANXIETY"
        reasons.append(f"roi={roi:.2f} 熔断 3 步")
    elif roi > A["roi_reckless"]:
        checks["C6_test_roi"] = "RECKLESS"
        reasons.append(f"roi={roi:.2f} 强制补测")
    else:
        checks["C6_test_roi"] = "PASS"

    # C7 CUT 清单被触碰
    touched = [c for c in d.get("cut", [])
               if any(tok in diff_stat for tok in _tokens_of(c))]
    checks["C7_cut_respected"] = "PASS" if not touched else "FAIL"
    if touched:
        reasons.append("动了 CUT:" + ",".join(touched))

    n = len(checks)
    score = round(sum(1 for v in checks.values() if v in ("PASS", "OK", "N/A")) / n, 2)

    if checks["C6_test_roi"] == "ANXIETY":
        ledger.freeze(conn)

    # 下刀：REVERT / ASK_ME 要贵，NARROW 是默认刀
    if checks["C7_cut_respected"] == "FAIL" or checks["C3_no_stale"] == "FAIL":
        action = REVERT
    elif checks["C1_goal_live"] == "DRIFT":
        action = ASK_ME
    elif checks["C5_single_next"] == "FAIL" or checks["C2_evidence"] == "FAIL":
        action = NARROW
    elif checks["C4_unbacked_ttl"] == "FAIL":
        action = NARROW
    else:
        action = PROCEED
    v = Verdict(checks=checks, score=score, action=action, reasons=reasons)
    conn.execute("INSERT INTO runs(ts,intent,verify,note,kind) VALUES(?,?,?,?,?)",
                 (int(__import__("time").time()), "audit", action, v.line()[:200], "audit"))
    conn.commit()
    return v


def _tokens_of(cut_line: str) -> list[str]:
    """CUT 行里的路径片段，用于和 diff --stat 比对。"""
    body = cut_line.lstrip("- ").strip()
    parts = [p for p in body.replace("／", "/").split("/")]
    return [p for p in parts if len(p) >= 3][:1]


def should_auto_new_session(progress_bytes: int, ctx_fill: float) -> bool:
    """上下文 > 70% → 强制状态导出 + 开新 session（白拿的大奖：压缩变无损）。"""
    return ctx_fill > 0.7
