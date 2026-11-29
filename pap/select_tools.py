"""select_tools.py —— 按任务选工具子集，别把整个工具库塞进上下文。

真实仓库有几十个工具，单条任务通常只需 2–3 个。全量注入的代价不是字节，是**注意力**：
模型要在 30 个无关工具里确认「我该用哪个」，每多一个都在稀释对任务本身的推理。

红线（tests/test_select_tools.py 强制）：选择结果只住在**任务输入侧**。
它不得出现在任何 build_system() 产物里 —— 一旦进了 system，就等于按任务改写 system，
前缀缓存全废，v_lean 的字节锁定也被打破。

设计上的两个保守选择：
1. 一个都没命中就回退全量，不猜。选错工具的代价比多给几个高。
2. 只按 triggers 精确匹配，不做模糊相似度。可解释、可测、不依赖模型。
"""
from __future__ import annotations

from typing import Iterable


def score(task: str, spec: dict) -> int:
    """命中几个触发词。只数命中个数，不做加权 —— 加权需要调参，这里没有调参的预算。"""
    triggers: Iterable[str] = spec.get("triggers", ())
    return sum(1 for t in triggers if t and t in task)


def select_tools(task: str, tools: dict, limit: int = 3) -> list[str]:
    """按任务文本选工具，返回按得分降序的名字列表，最多 limit 个。

    命中 0 个 → 返回空列表，调用方应回退全量（见 select_or_all）。
    """
    scored = [(score(task, spec), name) for name, spec in tools.items()]
    hit = [(s, n) for s, n in scored if s > 0]
    if not hit:
        return []
    hit.sort(key=lambda x: (-x[0], x[1]))       # 同分按名字，保证确定性
    return [n for _, n in hit[:limit]]


def select_or_all(task: str, tools: dict, limit: int = 3) -> list[str]:
    """选了就用选的；一个都没命中就回退全量。"""
    picked = select_tools(task, tools, limit)
    return picked or sorted(tools)


def render(task: str, tools: dict, limit: int = 3) -> str:
    """渲染成 user 侧的一段。只给名字和一句话描述，不给 args schema。

    args 是给真正要调用工具的运行时的，文本生成阶段用不上，带上只是噪声。
    """
    names = select_or_all(task, tools, limit)
    lines = [f"- {n}: {tools[n].get('desc_cn', '')}" for n in names]
    return "\n".join(lines)
