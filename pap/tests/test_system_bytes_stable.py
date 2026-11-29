"""红线 1 的守门测试：字节级前缀冻结。失败即 block merge。"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

import build_system as bs

ROOT = pathlib.Path(__file__).resolve().parent.parent
SNAP = ROOT / "snapshots" / "system_sha256.json"


def test_same_input_same_bytes():
    for slot in bs.SLOTS:
        assert bs.build_system(slot) == bs.build_system(slot)


def test_bytes_match_snapshot():
    want = json.loads(SNAP.read_text(encoding="utf-8"))
    for slot in bs.SLOTS:
        got = bs.system_sha(slot)
        assert got == want["slots"][slot]["sha256"], (
            f"{slot} 字节漂移。若确属有意改 protocol/v1.yaml："
            f"python tests/snapshot_tool.py --write")


def test_no_poison_in_prefix():
    for slot in bs.SLOTS:
        text = bs.build_system(slot).decode("utf-8")
        bs.assert_prefix_safe(text)  # 不抛 = 无时间戳/随机 id/绝对路径/密钥


def test_prefix_poison_is_caught():
    with pytest.raises(AssertionError):
        bs.assert_prefix_safe("ts: 2026-11-22 10:00:00")
    with pytest.raises(AssertionError):
        bs.assert_prefix_safe("path=/root/workspace/x")
    with pytest.raises(AssertionError):
        bs.assert_prefix_safe("key=sk-abc123")


def test_hash_seed_independent():
    """不同 PYTHONHASHSEED 下字节仍相同：字典序未被隐式带入。"""
    code = ("import build_system as b;"
            "print(*[b.system_sha(s) for s in b.SLOTS])")
    outs = set()
    for seed in ("0", "1", "12345"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                           capture_output=True, text=True, check=True)
        outs.add(r.stdout.strip())
    assert len(outs) == 1, outs


def test_mandate_never_in_system():
    """ttl 变化必须炸不到前缀：mandate 只出现在 user 段。"""
    ir = {"intent": "mutate",
          "mandate": {"id": "mnt_x", "issuer": "ME", "risk": "L1", "ttl_sec": 900,
                      "scope": {"paths": ["src/a.py"], "net": "deny", "fs": "readonly"},
                      "budget": {"tokens_out": 400, "steps": 6, "wall_sec": 90}},
          "accept": ["exit_code == 0"]}
    a = bs.assemble(ir, "v_project")
    ir2 = json.loads(json.dumps(ir))
    ir2["mandate"]["ttl_sec"] = 120
    b = bs.assemble(ir2, "v_project")
    assert a["system"] == b["system"], "ttl 变化污染了 system 段"
    assert a["user"] != b["user"], "ttl 必须体现在 user 段，否则 TTL 失效"
    assert "mnt_x" not in a["system"].decode("utf-8")


def test_unknown_slot_rejected():
    with pytest.raises(ValueError):
        bs.build_system("v_fourth")
