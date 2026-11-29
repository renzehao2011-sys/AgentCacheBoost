"""README 里的结论性数字必须交代采样口径。

这不是格式洁癖：同一个错误（把一次观测当事实）在本项目犯了三次——
假信封、单次通过率、5 次采样分类。人靠自觉挡不住，所以让测试挡。
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import lint_numbers


def test_readme_numbers_have_sample_basis():
    bad = lint_numbers.check(ROOT / "README.md")
    detail = "\n".join(f"  第 {ln} 行 {num}: {ctx}" for ln, num, ctx in bad)
    assert not bad, f"这些结论性数字没有采样口径（加 n= / 次 / 单次 / 作废 之一）：\n{detail}"
