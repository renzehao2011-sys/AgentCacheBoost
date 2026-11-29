"""attribution.py —— 0/3 到底死在哪一环。先定位，再决定要不要砍 B 层。

三组对照，全部单跳、都不带 envelope（不要求三区/META/NOTE/禁 tool_call），
唯一变量是「上下文结构」：

  G1 裸任务：一句话 + spec，没有预算概念、没有工具概念
  G2 G1 + 任务首尾锚定 + 预算回显（tokens_used: n/N）
  G3 G2 + 三个工具的能力说明（不要求调用）

判据是执行体跑真 pytest，不信自报。同一批 3 个任务、同一模型、同预算。

读法：
  G1 ≈ G2 ≈ G3 ≈ 0    → 模型/任务难度问题，B 层可以真降级
  G2 明显好于 G1       → 死因是上下文卫生（任务被挤出上下文），该砍的是上下文不是协议
  G3 明显好于 G2       → 死因是动作通道缺位，该保留工具通道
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
import step_run as S

ROOT = pathlib.Path(__file__).resolve().parent.parent
BUDGET = 5000


def g1(spec: dict) -> tuple[str, str]:
    system = "你输出代码，不解释。"
    user = f"实现这个 Python 文件，只输出一个 ```python 代码块：\n{spec['task']}"
    return system, user


def g2(spec: dict) -> tuple[str, str]:
    system = "你输出代码，不解释。"
    anchor = spec["task"].split("：")[-1].strip("。 ")
    user = (f"{spec['task']}\n\n"
            f"（任务重申，防止被上下文挤掉）目标：{anchor}\n"
            f"预算：本轮 tokens_used 0 / {BUDGET}，写满即止，不要复述任务。\n"
            f"交付：src/{spec['file']} 的完整内容，一个 ```python 代码块。")
    return system, user


def g3(spec: dict) -> tuple[str, str]:
    system, user = g2(spec)
    system += ("\n本机执行体具备三个能力，你不用直接调用，但它们决定你的输出会被怎么处理："
               "observe(target) 读取现状；act(target, content) 用你的完整文件内容覆盖写入；"
               "verify(test) 跑 pytest 判定。")
    return system, user


GROUPS = [("G1 裸任务", g1), ("G2 锚定+预算", g2), ("G3 锚定+预算+工具说明", g3)]


def main() -> int:
    ws_bak = S.WS
    S.WS = ROOT / "attr_ws"
    S.bootstrap()
    rows = []
    print(f"{'组':22s} {'任务':12s} {'出码':>4} {'PASS':>4} {'in':>5} {'out':>5} {'推理':>5}  原因")
    for name, mk in GROUPS:
        for spec in S.SPECS:
            system, user = mk(spec)
            r = ab._call(system, user, BUDGET, "deepseek-flash")
            code = ab._extract_code(r["text"])
            ok, why = ab._apply_and_test(spec, code) if code else (False, "无可应用代码")
            rows.append({"group": name, "task": spec["file"], "code": bool(code),
                         "pass": ok, "in": r["in"], "out": r["out"],
                         "reasoning": r["reasoning"], "why": why,
                         "finish": r["finish"], "chars": len(r["text"])})
            print(f"{name:22s} {spec['file']:12s} {'y' if code else 'n':>4} "
                  f"{'y' if ok else 'n':>4} {r['in']:5d} {r['out']:5d} {r['reasoning']:5d}  {why[:40]}")
    print()
    for name, _ in GROUPS:
        sel = [x for x in rows if x["group"] == name]
        print(f"{name:22s} PASS {sum(x['pass'] for x in sel)}/{len(sel)} | "
              f"出码 {sum(x['code'] for x in sel)}/{len(sel)} | "
              f"截断 {sum(1 for x in sel if x['finish']=='length')}/{len(sel)}")
    (ROOT / "attribution.json").write_text(
        json.dumps({"model": "deepseek-flash", "budget": BUDGET, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    S.WS = ws_bak
    return 0


if __name__ == "__main__":
    sys.exit(main())
