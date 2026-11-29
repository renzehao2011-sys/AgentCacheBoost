"""lint_numbers.py —— 数字必须交代口径。

为什么需要它：同一个错误（把一次观测当事实）在这个项目里犯了三次
（假信封 / 单次通过率 / 5 次采样分类）。人靠自觉挡不住，得让机器挡。

规则：README 里出现的**测量类数字**（百分数、小数值）同行必须带口径标记，
    形如 `n=5`、`5 次`、`单次采样`、`作废`、`区间`。
豁免：`<!-- lint:ignore-start -->` 与 `<!-- lint:ignore-end -->` 之间跳过。
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
TARGETS = ["README.md"]
# 只查「结论性指标」——正是 e02/e03 犯的那类：通过率 / 命中率 / 成功率 / P 值。
# 成本数字（0.001885 元）、字节数不在此列：它们的口径是「一次计算的确定性结果」，不涉及采样。
KEYWORD = re.compile(r"通过率|命中率|成功率|PASS 率|p\s*=|稳定")
NUM = re.compile(r"(\d+\.\d+%|\d+%)")
# 口径标记：出现任意一个就算交代过了
MARK = re.compile(r"n=\d+|\d+\s*次|单次|作废|区间|采样|样本|±")
IGNORE_START = "<!-- lint:ignore-start"
IGNORE_END = "<!-- lint:ignore-end"


def check(path: pathlib.Path) -> list[tuple[int, str, str]]:
    bad = []
    skipping = False
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if IGNORE_START in line:
            skipping = True
            continue
        if IGNORE_END in line:
            skipping = False
            continue
        if skipping:
            continue
        if not KEYWORD.search(line):
            continue
        for m in NUM.finditer(line):
            if not MARK.search(line):
                bad.append((i, m.group(0), line.strip()[:70]))
    return bad


def main() -> int:
    total = 0
    for name in TARGETS:
        p = ROOT / name
        if not p.exists():
            continue
        bad = check(p)
        total += len(bad)
        for line_no, num, ctx in bad:
            print(f"{name}:{line_no}  {num:>8s}  {ctx}")
    if total:
        print(f"\n{total} 处数字没交代口径。加 `n=5` / `5 次` / `单次采样` 之一，"
              f"或把整段包进 lint:ignore 并说明为什么豁免。")
        return 1
    print("数字口径检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
