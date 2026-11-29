"""anchor_loop_probe.py —— 锚点接进 observe 之后，闭环还改得动大文件吗。

0.12 的结论是「锚点 + 按需展开」。0.13 只接了前半段：observe 给锚点，
但闭环里没有任何「把某个函数展开」的通道 —— 模型要改 render_tools，却看不到它的函数体。

这个实验就是去测那个缺口：拿 build_system.py 当目标，让它加一个 exclude 参数。
观察三件事：它会不会请求展开、请求了会拿到什么、最后代码对不对。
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
SRC = (ROOT.parent / "build_system.py").read_text(encoding="utf-8")
TASK = ("给 src/build_system.py 里的 render_tools 增加 exclude: set[str] | None = None 参数："
        "为 None 时行为不变，否则跳过 exclude 里的工具名。")
# v_lean 不带 ENVELOPE 段，闭环里必须由调用方补上，否则模型不知道要出三区信封
ENV_HINT = ("\n\n完成后按下面模板给一份三区信封，代码块放在 NOTE 之后：\n"
            + E.ENV_SPEC["literal_template"].rstrip() + "\n\nNOTE 不超过 120 字。")
TEST = '''import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
from build_system import load_protocol, render_tools
def test_default_unchanged():
    P = load_protocol(); assert "act:" in render_tools(P)
def test_exclude():
    P = load_protocol(); out = render_tools(P, exclude={"act"})
    assert "act:" not in out and "observe:" in out
'''


def once(i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir()
    (d / "tests").mkdir()
    (d / "src" / "build_system.py").write_text(SRC, encoding="utf-8")
    (d / "tests" / "test_exclude.py").write_text(TEST, encoding="utf-8")
    mandate = {"id": f"m{i}", "issuer": "probe", "risk": "L1",
               "scope": {"paths": ["src/build_system.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 6, "wall_sec": 300}, "ttl_sec": 600}
    ir = {"intent": "modify", "mandate": mandate,
          "scope": {"paths": ["src/build_system.py"]},
          "accept": ["pytest test_exclude.py"]}
    res = runner.drive(root=d, task=TASK, ir=ir, mandate=mandate, slot="v_lean",
                       call=lambda s, u, m: {"text": ab._call(
                           s, u + ENV_HINT, m, "deepseek-flash")["text"]},
                       test_path="tests/test_exclude.py", max_turns=6)
    kinds = [t.kind for t in res.turns]
    obs_targets = [k for t in res.turns for k in (t.obs or {}) if not k.startswith("__")]
    shutil.rmtree(d)
    return {"run": i, "turns": kinds, "obs": sorted(set(obs_targets)),
            "verify": res.verify, "aborted": res.aborted,
            "pass": res.verify.startswith("PASS")}


def main() -> int:
    rows = [once(i) for i in range(1, 4)]
    for r in rows:
        print(f"#{r['run']} verify={r['verify'][:40]} turns={r['turns']} aborted={r['aborted']}")
    ok = sum(r["pass"] for r in rows)
    print(f"\n闭环 PASS {ok}/3")
    print("观察点：turns 里有没有第二次 observe —— 有，说明模型在找函数体；没有，说明它在盲写。")
    (ROOT / "results" / "anchor_loop_probe.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
