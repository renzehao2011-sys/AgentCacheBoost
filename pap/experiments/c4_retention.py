"""c4_retention.py —— prompt_cache_retention 到底有没有延长缓存寿命。

短窗口测不出来：默认 TTL 是 5–10 分钟，必须等过这个点再看。
所以设计成两段：
  T0   建两组缓存（A 不带 retention，B 带），各连打 2 次确认已命中
  T0+12min  各再打 1 次
  若 A 塌到 0 而 B 仍高 → retention 有效；两组都塌 → 该字段只是被接受，没生效。

两组的 system 用不同标记区分，避免互相命中同一段缓存。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, '/root/workspace/pap')
import build_system as bs

BASE = bs.build_system("v_project").decode("utf-8")
KEY = os.environ["PAP_API_KEY"]
WAIT = int(os.environ.get("C4_WAIT_SEC", "720"))


def call(system: str, user: str, retention: str | None) -> dict:
    payload = {"model": "deepseek-flash",
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": user}],
               "max_tokens": 8, "temperature": 0}
    if retention:
        payload["prompt_cache_retention"] = retention
    req = urllib.request.Request("https://api.deepseek.com/v1/chat/completions",
                                 data=json.dumps(payload, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + KEY})
    d = json.loads(urllib.request.urlopen(req, timeout=60).read())
    u = d["usage"]
    hit = u.get("prompt_cache_hit_tokens", 0)
    tot = u.get("prompt_tokens", 0)
    return {"hit": hit, "total": tot, "rate": round(hit / tot, 3) if tot else 0.0}


def probe(tag: str, mark: str, retention: str | None, warm: bool) -> dict:
    system = f"[{mark}]\n" + BASE
    user = "只回答数字：1+1=?"
    if warm:
        call(system, user, retention)
        time.sleep(1)
    r = call(system, user, retention)
    print(f"  {tag:14s} retention={retention!s:9s} in={r['total']:5d} hit={r['hit']:5d} "
          f"rate={r['rate']}", flush=True)
    return r


def main() -> int:
    print("── T0 建缓存 ──")
    a0 = probe("A 无retention", "C4A", None, warm=True)
    b0 = probe("B 有retention", "C4B", "24h", warm=True)
    print(f"\nT0 完成后等待 {WAIT}s（默认 TTL 约 300–600s）...")
    t0 = time.time()
    while time.time() - t0 < WAIT:
        left = int(WAIT - (time.time() - t0))
        print(f"  剩余 {left}s", flush=True)
        time.sleep(min(120, left))
    print("\n── T0+12min 冷启动检查 ──")
    a1 = probe("A 无retention", "C4A", None, warm=False)
    b1 = probe("B 有retention", "C4B", "24h", warm=False)
    print("\n── 判据 ──")
    print(f"  A: {a0['rate']} -> {a1['rate']}  （塌到 0 说明默认 TTL 已过期）")
    print(f"  B: {b0['rate']} -> {b1['rate']}  （保持说明 retention 生效）")
    if b1["rate"] > 0.1 and a1["rate"] < 0.05:
        print("  ⇒ retention 有效，可以在 llm 里默认开启。")
    elif a1["rate"] < 0.05 and b1["rate"] < 0.05:
        print("  ⇒ 两组都塌：该字段被接受但没有延长缓存，记「不可用」。")
    else:
        print("  ⇒ 结果不明确，需要更长的等待或更大的样本。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
