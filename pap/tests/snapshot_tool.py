"""生成/校验 system 字节快照。CI 失败即 block merge。

用法：
  python tests/snapshot_tool.py --write     # 有意改协议后重建金标
  python tests/snapshot_tool.py --check     # 校验（等价于 test_system_bytes_stable.py）
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_system as bs  # noqa: E402
import progress as P  # noqa: E402

SNAP = ROOT / "snapshots" / "system_sha256.json"


def canonical_progress() -> bytes:
    """固定夹具：模板字节也冻住，防止有人给 PROGRESS 加段。"""
    p = P.Progress(pid="checkout-refactor", ts="step-3",
                   goal="把优惠券叠加规则从 UI 层下沉到 domain 层")
    p.now = "c_001 迁移 Coupon [step 3/6] budget 210/400"
    p.add_done("c_001", "domain/Coupon.kt", "a3f1", "+82/-14")
    p.add_next("c_002", "CartTest 全绿 + 无 UI 层 import Coupon")
    p.block = "无"
    p.debt = "一条 UNBACKED(c_019 设置页两栏, ttl 已过 → 处理或删除)"
    p.cut = ["动画过渡", "老版本兼容", "i18n"]
    return P.render(p)


def current() -> dict:
    import hashlib
    tpl = canonical_progress()
    return {
        "v": bs.load_protocol()["v"],
        "slots": {slot: {"sha256": bs.system_sha(slot), "bytes": len(bs.build_system(slot))}
                  for slot in bs.SLOTS},
        "progress_template": {"sha256": hashlib.sha256(tpl).hexdigest(), "bytes": len(tpl),
                              "lines": len(tpl.splitlines())},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    cur = current()
    if a.write:
        SNAP.parent.mkdir(parents=True, exist_ok=True)
        SNAP.write_text(json.dumps(cur, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {SNAP}")
        return 0
    want = json.loads(SNAP.read_text(encoding="utf-8"))
    bad = [s for s in bs.SLOTS if cur["slots"][s]["sha256"] != want["slots"][s]["sha256"]]
    if cur["progress_template"]["sha256"] != want.get("progress_template", {}).get("sha256"):
        bad.append("PROGRESS_template")
    if bad:
        print(f"SYSTEM BYTES DRIFTED: {bad}")
        for s in bad:
            print(f"  {s}: got {cur['slots'][s]['sha256'][:16]} want {want['slots'][s]['sha256'][:16]}")
        return 1
    print("ok: 3 slots + PROGRESS 模板 byte-stable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
