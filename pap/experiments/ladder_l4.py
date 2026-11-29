"""ladder_l4.py —— 难度阶梯第四级：185 行 build_system.py，改现有函数。

前三级的任务都是自造的小文件；这一级用真实项目文件，任务也是真任务：给 render_tools 加 exclude。
0.14 时在无展开的配置下测过，0/3 全败（observe→observe→observe→denied）。

这一级要回答的是：**展开通道在真实规模上能否救回来**。
信封用 fmt_placement 的胜者 C（首行硬指令 + 末尾模板）。

装置注意：build_system.py 的 PROTOCOL_PATH = HERE/protocol/v1.yaml，
所以 src/protocol/ 必须一起复制，否则 load_protocol 找不到文件 —— 这类装置错误会伪装成「模型不会改」。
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
PROJ = ROOT.parent
TEMPLATE = E.ENV_SPEC["literal_template"].rstrip()
HARD = ("# 输出格式\n每一轮回复必须以 `=== META ===` 开头，按下面模板给三区；代码块放在 NOTE 之后。\n"
        + TEMPLATE + "\n\n"
        )
TASK = ("给 src/build_system.py 的 render_tools 增加 exclude: set[str] | None = None 参数："
        "为 None 时行为不变，否则跳过 exclude 里的工具名。别的函数不许动。")
TEST = '''import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
from build_system import load_protocol, render_tools


def test_default_unchanged():
    P = load_protocol()
    assert "act:" in render_tools(P)


def test_exclude_skips():
    P = load_protocol()
    out = render_tools(P, exclude={"act"})
    assert "act:" not in out and "observe:" in out
'''


def once(detail: bool, i: int) -> dict:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "src").mkdir(); (d / "tests").mkdir()
    (d / "src" / "build_system.py").write_text(
        (PROJ / "build_system.py").read_text(encoding="utf-8"), encoding="utf-8")
    shutil.copytree(PROJ / "protocol", d / "src" / "protocol")
    (d / "tests" / "test_exclude.py").write_text(TEST, encoding="utf-8")
    mandate = {"id": f"l4-{i}", "issuer": "p", "risk": "L1",
               "scope": {"paths": ["src/build_system.py"], "net": "deny", "fs": "readwrite"},
               "budget": {"tokens_out": 5000, "steps": 8, "wall_sec": 600}, "ttl_sec": 900}
    ir = {"intent": "modify", "mandate": mandate, "scope": {"paths": ["src/build_system.py"]},
          "accept": ["x"]}
    orig = runner._should_detail
    if not detail:
        runner._should_detail = lambda obs_ctx, target: False
    try:
        res = runner.drive(root=d, task=TASK, ir=ir, mandate=mandate, slot="v_lean",
                           call=lambda s, u, m: {"text": ab._call(HARD + s, u, m,
                                                                  "deepseek-flash")["text"]},
                           test_path="tests/test_exclude.py", max_turns=8)
    finally:
        runner._should_detail = orig
    ev = [t.detail for t in res.turns if t.kind == "mutate"][-1:]
    out = {"detail": detail, "run": i, "verify": res.verify,
           "turns": [t.kind for t in res.turns], "evidence": ev,
           "pass": res.verify.startswith("PASS")}
    shutil.rmtree(d)
    return out


def main() -> int:
    rows = []
    for detail in (False, True):
        for i in range(1, 6):
            r = once(detail, i)
            rows.append(r)
            print(f"detail={detail} #{i} {r['verify'][:30]} {r['turns']}", flush=True)
            if r["evidence"]:
                print(f"    证据: {r['evidence'][0][:180]}", flush=True)
    print("\n── L4（185 行真实文件 / 现实任务）──")
    for detail in (False, True):
        sel = [r for r in rows if r["detail"] == detail]
        print(f"  detail={detail!s:5s} PASS {sum(r['pass'] for r in sel)}/{len(sel)}")
    (ROOT / "results" / "ladder_l4.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
