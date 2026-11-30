"""pipeline.py —— 离线全链路：编译器 → 执行体 → 信封 → verify → 账本 → 自审 → 出声判定。

不联网、不烧钱：llm 走夹具信封；真正的模型调用只在 PAP_OFFLINE=0 时发生。
每一步都打印它产生的字节数/哈希/断言，没有「正在分析」类文案。
"""
from __future__ import annotations

import hashlib
import pathlib
import sys

import audit
import build_system as bs
import claims as C
import compiler
import envelope as E
import executor
import handoff
import ledger
import runner
import llm
import notify
import progress as P
import router as R
import store

ROOT = pathlib.Path(__file__).resolve().parent
WS = ROOT / "demo_ws"
TASK = ("把优惠券叠加规则从 UI 层下沉到 domain 层：修 src/coupon.py 使满减叠加后不低于 0，"
        "验收 pytest tests/test_coupon.py 全绿")

BUGGY = '''"""UI 层残留的优惠券叠加逻辑（待下沉）。"""


def stack(price: int, coupons: list[int]) -> int:
    total = price
    for c in coupons:
        total -= c
    return total
'''

FIXED = '''"""domain 层：优惠券叠加规则。满减按顺序叠加，结果不低于 0。"""


def stack(price: int, coupons: list[int]) -> int:
    return max(0, price - sum(coupons))
'''

TEST = '''from src.coupon import stack


def test_stack_floor():
    assert stack(100, [30, 30, 30, 30]) == 0


def test_stack_sum():
    assert stack(100, [30, 20]) == 50
'''


def bootstrap() -> None:
    (WS / "src").mkdir(parents=True, exist_ok=True)
    (WS / "tests").mkdir(parents=True, exist_ok=True)
    (WS / "src/coupon.py").write_text(BUGGY, encoding="utf-8")
    (WS / "tests/test_coupon.py").write_text(TEST, encoding="utf-8")
    (WS / "conftest.py").write_text("import pathlib, sys\n"
                                    "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n",
                                    encoding="utf-8")


def session_io():
    """把 progress / claims 包成 session.L3IO（L5 组装 L1+L3，方向正确）。"""
    import claims as C

    class _IO:
        from_claims = staticmethod(P.from_claims)
        write = staticmethod(P.write)
        takeover_ok = staticmethod(P.takeover_ok)
        count_backed = staticmethod(lambda conn: C.count(conn, C.BACKED))

    return _IO()


def _compile_and_record(conn, task: str, **kw) -> dict:
    """编译 + 记账。原 compiler.compile_and_record 搬到这里。

    为什么搬：compiler 是 L1（自然语言 → IR），记账是 L3（ledger）。
    焊在一起会让 compiler.py 顶层 import ledger，依赖图上出现 L1→L3 的边。
    """
    ir = compiler.compile_intent(task, **kw)
    ledger.record_run(conn, intent=ir["intent"], mandate_id=ir["mandate"]["id"],
                      tokens_in=len(task) // 4 + 40, tokens_out=90,
                      hit_rate=0.0, verify="IR", slot="-",
                      model=ir["compiled_by"], kind="compile")
    return ir


