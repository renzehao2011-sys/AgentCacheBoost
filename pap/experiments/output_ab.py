"""output_ab.py —— 输出优化到底省不省 token。

PLAN.md Sprint 1 第一项。此前 envelope 有机制无数字：
三区、META 定长、NOTE 120 封顶都实现了，但「比起裸输出，它真的少吐 token 吗」从没测过。

两组，同一批 coupon 6 任务 × 5 次，只差一件事：

  A 裸输出：system 一句话，user 给任务，模型直接给代码
  B 三区信封：same system，user 末尾附信封模板，要求代码放 NOTE 之后

注意 B 的信封模板放在 **user 侧**，不进 system —— 0.1 的结论是 system 里塞 ENVELOPE 会把产出压到 0/3。
即便如此 B 也可能压产出，所以同时记 PASS，让数据自己说话。

判据（PLAN 已定）：若 B 的 tokens_out 中位数不低于 A，「NOTE 封顶省输出」这条结论作废。
"""
from __future__ import annotations

import json
import pathlib
import statistics
import sys

import ab
import build_system as bs
import envelope as E
import granularity as G

ROOT = pathlib.Path(__file__).resolve().parent
BUDGET = 5000
REPEATS = 5
MODEL = "deepseek-flash"
SYSTEM = "你输出代码，不解释。"

ENV_HINT = """

完成后按下面模板给一份三区信封，代码块放在 NOTE 之后：
""" + E.ENV_SPEC["literal_template"].rstrip() + """

NOTE 不超过 120 字。"""


def run(cond: str) -> list[dict]:
    rows = []
    for spec in ab.TASKS:
        nl = ("修改 src/coupon.py 的 stack(price, coupons)。" + spec["spec"] +
              "\n给出 src/coupon.py 的完整新内容。")
        user = nl if cond == "A" else nl + ENV_HINT
        for i in range(1, REPEATS + 1):
            r = ab._call(SYSTEM, user, BUDGET, MODEL)
            code = ab._extract_code(r["text"])
            ok, why = ab._apply_and_test(spec, code) if code else (False, "empty")
            note = ""
            try:
                note = E.parse_for_model(r["text"], MODEL).note
            except Exception:
                note = ""
            row = {"cond": cond, "task": spec["id"], "run": i,
                   "tokens_out": r["out"], "chars": len(r["text"]),
                   "note_chars": len(note), "code": bool(code), "pass": ok}
            rows.append(row)
            print(f"{cond} {spec['id']:12s} #{i} out={r['out']:4d} chars={len(r['text']):4d} "
                  f"note={len(note):3d} code={'y' if code else 'n'} pass={'y' if ok else 'n'}",
                  flush=True)
    return rows


def main() -> int:
    rows = run("A") + run("B")
    print("\n── 输出量对照（coupon 6×5）──")
    print(f"{'条件':4s} {'tokens_out 中位':>14} {'字数中位':>8} {'NOTE 中位':>9} "
          f"{'出码':>5} {'PASS':>5}")
    stat = {}
    for cond in ("A", "B"):
        sel = [r for r in rows if r["cond"] == cond]
        out_med = statistics.median(x["tokens_out"] for x in sel)
        ch_med = statistics.median(x["chars"] for x in sel)
        note_med = statistics.median(x["note_chars"] for x in sel)
        stat[cond] = {"out": out_med, "chars": ch_med, "note": note_med,
                      "code": sum(x["code"] for x in sel),
                      "pass": sum(x["pass"] for x in sel), "n": len(sel)}
        print(f"{cond:4s} {out_med:14.0f} {ch_med:8.0f} {note_med:9.0f} "
              f"{stat[cond]['code']:3d}/{len(sel)} {stat[cond]['pass']:3d}/{len(sel)}")
    a, b = stat["A"], stat["B"]
    print("\n── 判据 ──")
    saved = (a["out"] - b["out"]) / a["out"] * 100 if a["out"] else 0
    print(f"  tokens_out 中位：A={a['out']:.0f} → B={b['out']:.0f}（{saved:+.1f}%）")
    print(f"  PASS：A={a['pass']}/{a['n']} → B={b['pass']}/{b['n']}")
    if b["out"] >= a["out"]:
        print("  ⇒ 「NOTE 封顶省输出」不成立，写进 README 作废。")
    elif b["pass"] < a["pass"]:
        print(f"  ⇒ 省了 {saved:.1f}% 输出，但 PASS 掉了 {a['pass'] - b['pass']} 条 —— 省的是白省的。")
    else:
        print(f"  ⇒ 省 {saved:.1f}% 输出且 PASS 不降，输出优化成立。")
    (ROOT / "results" / "output_ab.json").write_text(
        json.dumps({"model": MODEL, "stat": stat, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
