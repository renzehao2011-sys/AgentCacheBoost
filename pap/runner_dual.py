"""runner_dual.py —— 双通道：动作走原生 tool_call，信封只管交接。

对照 `runner.py`（单通道：一切压进信封）。单通道在七次真实轨迹里 0/3，
且表现为「格式合规的空转」；这个文件用来检验那是不是我封出来的伪果。

通道划分：
  动作通道  tool_call(observe/act/verify) → 执行体按 allowlist + L2 清单执行
  交接通道  轮末一份三区信封（s/next/verify/delta/note），不承载动作

L2 一律只出 diff 不落地；allowlist 外直接 denied，不询问。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import build_system as bs
import envelope as E
import executor
import runner  # 复用 extract_code / _safe_env / _lines

TOOL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
JSON_TOOL_RE = re.compile(r"```json\s*\n\s*(\{\s*\"(?:name|tool)\".*?\})\s*```", re.S)


@dataclass
class Step:
    n: int
    kind: str                  # tool | handoff | empty
    tool: str = ""
    detail: str = ""


@dataclass
class DResult:
    steps: list[Step] = field(default_factory=list)
    verify: str = "FAIL(E_NO_RUN)"
    tools_used: list[str] = field(default_factory=list)
    handoffs: int = 0
    denied: int = 0
    aborted: str = ""

    @property
    def ok(self) -> bool:
        return self.verify.startswith("PASS")

    def line(self) -> str:
        return (f"steps={len(self.steps)} tools={self.tools_used} handoffs={self.handoffs} "
                f"denied={self.denied} verify={self.verify}"
                + (f" abort={self.aborted}" if self.aborted else ""))


def parse_tools(text: str) -> list[tuple[str, dict]]:
    out = []
    for pat in (TOOL_RE, JSON_TOOL_RE):
        for m in pat.finditer(text):
            try:
                obj = json.loads(m.group(1))
            except json.JSONDecodeError:
                continue
            name = obj.get("name") or obj.get("tool") or ""
            args = obj.get("arguments") or obj.get("args") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if name:
                out.append((name, args if isinstance(args, dict) else {}))
    return out


def _exec(worker: executor.Worker, name: str, args: dict, test_path: str) -> tuple[str, str, str]:
    """返回 (回填文本, 工具名, 校验串)。执行体是唯一能碰文件的地方。"""
    if name == "observe":
        o = worker.observe(args.get("target", ""))
        return (f'obs {o.target} -> {json.dumps({"sha": o.sha, "size": o.size, "exists": o.exists})}',
                name, "")
    if name == "verify":
        v, detail = worker.verify(args.get("test") or test_path)
        return f"verify -> {v} ({detail})", name, v
    if name == "act":
        target = args.get("target", "")
        content = args.get("content") or args.get("payload") or ""
        if not content:
            code = runner.extract_code(content or "")
            return f"act {target} -> rejected: 缺完整文件内容", name, ""
        try:
            r = worker.act(target, content, dry_run=False)
        except PermissionError:
            return f"act {target} -> denied: 不在 allowlist", name, ""
        if r.get("reason") == "L2 需人工点头":
            return f"act {target} -> held: L2 需人工点头，已产 diff", name, ""
        return f"act {target} -> applied {r.get('stat')} hash={r.get('hash')}", name, ""
    return f"unknown tool {name} -> rejected", name, ""


def drive(*, root: str | Path, task: str, ir: dict, mandate: dict, slot: str,
          call, test_path: str, model: str = "deepseek-flash", max_turns: int = 8,
          budget: int = 5000) -> DResult:
    root = Path(root)
    worker = executor.Worker(root, mandate)
    system = bs.build_system(slot).decode("utf-8")
    res = DResult()
    log: list[str] = []
    empty = 0
    passed = False

    for n in range(1, max_turns + 1):
        user = bs.build_user({**ir, "task": task})
        if log:
            user += "\n# 工具结果\n" + "\n".join(log[-6:])
        out = call(system, user, budget)
        text = out.get("text", "")

        tools = parse_tools(text)
        if tools:
            env = runner._safe_env(text)          # 同一轮里给了信封也算数
            for name, args in tools:
                fb, tool, verdict = _exec(worker, name, args, test_path)
                log.append(fb)
                res.steps.append(Step(n, "tool", tool, fb[:60]))
                res.tools_used.append(tool)
                if "denied" in fb or "rejected" in fb:
                    res.denied += 1
                if verdict:
                    res.verify = verdict
            empty = 0
            if env is not None and env.verify.upper().startswith("PASS"):
                res.handoffs += 1
                return res
            if res.verify.startswith("PASS"):
                # 校验通过但还没交信封：交接通道必须走完，否则这一轮没有可读的收尾
                if passed:
                    empty += 1
                    if empty >= 3:
                        res.aborted = "E_NO_HANDOFF"
                        res.verify = "FAIL(E_NO_HANDOFF)"
                        return res
                passed = True
                log.append("verify PASS：本任务已完成，不要再改文件，直接输出交接信封")
            continue

        env = runner._safe_env(text)
        if env is None:
            empty += 1
            res.steps.append(Step(n, "empty", detail="既无 tool_call 也无信封"))
            if empty >= 3:
                res.aborted = "E_NO_CHANNEL"
                res.verify = "FAIL(E_NO_CHANNEL)"
                return res
            continue

        res.handoffs += 1
        res.steps.append(Step(n, "handoff", detail=f"s={env.s} verify={env.verify}"))
        v, _detail = worker.verify(test_path)     # 轮末校验以执行体为准，不信自报
        res.verify = v
        if v.startswith("PASS") or env.s == "need":
            return res
        empty += 1
        if empty >= 3:
            res.aborted = "E_EMPTY_HANDOFF"
            res.verify = "FAIL(E_EMPTY_HANDOFF)"
            return res

    if not res.aborted:
        res.aborted = "E_MAX_TURNS"
    return res
