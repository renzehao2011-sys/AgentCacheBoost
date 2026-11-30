"""repeat.py —— 双指标：首次通过率 p1 与 K=3 通过率 P3。

为什么换尺子：实测同输入连调 3 次输出结构都不同，temperature=0 与 1.0 无差别
（provider 端不接受温度控制）。同一任务三次测量得 0.8 / 0.0 / 0.4，p 本身在漂移。
单次跑的百分比是噪声，"稳过/稳挂"这类分类用 5 次采样根本分辨不出来（0/5 在 p=0.4 下概率 7.8%）。

两个指标分开报，因为它们回答两个不同问题：
    p1 = 通过次数 / 总次数            —— 首次体验（用户愿不愿意用）
    P3 = 成功组数 / 总组数            —— 系统能力（重试 3 次能不能过）
    每组 3 次连跑，组内至少 1 次过即算成功。

**P3 必须实测，不能用 1-(1-p)^3 从 p1 换算** —— 那个公式假设 p 是常数，而 p 在漂移。

成本：默认 21 次/条（7 组），20 条约 420 次调用 ≈ 8.5 小时。
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile
import time
from collections import Counter  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parent
PROJ = ROOT.parent
sys.path.insert(0, str(PROJ))

import build_system as bs
import compiler
import llm
import runner

CASES = ROOT / "cases"
MODEL = "deepseek-flash"
RUNS = int(__import__("os").environ.get("REPEAT_RUNS", "21"))   # 7 组 × 3
GROUP = 3                                                      # P3 的分组大小
HINT = ("\n\n# 输出格式（必须遵守）\n每一轮回复必须以 `=== META ===` 开头，"
        "按三区给：META / DELTA / NOTE；代码块放在 NOTE 之后。\n"
        "# 改源码的写法\nDELTA 写 `- mut: <路径>#/函数名`，代码块只放那一个函数的完整源码。\n"
        "# 只改 docstring 时：写 `- mut: <路径>#/函数名.__doc__`，代码块里只放 docstring 字符串，不要 def。\n"
        "# 路径\n路径必须逐字照抄任务里给出的那个，不要自己拼。\n")


def once(case: dict) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    try:
        for rel, body in case["base"].items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        (d / "tests").mkdir(exist_ok=True)
        (d / "tests/test_case.py").write_text(case["test"], encoding="utf-8")
        (d / "conftest.py").write_text(
            "import sys, pathlib\n"
            "sys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n"
            "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n", encoding="utf-8")
        ir = compiler.compile_intent(case["task"])
        mandate = dict(ir["mandate"]); mandate["intent"] = ir["intent"]
        res = runner.drive(root=d, task=case["task"], ir=ir, mandate=mandate, slot="v_project",
                           call=lambda s, u, m: {"text": llm.call(MODEL, s.encode(), u + HINT, m)["text"]},
                           test_path="tests/test_case.py", model=MODEL, max_turns=runner.guard_budget(task), dry_run=False)
        return {"pass": res.verify.startswith("PASS"), "verify": res.verify,
                "turns": [t.kind for t in res.turns], "aborted": res.aborted,
                "ts": time.strftime("%H:%M")}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main() -> int:
    files = sorted(CASES.glob("*.json"))
    limit = int(__import__("os").environ.get("REPEAT_LIMIT", "0"))
    if limit:
        files = files[:limit]
        print(f"REPEAT_LIMIT={limit}：只跑前 {len(files)} 条", flush=True)
    total = len(files) * RUNS
    done = 0
    rows = []

    # 断点续跑：每完成一条就写 partial，重跑时跳过已完成的。
    # 没有这个，一次网络抖动或手机进程被杀就得从头再来 1.5 小时。
    PARTIAL = ROOT / "repeat_partial.json"
    finished: dict[str, dict] = {}
    if PARTIAL.exists():
        try:
            finished = {r["id"]: r for r in json.loads(PARTIAL.read_text(encoding="utf-8"))}
        except Exception:                              # noqa: BLE001 坏文件就当没有
            finished = {}
    if finished:
        print(f"检测到已完成 {len(finished)} 条，跳过它们", flush=True)

    for f in files:
        case = json.loads(f.read_text(encoding="utf-8"))
        if case["id"] in finished:
            rows.append(finished[case["id"]])
            done += RUNS
            continue
        runs = []
        for i in range(RUNS):
            try:
                r = once(case)
            except Exception as exc:                      # noqa: BLE001 单次异常不中断整批
                r = {"pass": False, "verify": f"ERROR({type(exc).__name__})", "turns": [], "aborted": ""}
            runs.append(r)
            done += 1
            print(f"[{done}/{total}] {case['id']:20s} {r['verify'][:20]:20s} "
                  f"p1={sum(x['pass'] for x in runs)}/{i+1}", flush=True)
        p1 = sum(1 for r in runs if r["pass"]) / len(runs)
        groups = [runs[i:i + GROUP] for i in range(0, len(runs), GROUP)
                  if len(runs[i:i + GROUP]) == GROUP]
        p3 = sum(1 for g in groups if any(x["pass"] for x in g)) / len(groups) if groups else 0.0
        row = {"id": case["id"], "level": case["level"], "source": case["source"],
               "n": len(runs), "groups": len(groups),
               "p1": round(p1, 2), "p3": round(p3, 2),
               "window": f"{runs[0].get('ts','?')}–{runs[-1].get('ts','?')}",
               "runs": runs}
        rows.append(row)
        finished[case["id"]] = row
        PARTIAL.write_text(json.dumps(list(finished.values()), ensure_ascii=False, indent=2),
                           encoding="utf-8")

    # 不再输出「稳过/边缘/稳挂」——5 次采样分不出这三类，词本身在误导。
    # 直接报两个指标 + 时间窗，让读者自己判断。
    print("\n── 双指标 ──")
    print(f"{'级别':6s} {'条数':>4} {'平均 p1':>8} {'平均 P3':>8}")
    for lv in ("L1", "L2", "L3", None):
        sel = [r for r in rows if (r["level"] == lv if lv else True)]
        if not sel:
            continue
        a1 = sum(r["p1"] for r in sel) / len(sel)
        a3 = sum(r["p3"] for r in sel) / len(sel)
        print(f"{lv or '合计':6s} {len(sel):4d} {a1:8.2f} {a3:8.2f}")

    print(f"\n── 逐条（n={RUNS}，每组 {GROUP} 次）──")
    print(f"{'id':22s} {'p1':>6} {'P3':>6}  时间窗")
    for r in sorted(rows, key=lambda x: x["p1"]):
        print(f"{r['id']:22s} {r['p1']:6.2f} {r['p3']:6.2f}  {r['window']}")

    print(f"\n── 首次通过率高但重试没改善（模型偶发一次过，不稳）──")
    for r in rows:
        if r["p1"] >= 0.4 and r["p3"] < 0.6:
            print(f"  {r['id']:20s} p1={r['p1']:.2f} P3={r['p3']:.2f}")

    (ROOT / "repeat.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    m1 = sum(r["p1"] for r in rows) / len(rows)
    m3 = sum(r["p3"] for r in rows) / len(rows)
    print(f"\n平均 p1={m1:.2f}  P3={m3:.2f}（{len(rows)} 条 × {RUNS} 次 = {total} 次调用）")
    print(f"时间窗：{rows[0]['window']} 起 —— 跨窗口不可比，报数必须带它")
    return 0


if __name__ == "__main__":
    sys.exit(main())
