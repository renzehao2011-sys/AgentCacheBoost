#!/usr/bin/env python3
"""A 类验收 —— 引擎对一个真问题产出四条报告，三条检查判定。

这一版只做**一件真事**：拿两次真实运行的对照数据，判断「是能力问题还是机制问题」，
产出 scope / function / boundary / cost 四条报告，再用三条检查判它是否合格。

不做的：不接模型、不做通用框架化。先验「四条报告这个协议在这里落不落得下来」。
"""
import sys

QUESTION = "加改动范围检查后，g16 从 2/3 掉到 1/3 —— 是能力问题，还是机制问题？"

# 真数据：两次运行（后端日志，见 README 0.40 / 0.41 同批次）
BEFORE = {"pass": 2, "total": 3, "turns": [4, 5, 6], "bad_source": 0, "guard": "无"}
AFTER = {"pass": 1, "total": 3, "turns": [6, 6, 6], "bad_source": 2, "guard": "三道"}


def frame(question, before, after):
    """框架化：把数字差归因到能力 / 机制 / 测试设计。"""
    dp = after["pass"] - before["pass"]
    dbs = after["bad_source"] - before["bad_source"]
    dturn = (sum(after["turns"]) / 3) - (sum(before["turns"]) / 3)
    reasons = []
    if dbs > 0:
        reasons.append(f"新增 {dbs} 次 bad_source：检查确实触发")
    if dturn > 0.5:
        reasons.append(f"平均轮次 {sum(before['turns'])/3:.1f}→{sum(after['turns'])/3:.1f}：检查吃掉了余量")
    # 先判「有没有差异」——两次完全一样时，任何归因都是编的。
    if dp == 0 and dbs == 0 and abs(dturn) < 0.5:
        kind = "无差异（数据不足以判定）"
    elif dbs > 0 and dturn > 0.5:
        kind = "机制（检查引入的开销）"
    elif dbs > 0:
        kind = "机制（检查触发，但未额外耗时）"
    elif dp < 0:
        kind = "能力（或采样波动）"
    else:
        kind = "能力提升"
    return {"delta_pass": dp, "delta_bad_source": dbs, "delta_turns": round(dturn, 1),
            "reasons": reasons, "kind": kind}


def report(fr):
    """四条报告。缺一条就不合格。"""
    return {
        "scope": f"判一件事：g16 的 2/3→1/3 归因。判的是这批样本，不是全部任务。",
        "function": f"归因={fr['kind']}。依据：{'；'.join(fr['reasons']) or '无差异'}。",
        "boundary": "没判：这个结论能否推广到 g05/g11/g12（样本各 3 次，不够）。没判：检查在 max_turns 更大时是否仍负收益。",
        "cost": f"两次 × 3 = 6 次模型调用；报告 4 条；数据来自已有日志，本次 0 次新调用。",
    }


def check(rp, fr):
    """三条检查。返回 (通过, 失败项)。"""
    fails = []
    # 1. 四条必须有
    need = {"scope", "function", "boundary", "cost"}
    miss = need - set(rp)
    if miss:
        fails.append(f"缺 {sorted(miss)}")
    if any(not rp.get(k, "").strip() for k in need):
        fails.append("有空的条目")
    # 2. drift=0：报告里不许出现任务无关的键
    extra = set(rp) - need
    if extra:
        fails.append(f"多了 {sorted(extra)}")
    # 3. 信封非空 + boundary 必须真的写了没判什么
    if "没判" not in rp.get("boundary", ""):
        fails.append("boundary 没写「没判什么」")
    if len(rp.get("boundary", "")) < 30:
        fails.append("boundary 过短，等于没写")
    return (not fails), fails


def self_test():
    """反证：喂一条与 QUESTION 无关的输入，应当判成「能力之外的噪声」而不是硬套机制。"""
    a = {"pass": 2, "total": 3, "turns": [4, 4, 4], "bad_source": 0}
    b = {"pass": 2, "total": 3, "turns": [4, 4, 4], "bad_source": 0}   # 完全没变化
    fr = frame("", a, b)
    return fr["kind"].startswith("无差异"), fr


def main():
    print(f"问题：{QUESTION}\n")
    fr = frame(QUESTION, BEFORE, AFTER)
    print(f"[框架化] {fr['kind']}")
    for r in fr["reasons"]:
        print(f"         · {r}")
    print()

    rp = report(fr)
    for k in ("scope", "function", "boundary", "cost"):
        print(f"[{k}] {rp[k]}\n")

    ok, fails = check(rp, fr)
    print(f"[三条检查] {'通过' if ok else '失败'}")
    for f in fails:
        print(f"  ✗ {f}")

    # 反证：如果这条也能「通过」，说明检查是纸糊的
    st_ok, st_fr = self_test()
    print(f"[反证] 无变化输入 → 判成「{st_fr['kind']}」{'（合理）' if st_ok else '（错判！检查是纸糊的）'}")
    return 0 if (ok and st_ok) else 1


if __name__ == "__main__":
    sys.exit(main())
