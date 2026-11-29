"""prune_baseline.py —— 剪仓库注释/docstring 省多少上下文，伤不伤质量。

PLAN.md Sprint 1 第三项。协议里 v_lean 只处理 **system** 侧（686B），
从没处理过 **仓库侧** —— 而真实仓库里注释和 docstring 往往占三成以上。
注意：context pack 的 hashes_intact 依赖文件 hash 稳定，剪枝必须发生在 snapshot 之前。

三档，同一批 coupon 6 任务 × 3 次：

  L0 原文          带 docstring + 注释 + 类型注解
  L1 删注释行      docstring / 注解 / 结构全留，零语义风险
  L2 只留代码      ast 去 docstring + unparse（注释、格式、注解、空行一并丢）

判据（PLAN 已定）：L1 通过率 ≥ L0 的 90% ⇒ 零语义风险的剪枝安全，可进协议。
L2 另算：若 L2 掉得多，说明「只留代码」这种激进的剪枝会伤语义，协议只收 L1。
"""
from __future__ import annotations

import ast
import json
import pathlib
import statistics
import sys

import ab

ROOT = pathlib.Path(__file__).resolve().parent
BUDGET = 5000
REPEATS = 3
MODEL = "deepseek-flash"
SYSTEM = "你输出代码，不解释。"

BASELINE = '''"""优惠券叠加结算。

规则按顺序应用：amount → pct → threshold，最后套上限 cap。
"""
from __future__ import annotations

MAX_RESULT = 1000   # 内部上限，防止 pct 叠乘溢出


def stack(price: int, coupons: list[dict]) -> int:
    """按顺序应用优惠券，返回最终价格。

    全程整数运算；pct 用 // 向下取整，不用 round。

    参数:
        price: 原始价格（元）
        coupons: [{'type': 'amount'|'pct'|'threshold'|'cap', 'value': 数值, ...}]
    返回:
        int，不会小于 0
    """
    total = price
    for c in coupons:
        t = c["type"]
        v = c.get("value", 0)
        if t == "amount":
            total -= v                          # 满减：减固定额
        elif t == "pct":
            total = total * (100 - v) // 100    # 折扣：整数向下取整
        elif t == "threshold":
            if total >= c.get("min", 0):        # 门槛券：够线才减
                total -= v
        elif t == "cap":
            total = min(total, v)               # 上限：不超过 v
        total = max(0, total)      # 兜住负数
    return int(total)
'''


def strip_comments(src: str) -> str:
    """删整行注释和行尾注释，字符串里的 # 不动。

    第一版只删整行注释，基线里注释几乎都在行尾，L1 只省了 1 字节 —— 等于没测。
    """
    out: list[str] = []
    for ln in src.splitlines():
        buf: list[str] = []
        q = None
        for ch in ln:
            if q:
                buf.append(ch)
                if ch == q:
                    q = None
            elif ch in "\"'":
                q = ch
                buf.append(ch)
            elif ch == "#":
                break
            else:
                buf.append(ch)
        text = "".join(buf).rstrip()
        if text.strip():
            out.append(text)
    return "\n".join(out) + "\n"


def strip_all(src: str) -> str:
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = list(node.body)
            if body and isinstance(body[0], ast.Expr):
                val = body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree) + "\n"


# 决定语义的约定：单位、取整、顺序、边界。0.9 的教训——这些句子一旦剪没，
# 模型会把 reasoning 花在替规格做裁决上（实测 949 → 5000）。
KEEP_WORDS = ("整数", "//", "round", "元", "分", "顺序", "→", "不低于",
              "不超过", "向下取整", "上限", "≥")


