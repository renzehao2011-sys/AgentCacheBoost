"""金标体检进测试：起始状态不得通过测试。

这条防的是「任务在修一个不存在的问题」——模型动不动都对，跟会不会无关。
第一次人工体检就抓出 3/20 条（g02 起始已实现 pct、g04 的 return int 已转好、g16 的 docstring 已含「参数」）。
做成测试是为了以后往 golden/cases 加条目时自动挡住。
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

CASES = pathlib.Path(__file__).resolve().parent.parent / "golden" / "cases"


def _run_base(case: dict) -> int:
    d = pathlib.Path(tempfile.mkdtemp())
    try:
        for rel, body in case["base"].items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        (d / "tests").mkdir(exist_ok=True)
        (d / "tests/test_case.py").write_text(case["test"], encoding="utf-8")
        (d / "conftest.py").write_text(
            "import sys, pathlib\n"
            "sys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n"
            "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n", encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "pytest", "tests/test_case.py", "-q"],
                           cwd=d, capture_output=True, text=True, timeout=60)
        return r.returncode
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_no_case_passes_at_start():
    """任何一条金标的起始状态都不许直接通过。"""
    offenders = []
    for f in sorted(CASES.glob("*.json")):
        case = json.loads(f.read_text(encoding="utf-8"))
        if _run_base(case) == 0:
            offenders.append(case["id"])
    assert not offenders, f"这些金标起始即通过，任务不成立：{offenders}"
