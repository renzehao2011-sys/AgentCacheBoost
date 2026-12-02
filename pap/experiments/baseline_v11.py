#!/usr/bin/env python3
"""F0 基线：20 条金标 × N 次，断点续跑。

每跑完**一次**立即落盘（原子替换，中断不会写坏文件）。
重跑同一条命令即自动跳过已完成的部分 —— 不用记跑到哪了。

用法：
    python3 experiments/baseline_v11.py           # 默认 3 次/条
    python3 experiments/baseline_v11.py 5         # 5 次/条
    python3 experiments/baseline_v11.py 3 --redo g12_round_half_up   # 只重跑某条
"""
import json
import pathlib
import shutil
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import compiler  # noqa: E402
import llm       # noqa: E402
import runner    # noqa: E402

CASES = ROOT / "golden" / "cases"
OUT = pathlib.Path(__file__).resolve().parent / "out" / "baseline_v11.json"

HINT = (
    "\n\n# 输出格式（必须遵守）\n每一轮回复必须以 `=== META ===` 开头，"
    "按三区给：META / DELTA / NOTE；代码块放在 NOTE 之后。\n"
    "# 改源码的写法\nDELTA 写 `- mut: <路径>#/函数名`，代码块只放那一个函数的完整源码。\n"
    "# 只改 docstring 时：写 `- mut: <路径>#/函数名.__doc__`，代码块里只放 docstring 字符串，不要 def。\n"
    "# 路径\n路径必须逐字照抄任务里给出的那个，不要自己拼。\n"
)

KINDS_OF_INTEREST = ("observe", "observe_refused", "no_code", "bad_mut_form",
                     "bad_source_retry", "mutate", "mutate_doc", "empty", "fmt_error")


def load() -> dict:
    if OUT.exists():
        try:
            return json.loads(OUT.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"⚠ {OUT} 损坏，另存为 .bad 后重来")
            OUT.replace(OUT.with_suffix(".bad"))
    return {}


def save(data: dict) -> None:
    """原子写：先写 .tmp 再 replace，进程被杀也不会留下半个文件。"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(OUT)


def run_once(case: dict) -> dict:
    """跑一次，返回 {ok, turns, kinds, verify}。"""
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
            "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n",
            encoding="utf-8")
        ir = compiler.compile_intent(case["task"])
        mandate = dict(ir["mandate"])
        mandate["intent"] = ir["intent"]
        res = runner.drive(
            root=d, task=case["task"], ir=ir, mandate=mandate, slot="v_project",
            call=lambda s, u, m: {"text": llm.call("deepseek-flash", s.encode(), u + HINT, m)["text"]},
            test_path="tests/test_case.py", model="deepseek-flash",
            max_turns=runner.guard_budget(case["task"]), dry_run=False)
        kinds: dict[str, int] = {}
        for t in res.turns:
            if t.kind in KINDS_OF_INTEREST:
                kinds[t.kind] = kinds.get(t.kind, 0) + 1
        return {
            "ok": res.verify.startswith("PASS"),
            "verify": res.verify[:24],
            "turns": [t.kind for t in res.turns],
            "n_turns": len(res.turns),
            "kinds": kinds,
            "aborted": res.aborted,
        }
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main() -> int:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 3
    redo = None
    if "--redo" in sys.argv:
        redo = sys.argv[sys.argv.index("--redo") + 1]

    data = load()
    ids = sorted(p.stem for p in CASES.glob("*.json"))
    if redo:
        ids = [i for i in ids if i == redo]
        data.pop(redo, None)

    total_done = sum(len(v.get("runs", [])) for v in data.values())
    print(f"已有 {total_done} 次记录，目标 {len(ids)} 条 × {runs} 次\n")

    t0 = time.time()
    for cid in ids:
        cur = data.get(cid, {"runs": []})
        # 兼容旧结构：缺 runs 字段就当没跑过
        have = len(cur.get("runs", []))
        if have >= runs:
            print(f"  {cid:<28} 跳过（已有 {have}/{runs}）")
            continue
        case = json.loads((CASES / f"{cid}.json").read_text(encoding="utf-8"))
        for i in range(have, runs):
            t = time.time()
            try:
                r = run_once(case)
            except Exception as exc:                      # 单次失败不能拖垮整批
                r = {"ok": False, "verify": f"EXC:{type(exc).__name__}",
                     "turns": [], "n_turns": 0, "kinds": {}, "aborted": "EXC"}
            cur.setdefault("runs", []).append(r)
            cur["level"] = case.get("level", "?")
            data[cid] = cur
            save(data)                                    # ← 每跑完一次就落盘
            mark = "PASS" if r["ok"] else r["verify"][:12]
            print(f"  {cid:<28} {i+1}/{runs} {mark:<14} turns={r['n_turns']:<3} "
                  f"{time.time()-t:.0f}s", flush=True)

    # 汇总
    print(f"\n{'条':<28} {'通过':<8} {'平均轮':<8} 主要 kind")
    print("-" * 68)
    tot_ok = tot_n = 0
    for cid in sorted(data):
        v = data[cid]
        rs = v.get("runs", [])
        if not rs:
            continue
        ok = sum(1 for r in rs if r["ok"])
        avg = sum(r["n_turns"] for r in rs) / len(rs)
        agg: dict[str, int] = {}
        for r in rs:
            for k, c in r.get("kinds", {}).items():
                agg[k] = agg.get(k, 0) + c
        top = ", ".join(f"{k}×{c}" for k, c in sorted(agg.items(), key=lambda x: -x[1])[:3])
        tot_ok += ok
        tot_n += len(rs)
        print(f"{cid:<28} {ok}/{len(rs):<6} {avg:<8.1f} {top}")
    print("-" * 68)
    print(f"合计 {tot_ok}/{tot_n} = {tot_ok/tot_n*100:.0f}%（{time.time()-t0:.0f}s）")
    print(f"结果：{OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
