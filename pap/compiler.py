"""compiler.py —— 自然语言 → IR。编译器要笨而稳：用 MiMo / ERNIE 档，不用主档。

输出 schema 见 protocol/v1.yaml 的 ir 段。编译器错了重编一次几乎不花钱；
执行体错了才真烧。所以抽取失败 → 重编，绝不把不确定性传给执行体。

人点 reject 时打的那句自然语言回流到这里，变成下次同类任务的 on_fail 约束。
运行久了，reject_log.jsonl 里就沉淀了本人的审查口味 —— 不可复制，优先级高于任何新功能。
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import time

import build_system as bs
import ledger

PROTO = bs.load_protocol()
IR = PROTO["ir"]
COMPILER_MODEL = next(m for m, q in PROTO["quirks"].items() if q.get("tier") == "compiler")

_PATH_RE = re.compile(r"[\w./\-]+\.(?:py|kt|kts|yaml|yml|json|md|ts|js)\b")
_L2_WORDS = ("发送", "发消息", "发邮件", "删除", "删掉", "rm ", "转账", "付款", "密钥", ".env",
             "系统级", "推送")

REJECT_LOG = pathlib.Path("reject_log.jsonl")


# ── 编译器核心 ────────────────────────────────────────────────

def compile_intent(task: str, *, readonly: bool = False, budget: dict | None = None) -> dict:
    """有损压缩 + 槽位填充。只填固定槽位，不解释、不扩写。"""
    paths = sorted({p for p in _PATH_RE.findall(task) if not p.startswith("http")})
    risk = _risk(task, readonly)
    intent = _intent(task)
    b = dict(PROTO["budget_defaults"])
    if budget:
        b.update(budget)
    sig = signature(task)
    constraint = latest_constraint(sig)

    accept = []
    if readonly:
        accept.append("grep 无写操作")
    m = re.search(r"pytest\s+([\w./\-]+\.py)", task)
    if m:
        accept.append(f"test:{m.group(1)} PASS")
    if "全绿" in task or "通过" in task or "PASS" in task:
        accept.append("exit_code == 0")
    if not accept:
        accept.append("exit_code == 0")

    return {
        "v": 1,
        "task": task[:2000],
        "intent": intent,
        "scope": {"paths": paths, "readonly": readonly or intent == "query"},
        "mandate": {
            "id": "mnt_" + hashlib.sha256(f"{sig}|{int(time.time() // 60)}".encode()).hexdigest()[:8],
            "issuer": IR["issuer"],
            "scope": {"paths": paths, "net": "deny", "fs": "readonly" if readonly else "readwrite"},
            "budget": {"tokens_out": b["tokens_out"], "steps": b["steps"], "wall_sec": b["wall_sec"]},
            "risk": risk,
            "ttl_sec": b["ttl_sec"],
            "revocable_by": ["ME", "watchdog"],
        },
        "accept": accept,
        "ctx": {"pinned": [f"hash:{_h(task)[:4]}"], "delta_only": True},
        "on_fail": constraint or "retry_once_then_ask",
        "compiled_by": COMPILER_MODEL,
        "signature": sig,
    }


def _h(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _intent(task: str) -> str:
    if any(w in task for w in ("查", "确认", "看看", "统计", "判断")):
        return "query"
    if any(w in task for w in ("验证", "跑测试", "verify")):
        return "verify"
    if any(w in task for w in ("交接", "交给")):
        return "handoff"
    return "mutate"


def _risk(task: str, readonly: bool) -> str:
    if any(w in task for w in _L2_WORDS):
        return "L2"
    return "L0" if readonly else "L1"


def signature(task: str) -> str:
    """任务指纹：剥掉路径与数字，保留意图骨架，用于聚类 reject 口味。"""
    s = _PATH_RE.sub("<PATH>", task)
    s = re.sub(r"\d+", "<N>", s)
    return _h(" ".join(s.split()))[:10]


# ── reject 回流 ───────────────────────────────────────────────


def reflow_reject(task: str, reason: str, log: pathlib.Path | None = None) -> dict:
    """人点 reject + 一句原因 → 编译成下次同类任务的 on_fail 约束。"""
    sig = signature(task)
    entry = {
        "t": int(time.time()), "signature": sig, "task": task[:120],
        "reason": reason[:160],
        "constraint": _reason_to_constraint(reason),
    }
    p = log or REJECT_LOG
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
    return entry


def _reason_to_constraint(reason: str) -> str:
    r = reason.strip()
    if any(w in r for w in ("太大", "范围", "拆", "一次改太多")):
        return "narrow_to_one_file"
    if any(w in r for w in ("没测", "测试", "验证不了", "没跑")):
        return "verify_first"
    if any(w in r for w in ("风格", "命名", "别动", "不要改")):
        return "respect_local_style"
    if any(w in r for w in ("删", "危险", "发送", "回滚不了")):
        return "degrade_to_readonly"
    return "retry_once_then_ask"


def latest_constraint(sig: str, log: pathlib.Path | None = None) -> str | None:
    p = log or REJECT_LOG
    if not p.exists():
        return None
    hit = None
    for ln in p.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if d.get("signature") == sig:
            hit = d.get("constraint")
    return hit


def compile_and_record(conn, task: str, **kw) -> dict:
    ir = compile_intent(task, **kw)
    ledger.record_run(conn, intent=ir["intent"], mandate_id=ir["mandate"]["id"],
                      tokens_in=len(task) // 4 + 40, tokens_out=90,
                      hit_rate=0.0, verify="IR", slot="-", model=ir["compiled_by"], kind="compile")
    return ir
