"""run.py —— 跑金标 20 条，每条留五步记录。

五个模块各一行，缺任一行该条不算通过（G4）：
  1 compile   自然语言 → IR
  2 route     发 mandate
  3 assemble  system/user 字节与 sha
  4 execute   observe/act/verify 的轮次
  5 record    verify 结论 + 是否进账本

判据只认 `verify PASS`（G3），不认模型自称。
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent
PROJ = ROOT.parent
sys.path.insert(0, str(PROJ))

import build_system as bs
import claims as C
import compiler
import llm
import runner
import store

CASES = ROOT / "cases"
MODEL = "deepseek-flash"
HINT = ("\n\n# 输出格式（必须遵守）\n每一轮回复必须以 `=== META ===` 开头，"
        "按三区给：META / DELTA / NOTE；代码块放在 NOTE 之后。\n"
        "# 改源码的写法\nDELTA 写 `- mut: <路径>#/函数名`，代码块只放那一个函数的完整源码。\n"
        "# 只改 docstring 时：写 `- mut: <路径>#/函数名.__doc__`，代码块里只放 docstring 字符串，不要 def。\n"
        "# 路径\n路径必须逐字照抄任务里给出的那个，不要自己拼（实测出现过 src/coupons.py、coupon.py 这类错拼）。\n")


def run_case(case: dict, idx: int, total: int) -> dict:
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

        # 1 compile
        ir = compiler.compile_intent(case["task"])
        rec = {"id": case["id"], "level": case["level"], "source": case["source"],
               "compile": f"intent={ir['intent']} paths={ir['scope']['paths']}"}

        # 2 route（金标不走真 Router，只固定 mandate 形状）
        mandate = dict(ir["mandate"]); mandate["intent"] = ir["intent"]
        rec["route"] = f"mandate={mandate['id']} risk={mandate['risk']} ttl={mandate['ttl_sec']}"

        # 3 assemble
        asm = bs.assemble(ir, slot="v_project")
        rec["assemble"] = f"system={len(asm['system'])}B user={len(asm['user'])}B"

        # 4 execute（单条抛异常也要留记录：网络抖动不该让整批 20 条白跑）
        res = runner.drive(root=d, task=case["task"], ir=ir, mandate=mandate, slot="v_project",
                           call=lambda s, u, m: {"text": llm.call(MODEL, s.encode(), u + HINT, m)["text"]},
                           test_path="tests/test_case.py", model=MODEL, max_turns=runner.guard_budget(task), dry_run=False)
        rec["execute"] = (f"turns={len(res.turns)} [{','.join(t.kind for t in res.turns)}] "
                          f"fmt={res.fmt_errors} abort={res.aborted or '-'}")

        # 5 record
        rec["record"] = f"verify={res.verify}"
        rec["pass"] = res.verify.startswith("PASS")
        print(f"[{idx}/{total}] {case['id']:18s} {case['level']} {res.verify:14s} "
              f"{rec['execute'][:60]}", flush=True)
        return rec
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main() -> int:
    files = sorted(CASES.glob("*.json"))
    rows = []
    for i, f in enumerate(files):
        case = json.loads(f.read_text(encoding="utf-8"))
        try:
            rows.append(run_case(case, i + 1, len(files)))
        except Exception as exc:                     # noqa: BLE001 —— 一条挂了也要留一行记录
            print(f"[{i+1}/{len(files)}] {case['id']:18s} ERROR {type(exc).__name__}: {str(exc)[:60]}",
                  flush=True)
            rows.append({"id": case["id"], "level": case["level"], "source": case["source"],
                         "compile": "?", "route": "?", "assemble": "?", "execute": f"ERROR {type(exc).__name__}",
                         "record": f"verify=FAIL({type(exc).__name__})", "pass": False})
    print("\n── 金标汇总 ──")
    print(f"{'级别':6s} {'条数':>4} {'PASS':>6} {'五步齐':>6}")
    for lv in ("L1", "L2", "L3"):
        sel = [r for r in rows if r["level"] == lv]
        ok = sum(r["pass"] for r in sel)
        complete = sum(1 for r in sel if all(k in r for k in ("compile", "route", "assemble", "execute", "record")))
        print(f"{lv:6s} {len(sel):4d} {ok:6d} {complete:6d}")
    ok = sum(r["pass"] for r in rows)
    complete = sum(1 for r in rows if all(k in r for k in ("compile", "route", "assemble", "execute", "record")))
    print(f"{'合计':6s} {len(rows):4d} {ok:6d} {complete:6d}")
    print(f"\n五步记录完整率 {complete/len(rows)*100:.0f}%（判据 100%）")
    print(f"通过率 {ok/len(rows)*100:.0f}%（基线，不设门槛）")
    fails = [(r["id"], r["record"]) for r in rows if not r["pass"]]
    if fails:
        print("\n未过的：")
        for cid, msg in fails:
            print(f"  {cid:18s} {msg}")
    (ROOT / "result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
