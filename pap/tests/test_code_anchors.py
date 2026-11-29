"""code_anchors 的三个不变量：确定性、不泄漏函数体、调用关系可查。"""
from __future__ import annotations

import code_anchors as CA

SRC = '''"""模块说明。"""
LIMIT = 10


class Box:
    """盒子。"""

    def fill(self, n: int) -> int:
        """装满。"""
        return helper(n) + LIMIT


def helper(n: int) -> int:
    """加一。"""
    secret_body_marker = n + 1
    return secret_body_marker


async def later() -> None:
    pass
'''


def test_deterministic():
    """同输入必须同输出：锚点是预算工具，不能自己引入不确定性。"""
    assert CA.anchors(SRC) == CA.anchors(SRC)


def test_no_body_leak():
    """函数体不进锚点 —— 那是两段式第二段的活。"""
    a = CA.anchors(SRC)
    assert "secret_body_marker" not in a
    assert "def helper(n: int) -> int" in a


def test_calls_relation():
    """调用关系是代码锚点比 UI 锚点多出来的那一项。"""
    a = CA.anchors(SRC)
    line = [x for x in a.splitlines() if "|F|helper|" in x or "helper|" in x]
    assert any("helper" in x for x in line)
    box = [x for x in a.splitlines() if "|fill|" in x]
    assert box and "helper" in box[0], box


def test_class_const_async():
    a = CA.anchors(SRC)
    assert "|C|Box|" in a
    assert "|K|LIMIT|" in a
    assert "|M|later|" in a


def test_render_has_header():
    assert CA.render(SRC).startswith("# 文件锚点")


def test_stats_shrinks():
    s = CA.stats(SRC)
    assert s["anchor_bytes"] < s["src_bytes"]
