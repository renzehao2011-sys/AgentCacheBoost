"""架构红线：accept 的键名约束只许待在任务输入侧，永远不许进 system 前缀。

2×2 消融（README 0.1）证明：system 里多塞结构信号会把模型压进汇报模式，产出 3/3 → 0/3。
所以「键名清单/枚举表回流 system」= 撤销那轮修复。这条测试比文档可靠。
"""
from __future__ import annotations

import build_system as bs

# 只查业务枚举，别误伤工具参数：verify 的 args 里本来就有 threshold（通用词）
KEYS = ("amount", "pct", "bogo")
MARKERS = ("keys.type", "ACCEPT（硬约束）")


def test_system_has_no_key_enumerations():
    for slot in bs.SLOTS:
        body = bs.build_system(slot).decode("utf-8")
        leaked = [k for k in KEYS + MARKERS if k in body]
        assert not leaked, f"{slot} 的 system 段出现了键名清单/accept 标记 {leaked}"


def test_lean_is_still_the_default_and_small():
    assert bs.build_system() == bs.build_system("v_lean")
    assert len(bs.build_system("v_lean")) < 1000


def test_accept_lives_in_user_segment():
    from build_system import build_user
    ir = {"task": "改 src/coupon.py", "intent": "mutate",
          "accept": ["keys.type in {amount,pct}", "test:tests/test_coupon.py PASS"],
          "mandate": {"id": "m", "issuer": "ME", "risk": "L1", "ttl_sec": 900,
                      "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
                      "budget": {"tokens_out": 1200, "steps": 3, "wall_sec": 90}}}
    user = build_user(ir)
    assert "amount" in user and "keys.type" in user      # 约束在 user 侧
    for slot in bs.SLOTS:
        assert "keys.type" not in bs.build_system(slot).decode("utf-8")
