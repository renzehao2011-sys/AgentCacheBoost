"""d2_task_split.py —— D2：是任务歧义，还是机制问题。

同一 pipeline、同一模型、同一槽，跑两个任务各 5 次：
  demo   : demo_ws 的真实任务（0/2，要加 max(0)）
  L2     : ladder 里已验证 5/5 的任务（加 threshold 分支）

若 L2 能过而 demo 不能 ⇒ demo 任务描述有歧义，改描述（B4）。
若 L2 也挂 ⇒ 机制问题，停 3b 回去修。
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile

import sys as _s, pathlib as _p
_ROOT = _p.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _s.path:
    _s.path.insert(0, str(_ROOT))

import llm
import runner
import compiler
import build_system as bs
import ladder_l2 as L2

ROOT = pathlib.Path(__file__).resolve().parent
PROJ = ROOT.parent
RUNS = 5
TASKS = {
    "demo": {
        "text": ("把优惠券叠加规则从 UI 层下沉到 domain 层：修 src/coupon.py 使满减叠加后不低于 0，"
                 "验收 pytest tests/test_coupon.py 全绿；不许动其它文件。"),
        "base": (PROJ / "demo_ws/src/coupon.py").read_text(),
        "test": (PROJ / "demo_ws/tests/test_coupon.py").read_text(),
    },
    "L2": {
        "text": L2.TASK,
        "base": L2.BASE,
        "test": L2.SPEC["test"],
    },
}


def once(name: str, i: int) -> dict:
    spec = TASKS[name]
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src/coupon.py").write_text(spec["base"], encoding="utf-8")
    (d / "tests/test_coupon.py").write_text(spec["test"], encoding="utf-8")
    (d / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n"
        "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n", encoding="utf-8")
    ir = compiler.compile_intent(spec["text"])
    mandate = dict(ir["mandate"]); mandate["intent"] = ir["intent"]
    # 格式指令放 user 侧（system 不动的红线）。ladder 里这条加在 system 首行，
    # pipeline 只能用 user —— 这是 C2「动态内容不该进前缀」思路的另一面。
    hint = ("\n\n# 输出格式（必须遵守）\n每一轮回复必须以 `=== META ===` 开头，"
            "按三区给：META / DELTA / NOTE；代码块放在 NOTE 之后。\n"
            "# 改源码的写法\nDELTA 写 `- mut: src/coupon.py#/函数名`（只写路径和函数名，"
            "不要写 set {...}），代码块里只放这一个函数的完整源码。\n")
    res = runner.drive(root=d, task=spec["text"], ir=ir, mandate=mandate, slot="v_project",
                       call=lambda s, u, m: {"text": llm.call("deepseek-flash", s.encode(),
                                                              u + hint, m)["text"]},
                       test_path="tests/test_coupon.py", model="deepseek-flash",
                       max_turns=6, dry_run=False)
    kinds = [t.kind for t in res.turns]
    out = {"task": name, "run": i, "verify": res.verify, "turns": kinds,
           "fmt": res.fmt_errors, "aborted": res.aborted,
           "pass": res.verify.startswith("PASS")}
    shutil.rmtree(d)
    return out


def main() -> int:
    rows = []
    for name in ("demo", "L2"):
        for i in range(1, RUNS + 1):
            r = once(name, i)
            rows.append(r)
            print(f"{name:5s} #{i} {r['verify'][:26]:26s} {r['turns']}", flush=True)
    print("\n── D2 判读 ──")
    for name in ("demo", "L2"):
        sel = [r for r in rows if r["task"] == name]
        print(f"  {name:5s} PASS {sum(r['pass'] for r in sel)}/{len(sel)}")
    d = sum(r["pass"] for r in rows if r["task"] == "demo")
    l = sum(r["pass"] for r in rows if r["task"] == "L2")
    if d >= 3 and l >= 3:
        print("  ⇒ 两组都过：说明这一组的差异（格式指令有无）就是主因，不是任务歧义")
    elif l >= 3 and d <= 1:
        print("  ⇒ L2 过、demo 不过：任务描述有歧义，走 B4（改描述，不许写答案）")
    elif l <= 1:
        print("  ⇒ L2 也挂：机制问题，停 3b，回 Sprint 1 阶梯重查")
    else:
        print("  ⇒ 两组都不好：先看 D3/D4 的格式与预算读数")
    (ROOT / "results" / "d2_task_split.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
