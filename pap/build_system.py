"""build_system() —— 字节级冻结的前缀构造器。

红线 1：同样输入 → 字节相同的输出。
禁止出现 datetime.now() / random / 未排序 dict / 绝对路径 / 用户名 / 环境变量读取。
任何对这些的引入都会被 assert_prefix_safe() 与 test_system_bytes_stable.py 拦下。

system 段 = control_law + slot + envelope 规格 + tools schema。
mandate / ttl / tokens_used 一律不进 system 段（见 build_user / assemble）。
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re

import yaml

HERE = pathlib.Path(__file__).resolve().parent
PROTOCOL_PATH = HERE / "protocol" / "v1.yaml"

SLOTS: tuple[str, ...] = ()   # 由 protocol.slots.order 填充（见文件末）

# 惩罚性扫描：这些模式出现在 system 段即代表前缀会被打穿
FORBIDDEN = (
    re.compile(r"\d{4}-\d{2}-\d{2}"),
    re.compile(r"\d{2}:\d{2}:\d{2}"),
    re.compile(r"(?<![0-9a-f])[0-9a-f]{32,}"),  # 随机 uuid/hex id
    re.compile(r"/root/|/home/|/storage/|/Users/|[A-Za-z]:\\\\"),
    re.compile(r"sk-[A-Za-z0-9]"),
    re.compile(r"request_id"),
)

_cache: dict[str, tuple[int, dict]] = {}


def load_protocol(path: pathlib.Path | str | None = None) -> dict:
    """按文件内容缓存；同内容 → 同 dict（排序后的读视图）。"""
    p = pathlib.Path(path) if path else PROTOCOL_PATH
    key = str(p)
    stamp = p.stat().st_mtime_ns
    hit = _cache.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    with p.open("r", encoding="utf-8") as fh:
        proto = yaml.safe_load(fh)
    _cache[key] = (stamp, proto)
    return proto


def _sorted_json(obj) -> str:
    """锁死字节：sort_keys + 固定分隔符 + 不做 ascii 转义。"""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def render_tools(proto: dict) -> str:
    tools = proto.get("tools", {})
    lines = []
    for name in sorted(tools):  # 显式排序，不依赖插入序
        spec = tools[name]
        args = spec.get("args", {})
        lines.append(f"- {name}: {spec.get('desc_cn', '')} args={_sorted_json(args)}")
    return "\n".join(lines)


# 报告四键是输出侧的可选段，不进 system：system 只描述路由前置那 7 行
# （协议红线 1：system 字节冻结；四键写进去会让每轮都多付，且违反红线）
_REPORT_KEYS = {"scope", "function", "boundary", "cost"}


def render_envelope_spec(proto: dict) -> str:
    env = proto["envelope"]
    fields = " ".join(f"{k}({w})" for k, w in env["meta_fields"]
                      if k not in _REPORT_KEYS)
    tpl = env.get("literal_template", "").rstrip()
    return (
        "输出必须是三区信封，顺序固定：META / DELTA / NOTE。\n"
        "逐字照抄下面模板的行结构：一行一个字段，行首字段名+冒号，不许把多字段合并成一行，不许改顺序。\n"
        f"{tpl}\n"
        f"META 字段与宽度：{fields}\n"
        f"NOTE 硬上限 {env['note_limit']} 字，可为空。\n"
        "DELTA 只发增量与新沉淀口径，形式："
        + "; ".join(env["delta_forms"])
        + "。\n"
        + env.get("action_channel_rule", "")
        + "\n不发聊天记录，不复述历史。"
    )


def render_context_pack(proto: dict) -> str:
    """把变化极慢的资产渲染成 system 段。顺序固定，条目用 protocol 里的原顺序。"""
    cp = proto.get("context_pack") or {}
    blocks = []
    for title, key in (("PROJECT FACTS", "project_facts"), ("CALIBERS", "calibers"),
                       ("ACCEPT GRAMMAR", "accept_grammar"), ("REVIEW TASTE", "review_taste")):
        items = cp.get(key) or []
        if items:
            blocks.append(f"# {title}\n" + "\n".join(f"- {x}" for x in items))
    return "\n".join(blocks)


def build_system(slot: str = "v_lean", protocol: dict | None = None) -> bytes:
    """纯函数：入参决定输出字节，别无其它输入。

    默认槽是 v_lean（686B，不带 ENVELOPE/TOOLS）：实测带信封段会把产出率从 3/3 压到 0/3。
    """
    if slot not in SLOTS:
        raise ValueError(f"unknown slot: {slot}")
    proto = protocol or load_protocol()
    parts = [
        "# CONTROL LAW",
        proto["control_law"].rstrip(),
        f"# SYSTEM SLOT: {slot}",
        proto["slots"][slot].rstrip(),
    ]
    if slot in (proto["slots"].get("carries_envelope") or []):
        # 实测：这两段（约 1400B）会把模型压进汇报模式，产出率 3/3 → 0/3
        parts += ["# ENVELOPE", render_envelope_spec(proto), "# TOOLS", render_tools(proto)]
    if slot in (proto["slots"].get("carries_context") or []):
        pack = render_context_pack(proto)
        if pack:
            parts += ["# CONTEXT PACK", pack]
    text = "\n".join(parts).rstrip() + "\n"
    assert_prefix_safe(text)
    return text.encode("utf-8")


def assert_prefix_safe(text: str) -> None:
    for pat in FORBIDDEN:
        m = pat.search(text)
        if m:
            raise AssertionError(f"prefix poison: {pat.pattern} matched {m.group(0)!r}")


def system_sha(slot: str, protocol: dict | None = None) -> str:
    return hashlib.sha256(build_system(slot, protocol)).hexdigest()


# ── user 段：mandate / ttl / 预算 / delta 都住这里 ─────────────


def build_user(ir: dict, ctx_delta: dict | None = None) -> str:
    """mandate 全块序列化进 user 段。ttl 变化只改这里，system 段一个字节不动。"""
    mandate = ir.get("mandate", {})
    scope = {
        "paths": sorted(mandate.get("scope", {}).get("paths", [])),
        "net": mandate.get("scope", {}).get("net", "deny"),
        "fs": mandate.get("scope", {}).get("fs", "readonly"),
    }
    budget = mandate.get("budget", {})
    accept = ir.get("accept", [])
    head = {
        "intent": ir.get("intent"),
        "mandate_id": mandate.get("id"),
        "issuer": mandate.get("issuer"),
        "scope": scope,
        "budget": {
            "tokens_out": budget.get("tokens_out"),
            "steps": budget.get("steps"),
            "wall_sec": budget.get("wall_sec"),
        },
        "risk": mandate.get("risk"),
        "ttl_sec": mandate.get("ttl_sec"),
        "on_fail": ir.get("on_fail", "abort"),
    }
    lines = ["# TASK"]
    if (ir.get("task") or "").strip():
        lines.append(ir["task"].strip())          # 任务正文住 user 段，system 段一个字节不动
    lines += ["mandate=" + _sorted_json(head), "accept=" + _sorted_json(accept)]
    ctx = ctx_delta or {}
    if ctx.get("obs"):
        # 执行体代跑观察后回填：只回结构化事实，不回文件全文（回全文会锚定旧接口）
        lines.append("obs=" + _sorted_json(ctx["obs"]))
    if ctx.get("verify"):
        # 上一轮 verify 的结论与证据：失败时模型需要知道哪条断言挂了，不是只知道「失败了」
        lines.append("verify=" + _sorted_json(ctx["verify"]))
    if ctx.get("pinned"):
        lines.append("pinned=" + _sorted_json(sorted(ctx["pinned"])))
    if ctx.get("delta"):
        lines.append("delta=" + _sorted_json(ctx["delta"]))
    if ctx.get("error"):
        # 上一轮被拦的具体原因。比只说「失败了」有用得多：签名被改 / 删减过多 / 语法错
        lines.append("error=" + str(ctx["error"]))
    if ctx.get("refuse"):
        # 硬上限的回填：明确告诉它别再观察，而不是只说「已观察 N 次」
        lines.append(f"refuse=已观察 {ctx['refuse']} 2 次，本轮禁止再写 need: observe；"
                     f"必须给出 mut（附完整函数源码）或明确说明做不了。")
    return "\n".join(lines) + "\n"


def assemble(ir: dict, slot: str = "v_project", ctx_delta: dict | None = None,
             protocol: dict | None = None) -> dict:
    proto = protocol or load_protocol()
    return {
        "system": build_system(slot, proto),
        "user": build_user(ir, ctx_delta),
        "additional_kwargs": {"hit_rate_target": proto["pricing"]["baseline_blended"]},
    }


SLOTS = tuple(load_protocol()["slots"]["order"])
