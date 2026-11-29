"""skel_quality.py —— 骨架质量的分级判据（将来 compiler 的验收器）。

背景：B 组（docstring 里以 dict 示例写出键名 + 完整语义）25/30；
D 组（有 docstring 但键名靠 spec）9/30；ACCEPT（末尾禁止条款）9/30。

位置论说「键名出现在 docstring 就行」；脚手架论说「必须摆成可填充声明才生效」。
两种说法对 compiler 产物形态的要求不同，所以先把这个判据写成可执行的。

分级：
  slots        —— 有声明槽：`K_AMOUNT = "amount"` 这类常量，键名被摆成可续写的壳
  listing_only —— 只列出/提及键名（"允许 amount、pct"），没有可填充结构
  none         —— 完全没写
"""
from __future__ import annotations

import re

DECL_RE = re.compile(r"^\s*([A-Z][A-Z0-9_]{2,})\s*=\s*[\"']([a-z_]{3,})[\"']", re.M)
# 「提到键名」就算 listing_only：不管有没有引号、是不是写在「允许…」后面
LIST_RE = re.compile(r"\b(amount|pct|threshold|bogo)\b")


def decl_slots(skeleton: str) -> dict[str, str]:
    return {m.group(1): m.group(2) for m in DECL_RE.finditer(skeleton)}


def grade(skeleton: str) -> str:
    if decl_slots(skeleton):
        return "slots"
    if LIST_RE.search(skeleton):
        return "listing_only"
    return "none"


def assert_product_grade(skeleton: str) -> None:
    """compiler 产物验收：不是 slots 就不许出厂。

    只把键名「列进 docstring」会把 B 组的收益退回 D 组水平（25/30 → 9/30）。
    """
    g = grade(skeleton)
    if g != "slots":
        raise ValueError(f"骨架不达标：{g}（需要声明槽，例如 K_AMOUNT = \"amount\"）")
