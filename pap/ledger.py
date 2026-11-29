"""成本账 + 认知卫生四项。不做日志系统，就这几张表。

C6 熔断：跑测试从情绪动作变成有预算、有阈值的生产动作 —— 不禁止，计价。
  ROI = 近 N 步内「test 跑出 FAIL 或改变了某个决策」的次数 / 近 N 步 test 总调用次数
  ROI < 0.5 → ANXIETY，接下来 3 步禁止跑测试，只推进 NEXT[0]
  ROI > 2.0 → RECKLESS，强制补测
"""
from __future__ import annotations

import statistics
import time

import store

PRICE = {"hit": 0.02, "miss": 0.2, "out": 2.0}  # 元 / 百万 token


def record_test(conn, node: str, verdict: str, informative: bool, run_id: int = 0) -> None:
    conn.execute("INSERT INTO tests(ts,node,verdict,informative,step,run_id) VALUES(?,?,?,?,?,?)",
                 (int(time.time()), node, verdict, int(bool(informative)), store.step(conn), run_id))
    conn.commit()


def record_run(conn, *, intent: str, mandate_id: str = "", tokens_in: int = 0,
               tokens_out: int = 0, hit_rate: float = 0.0, verify: str = "",
               drift: bool = False, note: str = "", rejected: bool = False,
               slot: str = "", model: str = "", kind: str = "exec") -> int:
    cur = conn.execute(
        "INSERT INTO runs(ts,intent,mandate_id,tokens_in,tokens_out,hit_rate,verify,drift,note,"
        "rejected,slot,model,kind) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (int(time.time()), intent, mandate_id, tokens_in, tokens_out, hit_rate, verify,
         int(bool(drift)), note, int(bool(rejected)), slot, model, kind))
    conn.commit()
    return cur.lastrowid


def test_calls(conn, window: int = 10) -> int:
    st = store.step(conn)
    return conn.execute("SELECT COUNT(*) c FROM tests WHERE step > ?", (st - window,)).fetchone()["c"]


def test_roi(conn, window: int = 10) -> float | None:
    st = store.step(conn)
    row = conn.execute(
        "SELECT COUNT(*) total, COALESCE(SUM(informative),0) inf FROM tests WHERE step > ?",
        (st - window,)).fetchone()
    if not row["total"]:
        return None
    return row["inf"] / row["total"]


def freeze(conn) -> None:
    conn.execute("INSERT INTO ledger_moves(ts,step,detail) VALUES(?,?,?)",
                 (int(time.time()), store.step(conn), "anxiety_freeze:3"))
    conn.commit()


def frozen_until(conn) -> int:
    row = conn.execute("SELECT step FROM ledger_moves WHERE detail='anxiety_freeze:3' "
                       "ORDER BY id DESC LIMIT 1").fetchone()
    return (int(row["step"]) + 3) if row else -1


def may_run_tests(conn) -> bool:
    return store.step(conn) > frozen_until(conn)


def exec_runs(conn):
    return conn.execute("SELECT * FROM runs WHERE kind='exec' ORDER BY id").fetchall()


def cost(conn) -> float:
    row = conn.execute("SELECT COALESCE(SUM(tokens_in),0) i, COALESCE(SUM(tokens_out),0) o, "
                       "COALESCE(AVG(CASE WHEN kind='exec' THEN hit_rate END),0) h "
                       "FROM runs").fetchone()
    hit = row["h"] or 0.0
    return round(row["i"] / 1e6 * (PRICE["hit"] * hit + PRICE["miss"] * (1 - hit))
                 + row["o"] / 1e6 * PRICE["out"], 4)


def advance_density(conn) -> float:
    """每 100k token 产出的 BACKED 断言数。"""
    import claims as C
    row = conn.execute("SELECT COALESCE(SUM(tokens_in)+SUM(tokens_out),0) t FROM runs "
                       "WHERE kind='exec'").fetchone()
    if not row["t"]:
        return 0.0
    return round(C.count(conn, "BACKED") / (row["t"] / 100_000), 3)


def loop_rate(conn) -> float:
    """连续 2 步 verify FAIL，或 drift 的 run：空转指纹。目标 < 8%。"""
    rows = exec_runs(conn)
    if len(rows) < 2:
        return 0.0
    bad = 0
    for i, r in enumerate(rows):
        if r["drift"]:
            bad += 1
        elif i and (r["verify"] or "").startswith("FAIL") \
                and (rows[i - 1]["verify"] or "").startswith("FAIL"):
            bad += 1
    return round(bad / len(rows), 3)


def drift_catch(conn) -> float:
    """自审判判 DRIFT 的比例（假阳性需人工复核，目标 < 20%）。"""
    row = conn.execute("SELECT COUNT(*) c, SUM(CASE WHEN note LIKE '%C1_goal_live=DRIFT%' "
                       "THEN 1 ELSE 0 END) d FROM runs WHERE kind='audit'").fetchone()
    return round((row["d"] or 0) / row["c"], 3) if row["c"] else 0.0


def cognitive_line(conn) -> str:
    roi = test_roi(conn)
    return (f"advance_density {advance_density(conn)} | "
            f"test_roi {'n/a' if roi is None else f'{roi:.2f}'} | "
            f"loop_rate {loop_rate(conn)} | drift_catch {drift_catch(conn)}")


def verify_fail_rate(conn) -> float:
    row = conn.execute("SELECT COUNT(*) c, SUM(CASE WHEN verify LIKE 'FAIL%' THEN 1 ELSE 0 END) f "
                       "FROM runs WHERE kind='exec'").fetchone()
    return round((row["f"] or 0) / row["c"], 3) if row["c"] else 0.0


def summary_line(conn) -> str:
    """任何日志必须同行打印三个核心数：hit_rate / tokens_out 中位数 / verify_fail_rate。"""
    rows = exec_runs(conn)
    if not rows:
        return "0 跑"
    ok = sum(1 for r in rows if (r["verify"] or "").startswith("PASS"))
    need = sum(1 for r in rows if r["rejected"])
    drift = sum(1 for r in rows if r["drift"])
    outs = [int(r["tokens_out"] or 0) for r in rows]
    hits = [float(r["hit_rate"] or 0) for r in rows]
    roi = test_roi(conn)
    return (f"{len(rows)} 跑 / {ok} ok / {need} 需拍板 / {drift} revoke(drift) / {cost(conn)} 元"
            f" | hit_rate {statistics.fmean(hits):.3f}"
            f" tokens_out_med {int(statistics.median(outs))}"
            f" verify_fail_rate {verify_fail_rate(conn):.3f}"
            f" | test_roi {'n/a' if roi is None else f'{roi:.2f}'}"
            f" advance_density {advance_density(conn)}")
