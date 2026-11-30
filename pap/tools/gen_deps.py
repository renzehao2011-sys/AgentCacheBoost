#!/usr/bin/env python3
"""从仓内实际 import 关系生成依赖图（mermaid + ascii）。不写设计意图，只画真边。"""
import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent  # 脚本在 tools/，项目根在上一层
LAYERS = {
    "build_system": "L0", "envelope": "L0",
    "compiler": "L1", "router": "L1", "session": "L1",
    "runner": "L2", "executor": "L2", "code_anchors": "L2", "llm": "L2", "runner_dual": "L2",
    "store": "L3", "claims": "L3", "ledger": "L3", "progress": "L3",
    "audit": "L3", "handoff": "L3", "notify": "L3",
    "select_tools": "L4", "skel_quality": "L4", "reasoning_growth": "L4",
    "pipeline": "L5", "regress": "L5", "gate_selfcheck": "L5", "step_run": "L5",
}
ORDER = ["L0", "L1", "L2", "L3", "L4", "L5"]


def scan():
    edges = {}
    for f in sorted(ROOT.glob("*.py")):
        mod = f.stem
        if mod not in LAYERS:
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        deps = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                base = node.module.split(".")[0]
                if base in LAYERS:
                    deps.add(base)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    if a.name in LAYERS:
                        deps.add(a.name)
        edges[mod] = deps - {mod}
    return edges


def mermaid(edges):
    out = ["```mermaid", "graph TD"]
    for layer in ORDER:
        mods = [m for m in edges if LAYERS[m] == layer]
        for i, m in enumerate(mods):
            if i == 0:
                out.append(f'    subgraph {layer}')
            out.append(f"        {m}[{m}]")
            if i == len(mods) - 1:
                out.append("    end")
    for m, deps in sorted(edges.items()):
        for d in sorted(deps):
            out.append(f"    {d} --> {m}")
    out.append("```")
    return "\n".join(out)


def ascii_graph(edges):
    """自底向上：谁被谁依赖。"""
    rev = {}
    for m, deps in edges.items():
        for d in deps:
            rev.setdefault(d, set()).add(m)
    lines = []
    for layer in ORDER:
        mods = sorted(m for m in edges if LAYERS[m] == layer)
        if not mods:
            continue
        lines.append(f"[{layer}]")
        for m in mods:
            users = sorted(rev.get(m, []))
            lines.append(f"  {m:<20} ← {', '.join(users) if users else '（入口，无人依赖）'}")
        lines.append("")
    return "\n".join(lines)


# 刻意保留的越层依赖：Watchdog 判 drift 必须读 claims/ledger/store，
# 硬拆会把 dispatch 变成空壳。只保留这三条，新增即视为回归。
INTENTIONAL = {
    ("router", "claims"), ("router", "ledger"), ("router", "store"),
}


def violations(edges):
    """同层或反向依赖（高层被低层依赖）都算可疑，L0 被依赖是正常的。"""
    bad = []
    for m, deps in edges.items():
        for d in deps:
            if ORDER.index(LAYERS[d]) > ORDER.index(LAYERS[m]):
                if (m, d) in INTENTIONAL:
                    continue
                bad.append(f"{m}({LAYERS[m]}) 依赖了更高层 {d}({LAYERS[d]})")
    return bad


def main():
    edges = scan()
    doc = ["# 模块依赖图（自动生成）", "",
           f"由 `tools/gen_deps.py` 扫描仓内实际 `import` 生成，{len(edges)} 个模块。",
           "不是设计意图 —— 谁 import 谁，就是谁依赖谁。", "",
           "## 一、分层 × 反向索引（谁在用我）", "", "```", ascii_graph(edges), "```", "",
           "## 二、依赖图", "", mermaid(edges), ""]
    bad = violations(edges)
    doc += ["## 三、层序检查", ""]
    kept = [f"- `{m}` → `{d}`（{LAYERS[d]}）：Watchdog 判 drift 要读，刻意保留"
            for (m, d) in sorted(INTENTIONAL) if d in edges.get(m, ())]
    if bad:
        doc += ["**发现未登记的越层依赖**（新增即回归）：", ""] + [f"- {b}" for b in bad]
    else:
        doc += ["无未登记的越层依赖。"]
    if kept:
        doc += ["", "### 刻意保留（不算债务）", ""] + kept
    (ROOT / "docs" / "DEPENDENCY.md").write_text("\n".join(doc) + "\n", encoding="utf-8")
    print(f"生成 docs/DEPENDENCY.md：{len(edges)} 模块，{sum(len(v) for v in edges.values())} 条边")
    if bad:
        print("⚠ 越层依赖：")
        for b in bad:
            print("  " + b)
    return 0


if __name__ == "__main__":
    sys.exit(main())
