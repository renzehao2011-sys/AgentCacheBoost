"""l3_edit_mode.py —— 编辑粒度能否替代信息粒度。

L3 已测：整份重写时，只给锚点 0/5，锚点→全文 5/5。信息是决定性的。
但如果改成「只替换一个函数」，模型写的东西变少，锚点里的签名也许就够了。

2×2：{整份重写, 局部编辑} × {detail 关, detail 开}，各 5 次。
判据：若「局部编辑 + detail 关」明显好于「整份 + detail 关」，
说明两个机制在同一场景里可替代；若没有改善，说明它们确实分管不同的事。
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
import ladder_l3 as L3

ROOT = pathlib.Path(__file__).resolve().parent
HARD = L3.HARD
FUNC_HINT = ("\n# 改动方式\n只改一个函数时，DELTA 写 `- mut: src/coupon.py#/函数名`，"
             "代码块只放那个函数的完整源码。\n")


def once(edit: str, detail: bool, i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src" / "coupon.py").write_text(L3.BASE, encoding="utf-8")
    (d / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n",
        encoding="utf-8")
    (d / "tests" / "test_coupon.py").write_text(L3.TEST, encoding="utf-8")
    mandate = {"id": f"e-{i}", "issuer": "p", "risk": "L1",
               "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 6, "wall_sec": 300}, "ttl_sec": 600}
    ir = {"intent": "modify", "mandate": mandate, "scope": {"paths": ["src/coupon.py"]},
          "accept": ["x"]}
    orig = runner._should_detail
    if not detail:
        runner._should_detail = lambda obs_ctx, target: False
    hint = FUNC_HINT if edit == "function" else ""
    try:
        res = runner.drive(root=d, task=L3.TASK + hint, ir=ir, mandate=mandate, slot="v_lean",
                           call=lambda s, u, m: {"text": ab._call(HARD + s, u, m,
                                                                  "deepseek-flash")["text"]},
                           test_path="tests/test_coupon.py", max_turns=7)
    finally:
        runner._should_detail = orig
    ev = [t.detail for t in res.turns if t.kind == "mutate"][-1:]
    out = {"edit": edit, "detail": detail, "run": i, "verify": res.verify,
           "turns": [t.kind for t in res.turns], "evidence": ev,
           "pass": res.verify.startswith("PASS")}
    shutil.rmtree(d)
    return out


def main() -> int:
    rows = []
    for edit in ("full", "function"):
        for detail in (False, True):
            for i in range(1, 6):
                r = once(edit, detail, i)
                rows.append(r)
                print(f"{edit:8s} detail={detail!s:5s} #{i} {r['verify'][:26]} {r['turns']}",
                      flush=True)
    print("\n── L3 任务 2×2 ──")
    print(f"{'编辑方式':10s} {'detail关':>10s} {'detail开':>10s}")
    for edit in ("full", "function"):
        a = [r for r in rows if r["edit"] == edit and not r["detail"]]
        b = [r for r in rows if r["edit"] == edit and r["detail"]]
        print(f"{edit:10s} {sum(r['pass'] for r in a):6d}/{len(a)} {sum(r['pass'] for r in b):6d}/{len(b)}")
    print("\n判据：若 function+detail关 ≫ full+detail关，信息粒度可被编辑粒度替代。")
    (ROOT / "results" / "l3_edit_mode.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
