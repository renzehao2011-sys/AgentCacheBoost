"""sha_stability.py —— 真实闭环里，同一 target 的 sha 有几成轮次不变。

C3（sha 未变时整行复用）只有在「观察到但没改」的轮次才有收益。
真实闭环里模型几乎每轮都在 mutate，如果 sha 很少保持不变，C3 就是白做。
先量这个比例，再决定值不值得实现。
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
import ladder_l3 as L3

ROOT = pathlib.Path(__file__).resolve().parent
RUNS = 3


def once(i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src" / "coupon.py").write_text(L2.BASE, encoding="utf-8")
    (d / "conftest.py").write_text(
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n",
        encoding="utf-8")
    (d / "tests" / "test_coupon.py").write_text(L2.SPEC["test"], encoding="utf-8")
    mandate = {"id": f"s{i}", "issuer": "p", "risk": "L1",
               "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 6, "wall_sec": 300}, "ttl_sec": 600}
    ir = {"intent": "modify", "mandate": mandate, "scope": {"paths": ["src/coupon.py"]},
          "accept": ["x"]}
    res = runner.drive(root=d, task=L2.TASK, ir=ir, mandate=mandate, slot="v_lean",
                       call=lambda s, u, m: {"text": ab._call(L3.HARD + s, u, m,
                                                              "deepseek-flash")["text"]},
                       test_path="tests/test_coupon.py", max_turns=6)
    # 每次 observe 之后 obs_ctx 里的 sha 序列
    seq = []
    for t in res.turns:
        if t.kind in ("observe",) and isinstance(t.obs, dict):
            rec = {k: v.get("sha") for k, v in t.obs.items()
                   if isinstance(v, dict) and "sha" in v}
            if rec:
                seq.append(rec)
    shutil.rmtree(d)
    return {"run": i, "verify": res.verify, "seq": seq,
            "kinds": [t.kind for t in res.turns]}


def main() -> int:
    rows = [once(i) for i in range(1, RUNS + 1)]
    same = total = 0
    for r in rows:
        target_seq = {}
        for rec in r["seq"]:
            for target, sha in rec.items():
                target_seq.setdefault(target, []).append(sha)
        print(f"#{r['run']} {r['verify'][:24]} {r['kinds']}")
        for target, shas in target_seq.items():
            for a, b in zip(shas, shas[1:]):
                total += 1
                same += int(a == b)
            print(f"    {target}: {' -> '.join(s[:6] for s in shas)}")
    print(f"\n相邻 observe 对：{total}，其中 sha 未变 {same} 对"
          f"（{same/total*100 if total else 0:.0f}%）")
    print("判据：低于 30% 说明 C3 基本无收益，可以直接划掉。")
    (ROOT / "results" / "sha_stability.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