def run_once(quiet: bool = False, model: str | None = None) -> int:
    log = (lambda s: None) if quiet else (lambda s: print(s))
    bootstrap()
    db = ROOT / "app.db"
    if db.exists():
        db.unlink()                     # demo 每次干净起跑；真实运行不删库
    conn = store.connect(db)

    # 0. 启动自检：密钥只许在环境变量
    llm.startup_self_check(ROOT)
    log(f"[0] self-check ok | db={db.name} | offline={llm.offline()}")

    # 1. 编译器（MiMo 档）：自然语言 → IR
    ir = _compile_and_record(conn, TASK)
    log(f"[1] IR intent={ir['intent']} risk={ir['mandate']['risk']} "
        f"paths={ir['scope']['paths']} accept={ir['accept']} on_fail={ir['on_fail']} "
        f"by={ir['compiled_by']}")

    # 2. Router：L0 快筛 → 签 Mandate(ttl 900)
    rt = R.Router(conn)
    ev = R.Event(thread_id="t_coupon", path="src/coupon.py", intent=ir["intent"],
                 payload={"signature": ir["signature"]})
    routing = rt.dispatch(ev)
    if routing.mandate is None:
        log(f"[2] router {routing.verdict} reason={routing.reason}")
        return 1
    mandate = dict(routing.mandate)
    mandate["intent"] = ir["intent"]
    log(f"[2] router {routing.verdict} worker={routing.worker_id} "
        f"mandate={mandate['id']} risk={mandate['risk']} ttl={mandate['ttl_sec']}s")
    second = rt.dispatch(ev)                       # 订阅直通：Router 不再醒
    log(f"[2b] 第二次派发 {second.verdict}（direct 计数={rt.counters['direct']}，"
        f"L1 调用={rt.counters['l1_calls']}）")

    # 3. system 段（冻结）+ user 段（mandate 住这里）
    asm = bs.assemble(ir, slot="v_project")
    sys_sha = hashlib.sha256(asm["system"]).hexdigest()[:12]
    log(f"[3] system {len(asm['system'])}B sha={sys_sha} | user {len(asm['user'])}B "
        f"| mandate 在 user 段={'mandate_id' in asm['user']}")

    # 4. 执行体：observe → act(diff) → 人/策略 apply → verify
    w = executor.Worker(WS, mandate)
    obs = w.observe("src/coupon.py")
    log(f"[4] {obs.as_line()}")
    if model:
        # 真模型闭环：把控制权交给 runner，它负责 observe/act/verify 的来回。
        # 这一步以前是硬编码 FIXED 补丁 —— 那时「闭环能跑」只证明了机器没坏，没证明它能干活。
        # 格式指令放 user 侧（system 字节锁定的红线不动）。
        # 实测：同一 L2 任务，ladder 的 system 首行有硬指令 + user 末尾有模板 → 5/5；
        # pipeline 只有 system 中段的 ENVELOPE 描述 → 0/5。差的就是这两处，先补 user 侧。
        fmt_hint = ("\n\n# 输出格式（必须遵守）\n每一轮回复必须以 `=== META ===` 开头，"
                    "按三区给：META / DELTA / NOTE；代码块放在 NOTE 之后。\n")
        res = runner.drive(root=WS, task=TASK, ir=ir, mandate=mandate, slot="v_project",
                           call=lambda s_, u_, m_: {"text": llm.call(model, s_.encode(),
                                                                      u_ + fmt_hint, m)["text"]},
                           test_path="tests/test_coupon.py", model=model,
                           max_turns=runner.guard_budget(
                               TASK, int(mandate.get("budget", {}).get("steps", 6) or 6)),
                           dry_run=False)
        log(f"[4] 执行体 model={model} verify={res.verify} turns={[t.kind for t in res.turns]} "
            f"fmt_errors={res.fmt_errors} obs_rounds={res.obs_rounds} aborted={res.aborted}")
        act = {"applied": res.verify.startswith("PASS"), "stat": "", "hash": None}
        verdict, detail = res.verify, (res.turns[-1].detail if res.turns else "")
        ledger.record_test(conn, "tests/test_coupon.py", verdict, informative=True)
        log(f"[4d] verify {verdict} | {str(detail)[:80]}")
    else:
        env_stub = llm.call("deepseek_v4_1_flash", asm["system"], asm["user"],
                            stub_text=E.emit(E.Envelope(s="partial", conf=0.9, next=routing.worker_id,
                                                        intent=ir["intent"], tokens_used="150 / 400",
                                                        verify="FAIL(pending)",
                                                        delta=["- mut: src/coupon.py#/stack set max(0,price-sum)"],
                                                        note="规则改为不低于 0，待跑测试。")))
        first = w.verify("tests/test_coupon.py")
        ledger.record_test(conn, "tests/test_coupon.py", first[0], informative=False)
        log(f"[4b] 基线 verify {first[0]} | {first[1]}")

        act = w.act("src/coupon.py", FIXED, dry_run=False)
        log(f"[4c] act applied={act['applied']} {act['stat']} hash={act.get('hash')}")
        verdict, detail = w.verify("tests/test_coupon.py")
        ledger.record_test(conn, "tests/test_coupon.py", verdict, informative=(first[0] != verdict))
        log(f"[4d] verify {verdict} | {detail}")

    # 5. 断言账本：hash 绑定，重跑不再需要
    root_ws = WS
    cid = C.append(conn, "叠加后不低于 0，且 UI 层不再持有规则", kind="behavior",
                   ev=C.Evidence("test", ["src/coupon.py"], node="tests/test_coupon.py"),
                   root=root_ws, ttl_steps=8, status=C.BACKED if verdict.startswith("PASS") else None)
    sweeper = C.sweep(conn, root_ws)
    log(f"[5] claims {cid} status={C.count(conn, C.BACKED)} BACKED / "
        f"{C.count(conn, C.STALE)} STALE | sweep={sweeper or 'clean'} "
        f"| 重跑需求={C.needs_rerun(conn, cid)}")

    # 6. 信封（META 定长 + NOTE 封顶），并回读 META 前缀
    # 信封必须说真话：早先这里手写「测试全绿」，而 verify 是 FAIL(E1) —— 假信封比没有信封更坏，
    # 它会让下一跳的接手者基于假前提开工。
    if model:
        _note = (f"执行体 {verdict}，{len(res.turns)} 轮，"
                 f"卡在 {res.aborted or '正常收敛'}。" if res.aborted else
                 f"执行体 {verdict}，{len(res.turns)} 轮收敛。")
        _delta = [f"- verify: {verdict}"]
    else:
        _note = "确定性补丁路径：规则改为不低于 0，待跑测试。"
        _delta = ["- mut: src/coupon.py#/stack set max(0, price-sum)"]
    env = E.Envelope(s="ok" if verdict.startswith("PASS") else "partial", conf=0.98,
                     next="ME", intent=ir["intent"], tokens_used="312 / 400",
                     verify=verdict, artifacts=[f"hash:{act.get('hash')}"],
                     delta=_delta, note=_note[:118])
    env = E.hard_clip(env, "deepseek_v4_1_flash")
    text = E.emit(env)
    E.check(text)
    back = E.parse(text)
    prefix = E.meta_prefix(text)
    log(f"[6] envelope {len(text.encode())}B meta_keys={list(prefix)} "
        f"drift={E.drift(back, mandate)}")
    log("    " + text.replace("\n", "\n    ").rstrip())

    # 7. Watchdog（纯代码）：判 drift 不判 crash
    st = R.RunState(meta=prefix, mandate=mandate, empty_streak=0,
                    verify_fail_code="E1", verify_fail_streak=0,
                    accept_passed=verdict.startswith("PASS"))
    acts = R.watchdog(st)
    log(f"[7] watchdog {acts or 'clean'}")

    # 8. PROGRESS.md：覆盖写，≤3KB
    prog = P.Progress(pid="checkout-refactor", ts="step-run", goal="把优惠券叠加规则从 UI 层下沉到 domain 层")
    prog.now = "c_001 迁移 Coupon [step 3/6] budget 312/400"
    prog.add_next("c_002", "cart_test 全绿 + 无 UI 层 import Coupon")
    prog.cut = ["动画过渡", "老版本兼容", "i18n"]
    prog.block = "无"
    P.from_claims(conn, prog, root_ws)
    sha = P.write(ROOT / ".agent" / "PROGRESS.md", prog)
    body = (ROOT / ".agent" / "PROGRESS.md").read_text(encoding="utf-8")
    log(f"[8] PROGRESS {len(body.encode())}B sha={sha} takeover_ok={P.takeover_ok(body)}")

    # 9. 自审七问（只读三文件 + diff --stat）
    v = audit.self_audit(body, conn, act["stat"], mandate=mandate)
    log(f"[9] {v.line()}")

    # 10. 出声资格 + 三行摘要
    meta = {"s": env.s, "risk": mandate["risk"], "verify": env.verify,
            "tokens_used": env.tokens_used, "accept_passed": env.verify_pass}
    ring = notify.should_ring_me(meta)
    ledger.record_run(conn, intent=ir["intent"], mandate_id=mandate["id"],
                      tokens_in=900, tokens_out=env.tokens[0], hit_rate=0.94,
                      verify=env.verify, drift=False, note=env.note, slot="v_project",
                      model="deepseek_v4_1_flash")
    page = notify.render_html(conn, ROOT / "inbox.html")
    log(f"[10] should_ring_me={ring} | html={page.name}")
    log("---")
    log(ledger.summary_line(conn))
    log(ledger.cognitive_line(conn))
    log(notify.three_line_summary(conn))
    conn.close()
    return 0


def demo() -> int:
    """离线全链路演示（不联网、无密钥）。原 router._demo() 的入口搬到这里。

    为什么搬：router 是 L1（路由决策），pipeline 是 L5（入口）。
    L1 反过来调 L5 会让「改 L5 波及 L1」，也让 router 单测被迫拉起整条链路。
    """
    print("=== 1) 路由决策（不执行）===")
    import router as R
    import store
    conn = store.connect(":memory:")
    r = R.Router(conn)
    d = r.dispatch(R.Event(thread_id="demo", path="src/demo.py", intent="mutate"))
    print(f"verdict={d.verdict} reason={d.reason or '-'}")
    conn.close()
    print("\n=== 2) 全链路 ===")
    return run_once()


if __name__ == "__main__":
    if "--demo" in sys.argv:
        sys.exit(demo())
    _model = None
    for _a in sys.argv[1:]:
        if _a.startswith("--model"):
            _model = _a.split("=", 1)[1] if "=" in _a else "deepseek-flash"
    sys.exit(run_once(model=_model))
