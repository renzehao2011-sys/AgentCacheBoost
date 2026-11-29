"""user 段必须带任务正文。

历史 bug：build_user() 只序列化 mandate/accept，任务正文没进 user 段，
模型只看到「改 src/coupon.py」却不知道要写什么 → 三轮 0 PASS 被误判成模型能力问题。
"""
from __future__ import annotations

import build_system as bs

IR = {
    "v": 1,
    "task": "把 src/coupon.py 的 stack(price, coupons) 改成支持百分比券",
    "intent": "mutate",
    "scope": {"paths": ["src/coupon.py"]},
    "mandate": {"id": "mnt_t", "issuer": "ME", "risk": "L1", "ttl_sec": 900,
                "scope": {"paths": ["src/coupon.py"], "net": "deny", "fs": "readwrite"},
                "budget": {"tokens_out": 1200, "steps": 3, "wall_sec": 90}},
    "accept": ["test:tests/test_coupon.py PASS"],
}


def test_user_contains_task_body():
    user = bs.build_user(IR)
    assert "百分比券" in user, user
    assert user.lstrip().startswith("# TASK")


def test_task_never_in_system():
    """任务正文进 user，system 段一个字节都不许带。"""
    for slot in bs.SLOTS:
        assert "百分比券" not in bs.build_system(slot).decode("utf-8")


def test_mandate_and_accept_still_present():
    user = bs.build_user(IR)
    assert "mnt_t" in user and "ttl_sec" in user
    assert "test:tests/test_coupon.py PASS" in user


def test_ttl_change_does_not_touch_system():
    import copy
    a = bs.assemble(IR, "v_project")
    ir2 = copy.deepcopy(IR)
    ir2["mandate"]["ttl_sec"] = 60
    b = bs.assemble(ir2, "v_project")
    assert a["system"] == b["system"]
    assert a["user"] != b["user"]
