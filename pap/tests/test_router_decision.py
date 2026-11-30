"""T1 验收：router 不得反向依赖 pipeline（L1 不得 import L5）。

判据是「router.py 里没有 pipeline 的 import」，而不是「demo 还能跑」——
后者可以靠把逻辑搬进 router 来糊弄过去。
"""
import pathlib

import router


def test_router_has_no_pipeline_import():
    """router 的 import 语句里不许出现 pipeline。"""
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath("router.py").read_text()
    # 只查 import 语句，不查注释（docstring 里会提到 pipeline 说明为什么迁走）
    for line in src.splitlines():
        stripped = line.strip()
        if not stripped.startswith(("import ", "from ")):
            continue
        assert "pipeline" not in stripped, f"router 仍在 import pipeline：{stripped}"


def test_router_demo_does_not_run_pipeline(capsys):
    """router --demo 只打印提示，不再拉起整条链路。"""
    code = router._demo()
    out = capsys.readouterr().out
    assert code == 0
    assert "pipeline.demo()" in out          # 告诉用户去哪跑
    assert "self-check" not in out           # 没有执行痕迹（那是 run_once 的输出）


def test_pipeline_owns_demo_entry():
    """demo 入口在 pipeline，且 run.sh 指向它。"""
    root = pathlib.Path(__file__).resolve().parent.parent
    assert "def demo()" in (root / "pipeline.py").read_text()
    assert "pipeline.py --demo" in (root / "run.sh").read_text()
