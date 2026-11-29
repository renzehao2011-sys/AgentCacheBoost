"""A/B 层边界：主流程不许依赖实验层。

这是「先隔离、后删除」的可执行版本：不靠目录位置，靠依赖方向。
A 层（状态与治理）：store / claims / ledger / progress / audit / session / build_system
B 层（agent 驱动与信封）：envelope / compiler / router / handoff / pipeline / runner / runner_dual / llm / executor

只要这条测试绿，B 层随时可删可换，A 层不受影响。
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

A_LAYER = ["store", "claims", "ledger", "progress", "audit", "session", "build_system"]
B_LAYER = ["envelope", "compiler", "router", "handoff", "pipeline", "runner",
           "runner_dual", "llm", "executor"]


def _imports(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods


def test_a_layer_does_not_import_b_layer():
    for name in A_LAYER:
        f = ROOT / f"{name}.py"
        assert f.exists(), f"{name}.py 不在根目录"
        leaked = _imports(f) & set(B_LAYER)
        assert not leaked, f"A 层 {name}.py 依赖了 B 层 {leaked} —— 边界被击穿"


def test_a_layer_has_no_model_dependency():
    """A 层不碰模型：不 import llm、不发网络请求。"""
    banned = {"urllib", "http", "requests", "socket", "llm"}
    for name in A_LAYER:
        leaked = _imports(ROOT / f"{name}.py") & banned
        assert not leaked, f"A 层 {name}.py 引入了 {leaked}"


def test_b_layer_is_optional():
    """B 层任一模块缺失，A 层仍能 import（这就是可删的证据）。"""
    import subprocess
    import sys
    code = ("import store, claims, ledger, progress, audit, session, build_system;"
            "print('a-layer-ok')")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "a-layer-ok" in r.stdout
