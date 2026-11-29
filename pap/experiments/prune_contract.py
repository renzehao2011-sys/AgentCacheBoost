"""prune_contract.py —— 约定保留 vs 全量，全任务对照。

0.9 的教训：剪枝伤的往往不是代码，是「单位 / 取整 / 顺序 / 边界」这几句约定。
所以这版对照只问一件事：只留约定句（L3，省 26%）能不能追平全量（L0）。

每格 6 任务 × 5 次 —— 3 次不够：T1 上同一输入的三次 reasoning 实测 {949,1245,1212} 与 {5000,1838,4454}
两轮差了三倍，样本量不到 5 只会测出噪声。
"""
from __future__ import annotations

import json
import pathlib
import statistics
import sys

import ab
import prune_baseline as PB

ROOT = pathlib.Path(__file__).resolve().parent
BUDGET = 5000
REPEATS = 5
MODEL = "deepseek-flash"


def run(level: str, body: str) -> list[dict]:
    rows = []
    for spec in ab.TASKS:
        nl = ("修改 src/coupon.py 的 stack(price, coupons)。" + spec["spec"] +
              "\n现有内容：\n```python\n" + body + "```\n给出完整新内容。")
        for i in range(1, REPEATS + 1):
            r = ab._call("你输出代码，不解释。", nl, BUDGET, MODEL)
            code = ab._extract_code(r["text"])
            ok, _ = ab._apply_and_test(spec, code) if code else (False, "")
            rows.append({"level": level, "task": spec["id"], "run": i,
                         "out": r["out"], "pass": ok})
            print(f"{level:10s} {spec['id']:12s} #{i} out={r['out']:4d} pass={'y' if ok else 'n'}",
                  flush=True)
    return rows


def main() -> int:
    variants = {"L0_全量": PB.BASELINE, "L3_留约定": PB.strip_to_contracts(PB.BASELINE)}
    rows = []
    for k, v in variants.items():
        rows += run(k, v)
    print("\n── 全量 vs 约定保留（6 任务×5 次）──")
    print(f"{'档位':10s} {'字节':>5} {'PASS':>7} {'out中位':>8} {'out均值':>8} {'打满5000':>8}")
    stat = {}
    for k, v in variants.items():
        sel = [r for r in rows if r["level"] == k]
        p = sum(x["pass"] for x in sel)
        om = statistics.median(x["out"] for x in sel)
        oa = statistics.mean(x["out"] for x in sel)
        full = sum(1 for x in sel if x["out"] >= 5000)
        stat[k] = {"bytes": len(v), "pass": p, "n": len(sel), "med": om, "mean": oa, "full": full}
        print(f"{k:10s} {len(v):5d} {p:3d}/{len(sel)} {om:8.0f} {oa:8.0f} {full:5d}/{len(sel)}")
    a, b = stat["L0_全量"], stat["L3_留约定"]
    print("\n── 判据 ──")
    save = (a["bytes"] - b["bytes"]) / a["bytes"] * 100
    print(f"  省上下文 {save:.0f}%（{a['bytes']} → {b['bytes']} B）")
    print(f"  PASS {a['pass']}/{a['n']} → {b['pass']}/{b['n']}")
    print(f"  打满 5000 的样本：{a['full']} → {b['full']}")
    if b["pass"] >= a["pass"] - 1:
        print(f"  ⇒ 只留约定（省 {save:.0f}%）追平全量，剪枝方案成立。")
    else:
        print("  ⇒ 掉超过 1 条，约定句不够，别剪。")
    (ROOT / "results" / "prune_contract.json").write_text(
        json.dumps({"model": MODEL, "stat": stat, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
