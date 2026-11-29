"""cache_probe.py —— 前缀命中率的结构实验。

要问的问题：0.93+ 命中是「协议带来的」，还是「system 占输入比例带来的」？
拆成三个可分离的阶段：

  P1 同一 system + 同一 user 连打 3 次   → 命中率上限（完全命中能到多少）
  P2 同一 system + 5 个不同 user        → 命中率 ≈ system 占 input 的比例
  P3 同一 system + 长 user（带上下文）  → 命中率被稀释多少

每个阶段都打印 prompt_cache_hit_tokens / prompt_tokens，不做任何估算。
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import json
import os
import time
import urllib.request

import build_system as bs

MODEL = os.environ.get("PAP_PROBE_MODEL", "deepseek-flash")


def call(system: str, user: str, max_tokens: int = 48, timeout: int = 120) -> dict:
    base = os.environ.get("PAP_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    key = os.environ["PAP_API_KEY"]
    body = json.dumps({"model": MODEL,
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": user}],
                       "max_tokens": max_tokens, "temperature": 0}, ensure_ascii=False).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + key})
    last = None
    for i in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read().decode())
            break
        except Exception as exc:
            last = exc
            time.sleep(2 + 3 * i)
    else:
        raise SystemExit(f"探测失败，暴露实际报错：{last!r}")
    u = d["usage"]
    return {"hit": u.get("prompt_cache_hit_tokens", 0), "miss": u.get("prompt_cache_miss_tokens", 0),
            "total": u.get("prompt_tokens", 0), "out": u.get("completion_tokens", 0)}


def row(tag: str, r: dict) -> str:
    rate = r["hit"] / r["total"] if r["total"] else 0.0
    return (f"{tag:26s} in={r['total']:5d} hit={r['hit']:5d} miss={r['miss']:4d} "
            f"命中率={rate:.3f} out={r['out']}")


PRICE = {"hit": 0.02, "miss": 0.2, "out": 2.0}


def cost(hit: int, miss: int, out: int) -> float:
    return hit / 1e6 * PRICE["hit"] + miss / 1e6 * PRICE["miss"] + out / 1e6 * PRICE["out"]


def real_user(i: int) -> str:
    """模拟真实一轮：任务正文 + mandate + 少量 delta（约 300 token）。"""
    import compiler
    task = (f"第{i}个任务：修改 src/mod_{i}.py 的 handle() 使空输入返回默认值，"
            f"验收 pytest tests/test_mod_{i}.py 全绿；不许动其它文件。")
    ir = compiler.compile_intent(task)
    return bs.build_user({**ir, "accept": [f"test:tests/test_mod_{i}.py PASS", "exit_code == 0"]})


def matrix() -> int:
    """2 个槽 × 2 种 user 规模：命中率与 10 跳累计成本。"""
    print(f"{'槽':10s} {'systemB':>8} {'user':>6} {'in':>6} {'hit':>6} {'miss':>5} "
          f"{'命中率':>6} {'单跳元':>9} {'10跳元':>9}")
    summary = []
    for slot in ("v_project", "v_rich"):
        system = bs.build_system(slot).decode("utf-8")
        nbytes = len(system.encode())
        for kind, mk in (("短", lambda i: f"只回答数字：{i}+1=?"), ("真实", real_user)):
            hits, misses, total, outs = [], [], [], []
            for i in range(3):
                r = call(system, mk(i))
                hits.append(r["hit"]); misses.append(r["miss"])
                total.append(r["total"]); outs.append(r["out"])
            hit, miss = hits[-1], misses[-1]          # 稳定态取最后一跳
            tot = total[-1]
            c1 = cost(hit, miss, outs[-1])
            # 10 跳：首跳付全量 miss，之后每跳按稳定态
            c10 = cost(0, total[0], outs[0]) + 9 * c1
            rate = hit / tot if tot else 0
            print(f"{slot:10s} {nbytes:8d} {kind:>6} {tot:6d} {hit:6d} {miss:5d} "
                  f"{rate:6.3f} {c1:9.6f} {c10:9.6f}")
            summary.append((slot, kind, rate, c10))
    print("\n读法：命中率 = 该 system 在真实请求里的实际贡献；10 跳元 = 同前缀被复用 10 次的累计成本。")
    return 0


def main() -> int:
    system = bs.build_system("v_project").decode("utf-8")
    print(f"system {len(system.encode())}B | model {MODEL}")
    sys_tok_est = len(system) // 2
    print(f"（粗估 system ≈ {sys_tok_est} token，按中英混排每字约 0.5-0.7 token）\n")

    print("── P1 同一 user 连打 3 次：命中率上限 ──")
    u1 = "只回答一个数字：1+1=?"
    for i in range(3):
        print(" ", row(f"P1 第{i+1}次", call(system, u1)))

    print("\n── P2 同一 system + 5 个不同 user：命中率 ≈ system 占比 ──")
    for i in range(5):
        u = f"只回答一个数字：{i+2}+1=?"
        print(" ", row(f"P2 user#{i+1}", call(system, u)))

    print("\n── P3 同一 system + 长 user（塞 3000 字上下文）：被稀释多少 ──")
    long_ctx = ("以下是项目背景，请忽略内容只回答最后一个数字。\n"
                + ("项" * 1500) + "\n2+2=?")
    for i in range(2):
        print(" ", row(f"P3 第{i+1}次", call(system, long_ctx)))

    print("\n读法：P2 的命中率就是你 system 在真实请求里的实际贡献；"
          "P1>P2 说明命中靠「同一前缀重复」，不靠 system 大小。")
    return 0



def series(slot: str = "v_lean", n: int = 6) -> int:
    """同一对话连打 n 跳，逐跳看命中率，并把首条单独拎出来。

    C1 要回答的：之前的 0.496/0.763 到底是被「首条必然 0%」拉低的，还是真的低。
    新对话第一条没有前缀可匹配，0% 是数学必然 —— 把它算进平均值等于用错误的尺子量。

    注意 user 每跳都变（模拟真实推进），system 不变 —— 这正是 agentic session 的形态。
    """
    system = bs.build_system(slot).decode("utf-8")
    print(f"── {slot}：同对话 {n} 跳（system 不变，user 每跳变化）──")
    print(f"{'跳':>3} {'in':>6} {'hit':>6} {'miss':>5} {'命中率':>7} {'累计成本元':>10}")
    rows, cum = [], 0.0
    for i in range(n):
        r = call(system, real_user(i))
        rate = r["hit"] / r["total"] if r["total"] else 0.0
        cum += cost(r["hit"], r["miss"], r["out"])
        rows.append((i, r, rate, cum))
        print(f"{i+1:3d} {r['total']:6d} {r['hit']:6d} {r['miss']:5d} {rate:7.3f} {cum:10.6f}")
    first = rows[0][2]
    rest = [x[2] for x in rows[1:]]
    avg_all = sum(x[2] for x in rows) / len(rows)
    avg_rest = sum(rest) / len(rest) if rest else 0.0
    print(f"\n  首条 {first:.3f}（必然为 0，不进分母）")
    print(f"  后续 {len(rest)} 跳均值 {avg_rest:.3f}（{min(rest):.3f}–{max(rest):.3f}）")
    print(f"  若把首条算进去：{avg_all:.3f} —— 这就是旧读数的口径误差来源")
    print(f"  {n} 跳累计 {cum:.6f} 元；按旧口径每跳成本会被高估 {(avg_all and (avg_rest - avg_all) / avg_all * 100):.0f}%")
    return 0


def main_cli() -> int:
    import sys
    if "--matrix" in sys.argv:
        return matrix()
    for a in sys.argv[1:]:
        if a.startswith("--series"):
            slot = a.split("=", 1)[1] if "=" in a else "v_lean"
            return series(slot)
    return main()


if __name__ == "__main__":
    raise SystemExit(main_cli())
