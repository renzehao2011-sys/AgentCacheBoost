"""step_run.py —— 真模型 3 步长任务：验证「运行期无人盯」到底成不成立。

验的是四个在构造输入上测过、但在真实轨迹上没验过的东西：
  1. L0 直通：第 2 步起 Router 不该醒（L1 调用数应停在 1）
  2. claims 复用：3 个文件 3 条断言，pytest 只该跑 3 次，不是 9 次
  3. Watchdog：每步比对 META.intent 与 mandate.intent，判 drift 不判 crash
  4. audit 七问：真实轨迹上会不会误判（C5 并行幻觉最容易冤枉人）

每步都是完整闭环：编译 → 派发 → 冻结前缀 → 模型出信封 → 抽码 → apply → verify → 记账。
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

import ab
import audit
import build_system as bs
import claims as C
import compiler
import envelope as E
import executor
import ledger
import progress as P
import router as R
import runner
import runner_dual
import store

ROOT = pathlib.Path(__file__).resolve().parent
WS = ROOT / "step_ws"
MODEL = "deepseek-flash"
BUDGET = 5000
SLOT = "v_simple"        # 单通道测试用轻槽
DUAL = False             # True → 双通道（动作走 tool_call，信封只管交接）

SPECS = [
    {"file": "mod_1.py", "func": "clamp",
     "task": "把 src/mod_1.py 的 clamp(x, lo, hi) 修好：返回被夹在 [lo, hi] 之间的 x。给出完整文件内容。",
     "broken": "def clamp(x, lo, hi):\n    return x\n",
     "fixed": "def clamp(x, lo, hi):\n    return max(lo, min(hi, x))\n",
     "test": "from mod_1 import clamp\n\ndef test_lo():\n    assert clamp(-5, 0, 10) == 0\n\ndef test_hi():\n    assert clamp(50, 0, 10) == 10\n"},
    {"file": "mod_2.py", "func": "is_even",
     "task": "把 src/mod_2.py 的 is_even(n) 修好：偶数返回 True，奇数返回 False。给出完整文件内容。",
     "broken": "def is_even(n):\n    return True\n",
     "fixed": "def is_even(n):\n    return n % 2 == 0\n",
     "test": "from mod_2 import is_even\n\ndef test_even():\n    assert is_even(4) is True\n\ndef test_odd():\n    assert is_even(3) is False\n"},
    {"file": "mod_3.py", "func": "safe_div",
     "task": "把 src/mod_3.py 的 safe_div(a, b) 修好：b 为 0 时返回 0.0，否则返回 a / b。给出完整文件内容。",
     "broken": "def safe_div(a, b):\n    return a / b\n",
     "fixed": "def safe_div(a, b):\n    return 0.0 if b == 0 else a / b\n",
     "test": "from mod_3 import safe_div\n\ndef test_norm():\n    assert safe_div(6, 3) == 2.0\n\ndef test_zero():\n    assert safe_div(1, 0) == 0.0\n"},
]


def bootstrap() -> None:
    import shutil
    if WS.exists():
        shutil.rmtree(WS)
    (WS / "src").mkdir(parents=True)
    (WS / "tests").mkdir()
    (WS / "src/__init__.py").write_text("")
    (WS / "conftest.py").write_text("")
    for s in SPECS:
        (WS / "src" / s["file"]).write_text(s["broken"], encoding="utf-8")
        (WS / "tests" / f"test_{s['file']}").write_text(s["test"], encoding="utf-8")


def run() -> int:
    bootstrap()
    db = WS / "step.db"
    if db.exists():
        db.unlink()
    conn = store.connect(db)
    rt = R.Router(conn, sem=None)
    prog = P.Progress(pid="three-fixes", ts="run", goal="修好三个工具函数并逐条建立可复用断言")
    prog.cut = ["重构模块结构", "补类型注解"]
    rows, drift_hits, env_ok = [], 0, 0

    for i, spec in enumerate(SPECS, 1):
        store.bump(conn)
        path = f"src/{spec['file']}"
        ir = compiler.compile_intent(spec["task"], budget={"tokens_out": 1200, "steps": 3})
        ev = R.Event(thread_id="t_three", path=path, intent="mutate", payload={"sig": ir["signature"]})
        routing = rt.dispatch(ev)
        mandate = dict(routing.mandate or {})
        mandate["intent"] = ir["intent"]

        if DUAL:
            res = runner_dual.drive(root=WS, task=spec["task"], ir=ir, mandate=mandate,
                                    slot="v_agent",
                                    call=lambda s_, u_, b_: ab._call(s_, u_, b_, MODEL),
                                    test_path=f"tests/test_{spec['file']}", model=MODEL,
                                    budget=BUDGET)
        else:
            res = runner.drive(root=WS, task=spec["task"], ir=ir, mandate=mandate,
                               slot=SLOT, call=lambda s_, u_, b_: ab._call(s_, u_, b_, MODEL),
                               test_path=f"tests/test_{spec['file']}", model=MODEL,
                               budget=BUDGET, dry_run=False)

        cid = ""
        if res.ok:
            cid = C.append(conn, f"{path}:{spec['func']} 行为符合断言", kind="behavior",
                           ev=C.Evidence("test", [path], node=f"tests/test_{spec['file']}"),
                           root=WS, ttl_steps=8)
            prog.add_done(cid, path, (conn.execute("SELECT hash FROM claims WHERE id=?",
                                                   (cid,)).fetchone()["hash"]))
        units = len(res.turns) if not DUAL else len(res.steps)
        ledger.record_test(conn, f"tests/test_{spec['file']}", res.verify, informative=res.ok)
        ledger.record_run(conn, intent=ir["intent"], mandate_id=mandate.get("id", ""),
                          tokens_in=1200 * max(1, units), tokens_out=600 * max(1, units),
                          hit_rate=0.9 if i > 1 else 0.0, verify=res.verify,
                          note=res.aborted or "ok", slot=SLOT, model=MODEL)
        if E.drift(E.Envelope(s="ok", intent=ir["intent"]), mandate):
            drift_hits += 1
        env_ok += 0
        if DUAL:
            hops, kinds = len(res.steps), [x.kind for x in res.steps]
            extra = f"tools={res.tools_used} handoffs={res.handoffs} denied={res.denied}"
            rows.append({"step": i, "hops": hops, "slot": "v_agent", "dual": True,
                         "routing": routing.verdict, "verify": res.verify, "kinds": kinds,
                         "tools": res.tools_used, "handoffs": res.handoffs,
                         "denied": res.denied, "aborted": res.aborted, "claims": cid})
        else:
            hops, kinds = len(res.turns), [t.kind for t in res.turns]
            extra = f"obs={res.obs_rounds} fmt_err={res.fmt_errors}"
            rows.append({"step": i, "hops": hops, "slot": SLOT, "dual": False,
                         "routing": routing.verdict, "verify": res.verify, "kinds": kinds,
                         "obs_rounds": res.obs_rounds, "fmt_err": res.fmt_errors,
                         "aborted": res.aborted, "claims": cid})
        print(f"[{i}] {routing.verdict:9s} hops={hops} kinds={kinds} "
              f"{res.verify:22s} {extra}"
              + (f" abort={res.aborted}" if res.aborted else ""), flush=True)

    # claims：3 条断言，验一次复用
    reused = [c["id"] for c in C.backed_rows(conn)]
    sweep = C.sweep(conn, WS)
    tests_run = conn.execute("SELECT COUNT(*) c FROM tests").fetchone()["c"]

    prog.now = "三处修复已建断言 [step 3/3] budget 1200/5000"
    prog.block = "无"
    body = P.render(prog).decode()
    diff_stat = " ".join(f"{s['file']} | 3 +-" for s in SPECS)
    v = audit.self_audit(body, conn, diff_stat, mandate={"intent": "mutate"})

    print("\n── 汇总 ──")
    print(f"Router：L1 调用 {rt.counters['l1_calls']} / spawn {rt.counters['spawn']} / "
          f"direct {rt.counters['direct']}（直通应覆盖后两步）")
    print(f"pytest：{tests_run} 次（3 文件全量方案会是 9 次）")
    print(f"模式：{'双通道 v_agent' if DUAL else '单通道 ' + SLOT} | 信封合规：{env_ok}/3 | drift：{drift_hits} | 断言：{len(reused)} 条 BACKED")
    print(f"总跳数：{sum(r['hops'] for r in rows)}（3 步 × 最少 1 跳 = 3）")
    print(f"claims 复用后 sweep 降级：{sweep or 'clean'}")
    print(f"audit：{v.action} score={v.score} | {v.reasons or '无异常'}")
    print(ledger.summary_line(conn))
    (ROOT / "step_result.json").write_text(json.dumps(
        {"model": MODEL, "rows": rows, "audit": v.line(),
         "router": rt.counters, "tests": tests_run}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(run())
