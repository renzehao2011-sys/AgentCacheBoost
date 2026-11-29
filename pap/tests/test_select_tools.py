"""select_tools 的红线：选出来的东西不许进 system。

一旦 select_tools 的结果出现在 build_system() 产物里，system 就变成「按任务变化」的前缀，
缓存命中率和 v_lean 的字节锁定同时失效 —— 这条测试是那个不变量的唯一守卫。
"""
from __future__ import annotations

import build_system as bs
import select_tools as ST

TOOLS = {
    "observe": {"desc_cn": "采集当前状态", "triggers": ["读", "查看", "现状"]},
    "act": {"desc_cn": "产出变更", "triggers": ["改", "修改", "实现"]},
    "verify": {"desc_cn": "判定是否满足断言", "triggers": ["测试", "验证"]},
    "deploy": {"desc_cn": "发布到目标环境", "triggers": ["发布", "上线"]},
}


def test_picks_by_trigger():
    assert ST.select_tools("修改 coupon 的 stack", TOOLS) == ["act"]


def test_no_hit_returns_empty_then_all():
    assert ST.select_tools("今天天气如何", TOOLS) == []
    assert ST.select_or_all("今天天气如何", TOOLS) == sorted(TOOLS)


def test_limit_and_determinism():
    task = "读现状再修改然后测试"
    picked = ST.select_tools(task, TOOLS, limit=2)
    assert len(picked) == 2
    assert picked == ST.select_tools(task, TOOLS, limit=2)   # 同分也稳定


def test_sorted_when_tie():
    """同分按名字排序：不能依赖 dict 插入序。"""
    tie = {"b": {"triggers": ["改"]}, "a": {"triggers": ["改"]}}
    assert ST.select_tools("改", tie) == ["a", "b"]


def test_render_is_one_line_per_tool():
    out = ST.render("修改 coupon", TOOLS)
    assert out == "- act: 产出变更"


def test_never_in_system():
    """核心不变量：任何 build_system() 产物都不含选择结果。"""
    proto = bs.load_protocol()
    task = "修改 coupon 的 stack，给出完整实现"
    picked = ST.select_or_all(task, proto.get("tools", {}))
    products = [bs.build_system(slot, proto) for slot in bs.SLOTS]
    assert products, "至少要能构建出一个 system"
    products = [p.decode() if isinstance(p, bytes) else p for p in products]
    for sys_text in products:
        assert "triggers" not in sys_text, "triggers 只属于选择器，不属于 system"
        rendered = ST.render(task, proto.get("tools", {}))
        assert rendered not in sys_text, "选择结果泄漏进 system"
