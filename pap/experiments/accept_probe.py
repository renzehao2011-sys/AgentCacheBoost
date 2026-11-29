"""accept_probe.py —— 步骤 0：手动验证「键名写进 accept」能否复现 B 组。

不许先改 compiler.py。这里只是把键名清单手工追加到任务输入的用户侧，验证：
  漂移是否复现为 0、PASS 是否复现 B 组量级（25/30、15/15）、
  是否新增「键名正确但逻辑错」或「缺键被静默放过」的失败。

任务输入 = B 组（骨架 + 完整 docstring）+ 一段 ACCEPT 硬约束。
ACCEPT 只出现在任务文本里（user 侧），system 仍是 v_lean，一个字节没动。
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import json
import pathlib
import sys

import ab
import build_system as bs
import granularity as G
import step_run as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000
REPEATS = 5
MODEL = "deepseek-flash"

COUPON_ACCEPT = ("\n# ACCEPT（硬约束）\n"
                 "只允许这些键：type、value、min。type 的取值只允许 amount、pct、threshold、bogo。\n"
                 "出现其它键名或其它 type 取值即判不合格。")
NUM_ACCEPT = "\n# ACCEPT（硬约束）\n不要改函数名与参数名；函数体内只用给定变量。"


def coupon_task(spec: dict) -> str:
    return G.coupon_task(spec, "B") + COUPON_ACCEPT


def num_task(spec: dict) -> str:
    return G.num_task(spec, "B") + NUM_ACCEPT


def run(domain: str, cases: list[dict], mk) -> list[dict]:
    system = bs.build_system("v_lean").decode("utf-8")
    rows = []
    for spec in cases:
        for i in range(1, REPEATS + 1):
            r = ab._call(system, mk(spec), BUDGET, MODEL)
            code = ab._extract_code(r["text"])
            ok, why = ab._apply_and_test(spec, code) if code else (False, "empty")
            drift = G.detect_drift(code) if code else []
            row = {"domain": domain, "task": spec.get("id") or spec["file"], "run": i,
                   "code": bool(code), "pass": ok, "drift": drift,
                   "class": G.census(code, ok), "why": why[:40]}
            rows.append(row)
            print(f"{domain:7s} {row['task']:12s} #{i} code={'y' if row['code'] else 'n'} "
                  f"pass={'y' if ok else 'n'} {row['class']}"
                  + (f" drift={drift}" if drift else ""), flush=True)
    return rows


def main() -> int:
    rows = run("coupon", ab.TASKS, coupon_task)
    rows += run("numeric", S.SPECS, num_task)
    print("\n── Census（accept 硬约束，每格 5 次）──")
    for domain, n in (("coupon", len(ab.TASKS) * REPEATS), ("numeric", len(S.SPECS) * REPEATS)):
        sel = [r for r in rows if r["domain"] == domain]
        c = {k: sum(1 for r in sel if r["class"] == k) for k in ("字段漂移", "不出码", "其它")}
        print(f"  {domain:7s} PASS {sum(r['pass'] for r in sel)}/{n} | "
              f"漂移 {c['字段漂移']} | 不出码 {c['不出码']} | 其它 {c['其它']}")
    print("\n── 步骤 0 判据 ──")
    coup = [r for r in rows if r["domain"] == "coupon"]
    num = [r for r in rows if r["domain"] == "numeric"]
    drift = sum(1 for r in coup if r["class"] == "字段漂移")
    p_c, p_n = sum(r["pass"] for r in coup), sum(r["pass"] for r in num)
    ok_drift = drift == 0
    ok_c = p_c >= 25
    ok_n = p_n == 15
    print(f"  漂移为 0：{'是' if ok_drift else f'否（{drift}）'}")
    print(f"  coupon PASS ≈ 25/30：{p_c}/30 {'是' if ok_c else '否'}")
    print(f"  numeric PASS = 15/15：{p_n}/15 {'是' if ok_n else '否'}")
    print(f"  → 步骤 0 {'通过，可以进 compiler' if (ok_drift and ok_c and ok_n) else '未通过，停在这里'}")
    (ROOT / "accept_probe.json").write_text(
        json.dumps({"model": MODEL, "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
