"""ablation.py —— 2×2 消融：是 system 还是 user 压掉了产出。

已知两个端点（同一批任务、同一模型、装置已修）：
  裸 system + 裸 user      → 15/15 全过
  完整 v_simple + build_user → 0/3（模型只输出空信封）

中间那一步没测过，所以只能笼统说「信封压掉产出」。这个实验把它拆开：

  S0 裸 system：一句话「你输出代码，不解释」
  S1 协议 system：v_simple 全文（CONTROL LAW + ENVELOPE 模板 + 禁 tool_call + TOOLS）
  U0 裸 user：任务那一段
  U1 结构化 user：build_user（# TASK + mandate + accept）

四格里只有一格是已知的，其余三格决定该删哪一半。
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
import compiler
import step_run as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000
REPEATS = 2

BARE_SYSTEM = "你输出代码，不解释。"


def _cells():
    proto_system = bs.build_system("v_simple").decode("utf-8")
    return [
        ("S0U0 裸+裸", BARE_SYSTEM, lambda spec: spec["task"]),
        ("S0U1 裸 system+结构化 user", BARE_SYSTEM, _struct_user),
        ("S1U0 协议 system+裸 user", proto_system, lambda spec: spec["task"]),
        ("S1U1 协议 system+结构化 user", proto_system, _struct_user),
    ]


def _struct_user(spec: dict) -> str:
    ir = compiler.compile_intent(spec["task"], budget={"tokens_out": 1200, "steps": 3})
    return bs.build_user({**ir, "accept": [f"test:test_{spec['file']} PASS", "exit_code == 0"]})


def main() -> int:
    rows = []
    print(f"{'组合':30s} {'任务':10s} {'出码':>4} {'PASS':>4}")
    for name, system, mk_user in _cells():
        for spec in S.SPECS:
            for i in range(REPEATS):
                r = ab._call(system, mk_user(spec), BUDGET, "deepseek-flash")
                code = ab._extract_code(r["text"])
                ok, why = ab._apply_and_test(spec, code) if code else (False, "无可应用代码")
                rows.append({"cell": name, "task": spec["file"], "run": i,
                             "code": bool(code), "pass": ok, "why": why[:40],
                             "out": r["out"], "chars": len(r["text"])})
                print(f"{name:30s} {spec['file']:10s} {'y' if code else 'n':>4} "
                      f"{'y' if ok else 'n':>4}", flush=True)
    print("\n── 汇总（每格 3 任务 × 2 次 = 6）──")
    for name, _s, _u in _cells():
        sel = [x for x in rows if x["cell"] == name]
        print(f"  {name:30s} 出码 {sum(x['code'] for x in sel)}/{len(sel)} "
              f"PASS {sum(x['pass'] for x in sel)}/{len(sel)}")

    def rate(cell):
        sel = [x for x in rows if x["cell"] == cell]
        return sum(x["pass"] for x in sel) / max(1, len(sel))

    s0u0, s0u1, s1u0, s1u1 = (rate("S0U0 裸+裸"), rate("S0U1 裸 system+结构化 user"),
                               rate("S1U0 协议 system+裸 user"), rate("S1U1 协议 system+结构化 user"))
    print("\n── 归因 ──")
    print(f"  system 的影响（U 固定裸）：  {s0u0:.2f} → {s1u0:.2f}")
    print(f"  system 的影响（U 固定结构化）：{s0u1:.2f} → {s1u1:.2f}")
    print(f"  user 的影响（S 固定裸）：    {s0u0:.2f} → {s0u1:.2f}")
    print(f"  user 的影响（S 固定协议）：  {s1u0:.2f} → {s1u1:.2f}")
    worst = min(s0u0, s0u1, s1u0, s1u1)
    if s1u0 <= worst and s0u1 > worst:
        print("  → 主因在 system（协议 system 一进来就掉），user 结构不是。")
    elif s0u1 <= worst and s1u0 > worst:
        print("  → 主因在 user（mandate/accept 结构一进来就掉），system 不是。")
    elif s1u0 <= worst and s0u1 <= worst:
        print("  → 两边各自都能单独压掉产出，删任何一半都不够。")
    else:
        print("  → 四格都不掉，与已知端点矛盾，先查装置。")

    (ROOT / "ablation.json").write_text(
        json.dumps({"model": "deepseek-flash", "budget": BUDGET,
                    "repeats": REPEATS, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