def strip_to_contracts(src: str) -> str:
    """只留约定句，解释性文字和注释一律删。

    与 strip_all 的差别：docstring 不是整体丢弃，而是逐句筛——
    含单位 / 取整 / 顺序 / 边界的句子留下，其余丢掉。
    """
    import re as _re
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = list(node.body)
            if not body or not isinstance(body[0], ast.Expr):
                continue
            val = body[0].value
            if not (isinstance(val, ast.Constant) and isinstance(val.value, str)):
                continue
            sents = [x.strip() for x in _re.split(r"(?<=[。；\n])", val.value) if x.strip()]
            keep = [x for x in sents if any(k in x for k in KEEP_WORDS)]
            if keep:
                val.value = " / ".join(keep)
            else:
                node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree) + "\n"


def run(level: str, body: str) -> list[dict]:
    rows = []
    for spec in ab.TASKS:
        nl = ("修改 src/coupon.py 的 stack(price, coupons)。" + spec["spec"] +
              "\n现有内容：\n```python\n" + body + "```\n给出完整新内容。")
        for i in range(1, REPEATS + 1):
            r = ab._call(SYSTEM, nl, BUDGET, MODEL)
            code = ab._extract_code(r["text"])
            ok, why = ab._apply_and_test(spec, code) if code else (False, "empty")
            rows.append({"level": level, "task": spec["id"], "run": i,
                         "tokens_out": r["out"], "pass": ok,
                         "code_chars": len(code or "")})
            print(f"{level} {spec['id']:12s} #{i} out={r['out']:4d} pass={'y' if ok else 'n'}",
                  flush=True)
    return rows


def main() -> int:
    variants = {"L0_原文": BASELINE,
                "L1_删注释": strip_comments(BASELINE),
                "L2_只代码": strip_all(BASELINE),
                "L3_留约定": strip_to_contracts(BASELINE)}
    print("── 变体体积 ──")
    for k, v in variants.items():
        print(f"  {k:10s} {len(v):5d} 字节  {len(v.splitlines()):3d} 行")
    rows = []
    for k, v in variants.items():
        rows += run(k, v)

    print("\n── 剪枝基线（coupon 6×3）──")
    print(f"{'档位':10s} {'上下文':>7} {'tokens_out 中位':>14} {'PASS':>7} {'出码字数中位':>12}")
    stat = {}
    for k, v in variants.items():
        sel = [r for r in rows if r["level"] == k]
        p = sum(x["pass"] for x in sel)
        om = statistics.median(x["tokens_out"] for x in sel)
        cm = statistics.median(x["code_chars"] for x in sel)
        stat[k] = {"ctx": len(v), "pass": p, "n": len(sel), "out": om, "code": cm}
        print(f"{k:10s} {len(v):7d} {om:14.0f} {p:3d}/{len(sel)} {cm:12.0f}")

    l0, l1, l2 = stat["L0_原文"], stat["L1_删注释"], stat["L2_只代码"]
    l3 = stat["L3_留约定"]
    print("\n── 判据 ──")
    save1 = (l0["ctx"] - l1["ctx"]) / l0["ctx"] * 100
    save2 = (l0["ctx"] - l2["ctx"]) / l0["ctx"] * 100
    print(f"  L1 省上下文 {save1:.0f}%，PASS {l0['pass']}/{l0['n']} → {l1['pass']}/{l1['n']}")
    print(f"  L2 省上下文 {save2:.0f}%，PASS {l0['pass']}/{l0['n']} → {l2['pass']}/{l2['n']}")
    if l1["pass"] >= l0["pass"] * 0.9:
        print(f"  ⇒ L1 安全：省 {save1:.0f}% 上下文不掉质量，写进协议。")
    else:
        print("  ⇒ L1 也不安全，剪枝这条路要重新算。")
    if l2["pass"] < l0["pass"] * 0.9:
        print("  ⇒ L2 激进剪枝掉了质量，协议只收 L1，不收 L2。")
    else:
        print("  ⇒ L2 也不掉，可考虑更激进。")
    (ROOT / "results" / "prune_baseline.json").write_text(
        json.dumps({"model": MODEL, "stat": stat, "rows": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
