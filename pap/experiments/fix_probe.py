"""fix_probe.py —— 从 system 里拿掉哪一段，产出能回来。

ablation.py 已定位：主因在 system（0/6），user 结构无损（6/6）。
这里把 system 逐段拿掉，找凶手，顺便验证修复方向。

  V0 全文（v_simple）                    —— 已知 0/6
  V1 去掉 # ENVELOPE 段（三区模板 + 禁 tool_call）
  V2 再去掉 # TOOLS 段
  V3 只留 # CONTROL LAW + slot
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
import step_run as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000


def cut(system: str, drop: tuple[str, ...]) -> str:
    lines, keep, skipping = system.splitlines(), [], False
    for ln in lines:
        if ln.startswith("# ") and ln[2:].split(":")[0].strip() in drop:
            skipping = True
            continue
        if skipping and ln.startswith("# "):
            skipping = False
        if not skipping:
            keep.append(ln)
    return "\n".join(keep)


def main() -> int:
    full = bs.build_system("v_simple").decode("utf-8")
    variants = [
        ("V0 全文", full),
        ("V1 去掉 ENVELOPE", cut(full, ("ENVELOPE",))),
        ("V2 去掉 ENVELOPE+TOOLS", cut(full, ("ENVELOPE", "TOOLS"))),
        ("V3 只留 CONTROL LAW+SLOT", cut(full, ("ENVELOPE", "TOOLS", "CONTEXT PACK"))),
    ]
    rows = []
    print(f"{'变体':26s} {'字节':>5} {'任务':10s} {'出码':>4} {'PASS':>4}")
    for name, system in variants:
        for spec in S.SPECS:
            r = ab._call(system, spec["task"], BUDGET, "deepseek-flash")
            code = ab._extract_code(r["text"])
            ok, why = ab._apply_and_test(spec, code) if code else (False, "无可开发代码")
            rows.append({"variant": name, "bytes": len(system.encode()),
                         "task": spec["file"], "code": bool(code), "pass": ok})
            print(f"{name:26s} {len(system.encode()):5d} {spec['file']:10s} "
                  f"{'y' if code else 'n':>4} {'y' if ok else 'n':>4}", flush=True)
    print("\n── 汇总 ──")
    for name, system in variants:
        sel = [x for x in rows if x["variant"] == name]
        print(f"  {name:26s} {len(system.encode()):5d}B  出码 {sum(x['code'] for x in sel)}/{len(sel)} "
              f"PASS {sum(x['pass'] for x in sel)}/{len(sel)}")
    (ROOT / "fix_probe.json").write_text(
        json.dumps({"rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
