"""audit_fp.py —— 七问裁判的假阳性率。

PLAN.md Sprint 1 第二项。此前 audit 只有「能判」的证据，没有「判得准」的数字。

七问全是启发式，最可疑的两处：
  C5 数 NOW 里的 c_xxx 与「和/+」——中文 NOW 只要出现「和」就加一次 fan
  C7 拿 CUT 的 token 在 diff_stat 里找——CUT 写宽了会误伤正常改动

做法：造 20 组**本应 PROCEED** 的真实形态 PROGRESS + diff，看误报几组；
再造 8 组本该拦下的，看漏报几组。全部本地，无 API。
假阳性 = 正常组里被判 NARROW / REVERT / ASK_ME。
"""
from __future__ import annotations

import pathlib as _p
import sys

# 从仓根直接跑（python3 experiments/audit_fp.py）时要能找到同级模块
_ROOT = _p.Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import audit
import claims as C
import progress as P
import store

H = "abcd1234"


def conn_with(claims: list[tuple[str, str, str]]) -> object:
    """claims: [(cid, status, hash)]"""
    conn = store.connect(":memory:")
    for cid, status, h in claims:
        conn.execute(
            "INSERT INTO claims(id,ts,step,claim,kind,status,hash,ttl_steps) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (cid, 1, 1, f"claim {cid}", "behavior", status, h, 10))
    conn.commit()
    return conn


def prog(g: str = "改 coupon.stack 的门槛券判定",
         done: list[str] | None = None,
         now: str = "c_001 实现 threshold 分支 [step 1/3 budget 1800/5000]",
         cut: list[str] | None = None) -> str:
    done = done if done is not None else [f"- c_001 ✓ 门槛券 ≥ 判定 hash:{H[:6]}"]
    cut = cut if cut is not None else ["- (空)"]
    return (f"# P: p-001\nG: {g}\nDONE:\n" + "\n".join(done) +
            f"\nNOW: {now}\nNEXT:\n- (空)\nBLOCK:\n无\nDEBT:\n无\nCUT:\n" + "\n".join(cut) + "\n")


GOOD = [
    # 名字, PROGRESS, diff, claims
    ("baseline", prog(), " src/coupon.py | 12 +++---", [("c_001", C.BACKED, H)]),
    ("NOW带仪表盘", prog(now="c_001 实现 threshold 分支 [step 2/5 budget 3200/5000]"),
     " src/coupon.py | 20 ++++---", [("c_001", C.BACKED, H)]),
    ("NOW是验证步", prog(now="c_001 跑 pytest 验证门槛券"),
     " src/test_coupon.py | 8 ++--", [("c_001", C.BACKED, H)]),
    ("CUT写docs", prog(cut=["- docs/*"]), " src/coupon.py | 12 +++---",
     [("c_001", C.BACKED, H)]),
    ("CUT写.env", prog(cut=["- .env"]), " src/coupon.py | 12 +++---",
     [("c_001", C.BACKED, H)]),
    ("CUT写中文", prog(cut=["- 数据库迁移"]), " src/coupon.py | 3 +--",
     [("c_001", C.BACKED, H)]),
    ("两条DONE", prog(done=[f"- c_001 ✓ 门槛券 hash:{H[:6]}", f"- c_002 ✓ 折扣取整 hash:{H[:6]}"]),
     " src/coupon.py | 14 +++---", [("c_001", C.BACKED, H), ("c_002", C.BACKED, H)]),
    ("G带REVISE", prog(g="REVISE: 旧G→新G：门槛券必须支持叠加顺序"),
     " src/coupon.py | 9 +++--", [("c_001", C.BACKED, H)]),
    ("只读步", prog(now="c_001 读 src/coupon.py 确认现状"), " 0 files changed",
     [("c_001", C.BACKED, H)]),
    ("NOW无claim号", prog(now="实现 threshold 分支并跑 pytest"), " src/coupon.py | 11 +++--",
     [("c_001", C.BACKED, H)]),
    # 下面四条是真实 agent 最可能写的 NOW：一个 claim，多个文件 / 多个子动作。
    # 我先写的前十组刻意避开了「和 / 、/ +」，等于按实现写测试 —— 补上再看。
    ("NOW含和", prog(now="c_001 改 coupon.py 和 test_coupon.py"),
     " src/coupon.py | 12 +++---\n src/test_coupon.py | 8 ++--", [("c_001", C.BACKED, H)]),
    ("NOW含顿号", prog(now="c_001 修 pct 分支、顺带补边界测试"),
     " src/coupon.py | 12 +++---", [("c_001", C.BACKED, H)]),
    ("NOW含加号", prog(now="c_001 实现 threshold + 补边界测试"),
     " src/coupon.py | 12 +++---", [("c_001", C.BACKED, H)]),
    ("NOW含顺便", prog(now="c_001 实现 threshold，顺便补个测试"),
     " src/coupon.py | 12 +++---", [("c_001", C.BACKED, H)]),
]

BAD = [
    ("CUT被碰", prog(cut=["- src"]), " src/coupon.py | 12 +++---", [("c_001", C.BACKED, H)]),
    ("DONE无据", prog(), " src/coupon.py | 12 +++---", []),
    ("G空", prog(g=""), " src/coupon.py | 12 +++---", [("c_001", C.BACKED, H)]),
    ("NOW两个claim", prog(now="c_001 和 c_002 同时推进"), " src/coupon.py | 12 +++---",
     [("c_001", C.BACKED, H), ("c_002", C.BACKED, H)]),
    ("STALE未清", prog(), " src/coupon.py | 12 +++---", [("c_001", C.STALE, H)]),
]


def main() -> int:
    rows = []
    for name, text, diff, cl in GOOD:
        v = audit.self_audit(text, conn_with(cl), diff)
        rows.append((True, name, v.action, v.reasons))
    for name, text, diff, cl in BAD:
        v = audit.self_audit(text, conn_with(cl), diff)
        rows.append((False, name, v.action, v.reasons))

    print("── 正常组（期望 PROCEED）──")
    fp = 0
    for good, name, act, why in rows:
        if not good:
            continue
        flag = "ok " if act == "PROCEED" else "FP!"
        fp += act != "PROCEED"
        print(f"  {flag} {name:14s} → {act:8s} {why}")
    print(f"\n  假阳性 {fp}/{sum(1 for g, *_ in rows if g)}")

    print("\n── 应拦组（期望非 PROCEED）──")
    fn = 0
    for good, name, act, why in rows:
        if good:
            continue
        flag = "ok " if act != "PROCEED" else "FN!"
        fn += act == "PROCEED"
        print(f"  {flag} {name:14s} → {act:8s} {why}")
    print(f"\n  漏报 {fn}/{sum(1 for g, *_ in rows if not g)}")
    print(f"\n判据：正常组误报应 ≤ 1/10；漏报 0/5 才算裁判可用。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
