"""fmt_placement.py —— 先修装置：信封模板放哪，模型才稳定吐三区。

L2 里 detail=False 的 5 次有 2 次是 E_UNPARSABLE —— 与锚点无关的噪声，会把 L3 的信号稀释掉。
这里只测格式，不测内容：同一任务跑 10 次，三种模板位置，比 E_UNPARSABLE 发生率。

  A 末尾（现状）          user 最后拼 ENV_HINT
  B 任务后 / obs 前        信封要求紧跟任务正文
  C 末尾 + 首行硬指令      在 user 最前面加一行「输出必须以 === META === 开头」
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile

import ab
import envelope as E
import runner
import ladder_l2 as L2

ROOT = pathlib.Path(__file__).resolve().parent
TEMPLATE = E.ENV_SPEC["literal_template"].rstrip()
HINT = "\n\n完成后按下面模板给一份三区信封，代码块放在 NOTE 之后：\n" + TEMPLATE + "\n\nNOTE 不超过 120 字。"
HARD = "# 输出格式\n每一轮回复必须以 `=== META ===` 开头，按下面模板给三区；代码块放在 NOTE 之后。\n" + TEMPLATE + "\n\n"
REPEATS = 10


def build(cond: str, task: str) -> tuple[str, str]:
    """返回 (system 前缀, user 前缀/后缀) 的拼法，由调用方套用。"""
    if cond == "A_末尾":
        return "", ("suffix", HINT)
    if cond == "B_任务后":
        return "", ("inline", "\n\n" + HINT.strip() + "\n")
    return HARD, ("suffix", HINT)


def once(cond: str, i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src" / "coupon.py").write_text(L2.BASE, encoding="utf-8")
    (d / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n",
        encoding="utf-8")
    (d / "tests" / "test_coupon.py").write_text(L2.SPEC["test"], encoding="utf-8")
    mandate = {"id": f"fmt-{i}", "issuer": "p", "risk": "L1",
               "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 4, "wall_sec": 300}, "ttl_sec": 600}
    ir = {"intent": "modify", "mandate": mandate, "scope": {"paths": ["src/coupon.py"]},
          "accept": ["x"]}
    sys_prefix, (where, payload) = build(cond, L2.TASK)

    def call(s, u, m):
        sys_s = (sys_prefix + s) if sys_prefix else s
        user = (u + payload) if where == "suffix" else (u.split("mandate=")[0] + payload + "mandate=" + u.split("mandate=", 1)[1])
        return {"text": ab._call(sys_s, user, m, "deepseek-flash")["text"]}

    res = runner.drive(root=d, task=L2.TASK, ir=ir, mandate=mandate, slot="v_lean",
                       call=call, test_path="tests/test_coupon.py", max_turns=4)
    kinds = [t.kind for t in res.turns]
    shutil.rmtree(d)
    return {"cond": cond, "run": i, "verify": res.verify, "turns": kinds,
            "fmt_err": kinds.count("fmt_error"), "unparsable": res.verify.startswith("FAIL(E_UNPARSABLE)")}


def main() -> int:
    rows = []
    for cond in ("A_末尾", "B_任务后", "C_末尾+硬指令"):
        for i in range(1, REPEATS + 1):
            r = once(cond, i)
            rows.append(r)
            print(f"{cond:14s} #{i:2d} {r['verify'][:26]:26s} fmt_err={r['fmt_err']} {r['turns']}", flush=True)
    print("\n── 格式错误率 ──")
    for cond in ("A_末尾", "B_任务后", "C_末尾+硬指令"):
        sel = [r for r in rows if r["cond"] == cond]
        bad = sum(r["unparsable"] for r in sel)
        ferr = sum(r["fmt_err"] for r in sel)
        print(f"  {cond:14s} E_UNPARSABLE {bad}/{len(sel)}  fmt_error 轮次 {ferr}")
    (ROOT / "results" / "fmt_placement.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
