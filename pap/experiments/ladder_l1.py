"""ladder_l1.py —— 难度阶梯第一级：30 行单函数，不触发锚点。

这一步不是为了证明锚点有用，是确认闭环本身没坏。它必过；不过就说明问题在闭环，
与锚点无关，往上测没有意义。detail 开/关在 <40 行文件上是空操作，两组应当一致。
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

ROOT = pathlib.Path(__file__).resolve().parent
TASK_SPEC = ab.TASKS[1]                      # T2_threshold
TASK = ("给 src/coupon.py 的 stack 增加门槛券支持：" + TASK_SPEC["spec"])
BASE = '''from __future__ import annotations


def stack(price: int, coupons: list[dict]) -> int:
    total = price
    for c in coupons:
        t = c["type"]
        v = c.get("value", 0)
        if t == "amount":
            total -= v
        elif t == "pct":
            total = total * (100 - v) // 100
        total = max(0, total)
    return int(total)
'''
ENV_HINT = ("\n\n完成后按下面模板给一份三区信封，代码块放在 NOTE 之后：\n"
            + E.ENV_SPEC["literal_template"].rstrip() + "\n\nNOTE 不超过 120 字。")


def once(detail: bool, i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src" / "coupon.py").write_text(BASE, encoding="utf-8")
    # pytest 从 root 跑，src/ 不在 sys.path —— 少了这个，测试永远 ModuleNotFoundError，
    # 模型改得再对也过不了。这一行曾被 pkill 连带杀掉的补丁漏掉，白跑了 14 次。
    (d / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n",
        encoding="utf-8")
    (d / "tests" / "test_coupon.py").write_text(TASK_SPEC["test"], encoding="utf-8")
    mandate = {"id": f"l1-{i}", "issuer": "probe", "risk": "L1",
               "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 6, "wall_sec": 300}, "ttl_sec": 600}
    ir = {"intent": "modify", "mandate": mandate, "scope": {"paths": ["src/coupon.py"]},
          "accept": ["x"]}   # 与诊断脚本对齐：accept 里写 pytest 命令可能诱导模型自己跑测试
    if not detail:
        orig = runner._should_detail
        runner._should_detail = lambda obs_ctx, target: False   # 关掉展开
    try:
        res = runner.drive(root=d, task=TASK, ir=ir, mandate=mandate, slot="v_lean",
                           call=lambda s, u, m: {"text": ab._call(s, u + ENV_HINT, m,
                                                                  "deepseek-flash")["text"]},
                           test_path="tests/test_coupon.py", max_turns=6)
    finally:
        if not detail:
            runner._should_detail = orig
    out = {"detail": detail, "run": i, "verify": res.verify,
           "turns": [t.kind for t in res.turns], "aborted": res.aborted,
           "vevidence": [t.detail for t in res.turns if t.kind == "mutate"][-1:] ,
           "pass": res.verify.startswith("PASS")}
    shutil.rmtree(d)
    return out


def main() -> int:
    rows = []
    for detail in (False,):
        for i in range(1, 7):
            r = once(detail, i)
            rows.append(r)
            print(f"detail={detail} #{i} {r['verify'][:28]} {r['turns']}", flush=True)
            if r["vevidence"]:
                print(f"    verify 证据: {r['vevidence'][0][:200]}", flush=True)
    print()
    for detail in (False,):
        sel = [r for r in rows if r["detail"] == detail]
        print(f"detail={detail}: PASS {sum(r['pass'] for r in sel)}/{len(sel)}")
    print("\nL1 通过线：两组都该过。不过说明闭环本身有问题，不是锚点的事。")
    (ROOT / "results" / "ladder_l1.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
