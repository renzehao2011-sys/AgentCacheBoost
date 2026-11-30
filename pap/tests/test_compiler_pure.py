"""T2 验收：compiler 是纯的（L1），不依赖任何 L3 存储模块。

判据是 AST 级的 import 检查 —— 不查字符串，否则注释里提到 ledger
（「为什么搬走」的说明）会被误判成违规。
"""
import ast
import pathlib

import compiler
import pipeline
import store

ROOT = pathlib.Path(__file__).resolve().parent.parent
L3 = {"ledger", "claims", "progress", "store", "audit", "handoff", "notify"}


def _imports(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text())
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module.split(".")[0])
        elif isinstance(n, ast.Import):
            mods.update(a.name.split(".")[0] for a in n.names)
    return mods


def test_compiler_has_no_l3_imports():
    """compiler.py 不许 import 任何 L3 模块。"""
    got = _imports(ROOT / "compiler.py")
    assert not (got & L3), f"compiler 仍依赖 {got & L3}"


def test_compile_intent_is_pure():
    """compile_intent 不需要 conn / 数据库就能出 IR。"""
    ir = compiler.compile_intent("改 src/coupon.py 的 stack，修 test_stack_floor")
    assert ir["intent"] == "mutate"
    assert ir["mandate"]["id"].startswith("mnt_")


def test_record_still_happens():
    """记账没丢：pipeline._compile_and_record 跑完，runs 表 +1。"""
    conn = store.connect(":memory:")
    before = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    pipeline._compile_and_record(conn, "改 src/coupon.py 的 stack")
    after = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    assert after == before + 1, "记账丢了——依赖图干净但功能退化"
    conn.close()


def test_no_stale_compile_and_record_callers():
    """全仓不应再有 compiler.compile_and_record 调用（注释不算）。"""
    for f in ROOT.rglob("*.py"):
        if "__pycache__" in str(f):
            continue
        tree = ast.parse(f.read_text())
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                if n.func.attr == "compile_and_record":
                    raise AssertionError(
                        f"{f.name}:{n.lineno} 仍在调 compile_and_record")
