"""probe_ceiling.py —— 可测性探针：先花 2 次，决定要不要花 30 次。

本轮 v4-pro 在 8K 预算下 B 仍有 40% 截断、ACCEPT 100% 截断，
说明「载体效应」可能在这条链路上根本观测不到。等长改造会把 B 的输入加长，
很可能让两组一起撞上预算上限 —— 那只是把「全截断」从一个组扩到两个组。

所以先探顶：
  T2 任务，B 与 ACCEPT 各 1 次，预算先试 16000，模型拒绝则退到 8192。
判据：
  两次都不截断 → 预算能解开，等长实验值得跑；
  任一仍 finish=length → 停，结论写「v4-pro 链路无法观测载体效应」，不再扩样本。
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

import accept_probe as A
import ab
import build_system as bs
import granularity as G

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODEL = "deepseek-v4-pro"
FIRST, FALLBACK = 16000, 8192


def call(system: str, user: str, max_tokens: int) -> dict:
    base = os.environ.get("PAP_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    key = os.environ["PAP_API_KEY"]
    body = json.dumps({"model": MODEL,
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": user}],
                       "max_tokens": max_tokens, "temperature": 0}, ensure_ascii=False).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=600) as r:
        d = json.loads(r.read().decode())
    u, ch = d.get("usage", {}), d["choices"][0]
    return {"text": ch["message"].get("content") or "",
            "finish": ch.get("finish_reason"),
            "reasoning": (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0),
            "out": u.get("completion_tokens", 0)}


def main() -> int:
    system = bs.build_system("v_lean").decode("utf-8")
    spec = ab.TASKS[1]                                  # T2_threshold
    pairs = [("B", G.coupon_task(spec, "B")), ("ACCEPT", A.coupon_task(spec))]
    out = []
    budget = FIRST
    for name, task in pairs:
        t0 = time.time()
        try:
            r = call(system, task, budget)
        except urllib.error.HTTPError as exc:
            msg = exc.read()[:300]
            print(f"{name}: 预算 {budget} 被拒 HTTP {exc.code} {msg!r} → 退到 {FALLBACK}")
            budget = FALLBACK
            r = call(system, task, budget)
        code = ab._extract_code(r["text"])
        ok, why = ab._apply_and_test(spec, code) if code else (False, "empty")
        row = {"cond": name, "budget": budget, "finish": r["finish"],
               "reasoning": r["reasoning"], "out": r["out"],
               "code": bool(code), "pass": ok, "sec": round(time.time() - t0, 1)}
        out.append(row)
        print(f"{name:7s} budget={budget} finish={r['finish']:7s} "
              f"reasoning={r['reasoning']:5d} out={r['out']:5d} "
              f"code={'y' if code else 'n'} pass={'y' if ok else 'n'} {row['sec']}s", flush=True)
    truncated = [r["cond"] for r in out if r["finish"] == "length"]
    print("\n── 步骤 0 判据 ──")
    if truncated:
        print(f"  仍截断：{truncated} ⇒ 停。结论：v4-pro 链路无法观测载体效应，不进产品、不扩样本。")
        verdict = "untestable"
    else:
        print("  两次都不截断 ⇒ 预算能解开，等长实验值得跑。")
        verdict = "testable"
    (ROOT / "probe_ceiling.json").write_text(
        json.dumps({"verdict": verdict, "rows": out}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
