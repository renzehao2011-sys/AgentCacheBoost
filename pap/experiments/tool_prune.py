"""tool_prune.py —— 工具清单剪枝：全量 vs 按任务选。

本机 protocol 只有 observe/act/verify 三个，且三个都真需要，砍了必掉质量 —— 测不出收益。
所以模拟真实仓库的规模：3 个真工具 + 9 个与本任务无关的工具。

注意这两组都**看得见同样的任务与同样的参考实现**，唯一差别是工具清单长短。
这样测的才是「工具噪声」本身，不是「给不给工具」。

判据（PLAN Sprint 2a）：剪枝后 PASS 不低于全量；注入工具数降 ≥50%。
"""
from __future__ import annotations

import json
import pathlib
import statistics
import sys

import ab
import prune_baseline as PB
import select_tools as ST

ROOT = pathlib.Path(__file__).resolve().parent
REPEATS = 5
BUDGET = 5000
MODEL = "deepseek-flash"

TOOLS = {
    "observe": {"desc_cn": "采集当前状态，返回结构化 observation 与 hash",
                "triggers": ["读", "查看", "现状", "观察", "采集"]},
    "act": {"desc_cn": "产出变更，默认产 diff，不产 apply",
            "triggers": ["改", "修改", "实现", "新增", "修复", "给出"]},
    "verify": {"desc_cn": "判定变更是否满足断言，返回 PASS 或 FAIL",
               "triggers": ["测试", "验证", "断言", "跑"]},
    "git_commit": {"desc_cn": "把工作区改动提交为一个 commit",
                   "triggers": ["提交", "commit"]},
    "deploy": {"desc_cn": "把构建产物发布到目标环境",
               "triggers": ["发布", "部署", "上线"]},
    "notify": {"desc_cn": "给指定用户发一条站内通知",
               "triggers": ["通知", "提醒"]},
    "search_web": {"desc_cn": "检索公开网页并返回摘要",
                   "triggers": ["搜索", "检索", "查资料"]},
    "http_get": {"desc_cn": "发起 HTTP GET 请求",
                 "triggers": ["请求", "接口", "http"]},
    "sql_query": {"desc_cn": "对只读副本执行 SQL 查询",
                  "triggers": ["查询", "sql", "数据库"]},
    "image_resize": {"desc_cn": "按尺寸缩放图片",
                     "triggers": ["图片", "缩放"]},
    "send_email": {"desc_cn": "发送邮件",
                   "triggers": ["邮件", "email"]},
    "cron_schedule": {"desc_cn": "登记一个定时任务",
                      "triggers": ["定时", "cron"]},
}

FULL = "\n".join(f"- {n}: {s['desc_cn']}" for n, s in sorted(TOOLS.items()))
BODY = PB.strip_to_contracts(PB.BASELINE)


def run(cond: str, block: str) -> list[dict]:
    rows = []
    for spec in ab.TASKS:
        task = ("修改 src/coupon.py 的 stack(price, coupons)。" + spec["spec"] +
                "\n现有内容：\n```python\n" + BODY + "```\n给出完整新内容。")
        user = task + "\n可用工具：\n" + block + "\n"
        for i in range(1, REPEATS + 1):
            r = ab._call("你输出代码，不解释。", user, BUDGET, MODEL)
            code = ab._extract_code(r["text"])
            ok, _ = ab._apply_and_test(spec, code) if code else (False, "")
            rows.append({"cond": cond, "task": spec["id"], "run": i,
                         "out": r["out"], "pass": ok})
            print(f"{cond} {spec['id']:12s} #{i} out={r['out']:4d} pass={'y' if ok else 'n'}",
                  flush=True)
    return rows


def main() -> int:
    probe = "修改 src/coupon.py 的 stack，给出完整新内容"
    picked = ST.select_or_all(probe, TOOLS)
    block = "\n".join(f"- {n}: {TOOLS[n]['desc_cn']}" for n in picked)
    print(f"── 选择器（示例任务）──\n  命中 {picked}，{len(picked)}/{len(TOOLS)} 个")
    print(f"  全量 {len(FULL)} 字节 → 剪枝 {len(block)} 字节")

    rows = run("全量12", FULL) + run("选中的", block)

    print("\n── 工具剪枝（coupon 6×5）──")
    print(f"{'条件':8s} {'工具数':>5} {'字节':>6} {'PASS':>8} {'out中位':>8} {'打满':>5}")
    stat = {}
    for cond, block_text, n in (("全量12", FULL, 12), ("选中的", block, len(picked))):
        sel = [r for r in rows if r["cond"] == cond]
        p = sum(x["pass"] for x in sel)
        om = statistics.median(x["out"] for x in sel)
        full = sum(1 for x in sel if x["out"] >= BUDGET)
        stat[cond] = {"n_tools": n, "bytes": len(block_text), "pass": p,
                      "total": len(sel), "med": om, "full": full}
        print(f"{cond:8s} {n:5d} {len(block_text):6d} {p:3d}/{len(sel)} {om:8.0f} {full:3d}/{len(sel)}")

    a, b = stat["全量12"], stat["选中的"]
    drop = (a["n_tools"] - b["n_tools"]) / a["n_tools"] * 100
    print("\n── 判据 ──")
    print(f"  注入工具数降 {drop:.0f}%（{a['n_tools']} → {b['n_tools']}）")
    print(f"  PASS {a['pass']}/{a['total']} → {b['pass']}/{b['total']}")
    ok = b["pass"] >= a["pass"] and drop >= 50
    print(f"  ⇒ {'成立：剪枝不掉质量' if ok else '不成立：选少了会掉质量，别剪'}")
    (ROOT / "results" / "tool_prune.json").write_text(
        json.dumps({"model": MODEL, "picked": picked, "stat": stat, "rows": rows},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
