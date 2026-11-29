"""analyze_edge.py —— 判读 repeat.json：边缘条目卡在哪。

重复采样只回答「稳不稳」，不回答「为什么」。这个脚本对边缘/稳挂条目做三件事：
  1 数摩擦（unsupported/denied/no_target/bad_source/fmt_error 占全部轮次的比例）
  2 看失败轮号分布（是不是总在同一轮失败）
  3 给出机制/能力/任务 的初步归类

判据（沿用 3c 的结论）：
    摩擦 > 30%  → 机制（提示/工具不支持），可修
    摩擦 ≈ 0   → 能力或任务，要看参考实现是否可解
"""
from __future__ import annotations

import json
import pathlib
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
FRICTION = ("unsupported", "denied", "no_target", "bad_source", "fmt_error")


def main() -> int:
    p = ROOT / "golden/repeat.json"
    if not p.exists():
        print("还没有 repeat.json，先跑 golden/repeat.py")
        return 1
    rows = json.loads(p.read_text(encoding="utf-8"))
    edge = [r for r in rows if r["verdict"] == "边缘"]
    stuck = [r for r in rows if r["verdict"] == "稳挂"]
    if not edge and not stuck:
        print("没有边缘或稳挂条目 —— 全部稳过，样本量可能不够（试试 REPEAT_RUNS=10）")
        return 0

    print(f"边缘 {len(edge)} 条、稳挂 {len(stuck)} 条\n")
    print(f"{'id':20s} {'p':>4}  摩擦率  失败轮号分布            初判")
    for r in edge + stuck:
        runs = r["runs"]
        allk = [k for x in runs for k in x["turns"]]
        if not allk:
            continue
        fric = sum(1 for k in allk if k in FRICTION) / len(allk)
        pos = []
        for x in runs:
            if x["pass"]:
                continue
            for i, k in enumerate(x["turns"], 1):
                if k in FRICTION:
                    pos.append(i)
        posc = Counter(pos)
        posdesc = ",".join(f"{k}轮x{v}" for k, v in sorted(posc.items())[:4]) or "-"
        if fric > 0.30:
            guess = "机制（可修）"
        elif not any(k in FRICTION for k in allk):
            guess = "能力或任务"
        else:
            guess = "混合"
        print(f"{r['id']:20s} {r['p']:4.1f}  {fric:5.0%}  {posdesc:22s} {guess}")

    print("\n下次动手的顺序：机制类先修（便宜且确定），能力类先验可解性（F1 手法），任务类改描述。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
