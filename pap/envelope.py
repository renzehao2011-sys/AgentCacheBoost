"""三区信封：META（机器区，定长前置） / DELTA（交接区，只发增量） / NOTE（人区，≤120 字）。

设计约束（每一条直接换钱）：
- META 每行字段宽度固定 → 路由层只读前 6 行即可决定交给谁，不必把整段喂进下一个 Agent。
- DELTA 只发「状态差 + 新沉淀口径」，聊天记录是日志，不进信封。
- NOTE 硬封顶 120 字：不教模型闭嘴，给它一个装不下废话的盒子。
- 信封结构不变，只换「拆信的手」（每模型一个 adapter）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

import build_system as bs

PROTO = bs.load_protocol()
ENV_SPEC = PROTO["envelope"]
META_FIELDS: list[tuple[str, int]] = [(k, int(w)) for k, w in ENV_SPEC["meta_fields"]]
NOTE_LIMIT: int = int(ENV_SPEC["note_limit"])
KEYW = 13  # 所有 META 行的值从同一列开始，行宽因此恒定

S_VALUES = ("ok", "partial", "fail", "need")
INTENTS = tuple(PROTO["ir"]["intents"])
# 报告四键：可选。不写就不占字节；写了必须四段齐全且 boundary 含「没判」
REPORT_KEYS = ("scope", "function", "boundary", "cost")
# 报告四键之前的部分是路由前置：这 7 行必须永远存在
MIN_META_LINES = len([k for k, _ in META_FIELDS if k not in REPORT_KEYS])

_META_LINE = re.compile(
    r"^(s|conf|next|intent|tokens_used|verify|artifacts|scope|function|boundary|cost):\s*(.*)$")
_TOKEN_PAIR = re.compile(r"^(\d+)\s*/\s*(\d+)$")


@dataclass
class Envelope:
    s: str = "fail"
    conf: float = 0.0
    next: str = "ME"
    intent: str = "query"
    tokens_used: str = "0 / 0"
    verify: str = "FAIL(E0)"
    artifacts: list[str] = field(default_factory=list)
    delta: list[str] = field(default_factory=list)
    note: str = ""
    # 报告四段（可选）：不填则 emit 时整段省略，信封仍是 7 行
    scope: str = ""
    function: str = ""
    boundary: str = ""
    cost: str = ""

    # ── 派生量 ────────────────────────────────────────────
    @property
    def verify_pass(self) -> bool:
        return self.verify.upper().startswith("PASS")

    @property
    def tokens(self) -> tuple[int, int]:
        m = _TOKEN_PAIR.match(self.tokens_used.strip())
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    @property
    def budget_left(self) -> float:
        used, budget = self.tokens
        return 1.0 if budget <= 0 else max(0.0, 1.0 - used / budget)

    def meta(self) -> dict:
        return {"s": self.s, "conf": self.conf, "next": self.next, "intent": self.intent,
                "scope": self.scope, "function": self.function,
                "boundary": self.boundary, "cost": self.cost,
                "tokens_used": self.tokens_used, "verify": self.verify,
                "artifacts": _artifacts_cell(self.artifacts)}


def _clip(text: str, n: int) -> str:
    text = " ".join(str(text).split())  # 挤掉换行，保住行宽
    return text if len(text) <= n else text[: n - 1] + "…"


def _artifacts_cell(items: Iterable[str]) -> str:
    return "[" + ",".join(items) + "]"


def emit(env: Envelope, *, strict_meta: bool = True) -> str:
    """输出三区信封。META 七行定长，DELTA/NOTE 随后。"""
    meta = env.meta()
    out = ["=== META ==="]
    for key, width in META_FIELDS:
        val = meta.get(key, "")
        if key == "conf":
            val = f"{float(env.conf):.2f}"
        # 报告四键为空时整行省略：不写报告的信封仍是 7 行、字节与旧版完全一致
        if key in REPORT_KEYS and not str(val).strip():
            continue
        cell = _clip(val, width)
        out.append(f"{key + ':':<{KEYW}}{cell:<{width}}")   # 补齐到字段宽度 → META 块字节恒定
    out.append("=== DELTA ===")
    out.extend(env.delta or ["- (empty)"])
    out.append("=== NOTE ===")
    out.append(_clip(env.note, NOTE_LIMIT))
    text = "\n".join(out) + "\n"
    if strict_meta:
        check(text)
    return text


def check_report(meta: dict) -> tuple[bool, list[str]]:
    """四条报告的检查。供 acceptance / runner / 自审共用。

    规则与协议 §13 一致：
      1. 四段齐全（要么全写，要么全不写）
      2. boundary 必须含「没判」—— 不写「没判什么」的 boundary 等于没写
      3. 空条目算未写
    """
    fails: list[str] = []
    have = {k for k in REPORT_KEYS if str(meta.get(k, "")).strip()}
    if have and have != set(REPORT_KEYS):
        fails.append(f"四段只写了 {sorted(have)}，缺 {sorted(set(REPORT_KEYS) - have)}")
    b = str(meta.get("boundary", "")).strip()
    if b and "没判" not in b:
        fails.append("boundary 没写「没判什么」——只有结论等于没边界")
    return (not fails), fails


def check(text: str) -> None:
    """正则校验：META 定长、NOTE ≤120、无「正在分析」类文案。"""
    zones = split_zones(text)
    if set(zones) != {"META", "DELTA", "NOTE"}:
        raise ValueError(f"zones 缺失或多余: {list(zones)}")
    lines = [ln for ln in zones["META"].strip().splitlines() if ln.strip()]
    # 报告四键可整段省略 → META 允许 7..11 行；前缀行必须严格按序
    if not (MIN_META_LINES <= len(lines) <= len(META_FIELDS)):
        raise ValueError(f"META 行数应为 {MIN_META_LINES}~{len(META_FIELDS)}，实为 {len(lines)}")
    for (key, _w), ln in zip(META_FIELDS, lines):
        if not ln.startswith(key + ":"):
            raise ValueError(f"META 顺序错：期望 {key}，得到 {ln[:16]!r}")
        if _META_LINE.match(ln) is None:
            raise ValueError(f"META 行不可解析: {ln!r}")
    if len(zones["NOTE"].strip()) > NOTE_LIMIT:
        raise ValueError("NOTE 超 120 字")
    if ENV_SPEC.get("empty_ok_is_invalid", True):
        s_v = ""
        for ln in lines:
            if ln.startswith("s:"):
                s_v = ln.split(":", 1)[1].strip()
        delta_body = zones.get("DELTA", "").strip()
        arts = [ln for ln in lines if ln.startswith("artifacts:")]
        arts_empty = (not arts) or arts[0].split(":", 1)[1].strip() in ("[]", "")
        if s_v == "ok" and delta_body in ("", "- (empty)") and arts_empty:
            raise ValueError("E_EMPTY_OK：s=ok 但没有 DELTA 也没有 artifacts（合规的空转）")
    for banned in ("正在分析", "我接下来打算", "您看行吗"):
        if banned in text:
            raise ValueError(f"废话文案: {banned}")


def split_zones(text: str) -> dict[str, str]:
    zones: dict[str, str] = {}
    cur = None
    buf: list[str] = []
    for ln in text.splitlines():
        m = re.match(r"^===\s*(META|DELTA|NOTE)\s*===$", ln.strip())
        if m:
            if cur:
                zones[cur] = "\n".join(buf)
            cur, buf = m.group(1), []
        elif cur is not None:
            buf.append(ln)
    if cur:
        zones[cur] = "\n".join(buf)
    return zones


def meta_prefix(text: str, n: int = 6) -> dict:
    """路由层入口：只解析前 n 行，不读正文。"""
    out = {}
    for ln in text.splitlines():
        m = _META_LINE.match(ln.strip())
        if not m:
            if ln.strip().startswith("=== DELTA"):
                break
            continue
        out[m.group(1)] = m.group(2).strip()
        if len(out) >= n:
            break
    return out


def parse(text: str, kind: str = "strict_json") -> Envelope:
    text = decode(text, kind)
    zones = split_zones(text)
    if "META" not in zones:
        raise ValueError("无 META 区，信封不可解析")
    meta: dict[str, str] = {}
    for ln in zones["META"].splitlines():
        m = _META_LINE.match(ln.strip())
        if m:
            meta[m.group(1)] = m.group(2).strip()
    delta = [ln.strip() for ln in zones.get("DELTA", "").splitlines()
             if ln.strip() and ln.strip() != "- (empty)"]
    note = " ".join(zones.get("NOTE", "").split())
    s = meta.get("s", "fail").lower()
    if s not in S_VALUES:
        s = "fail"
    intent = meta.get("intent", "query").lower()
    if intent not in INTENTS:
        intent = "query"
    arts = meta.get("artifacts", "")
    arts = [a.strip() for a in arts.strip("[]").split(",") if a.strip()]
    return Envelope(
        s=s,
        conf=_as_float(meta.get("conf")),
        next=(meta.get("next") or "ME").strip(),
        intent=intent,
        tokens_used=meta.get("tokens_used", "0 / 0").strip(),
        verify=meta.get("verify", "FAIL(E0)").strip(),
        artifacts=arts,
        delta=delta,
        note=note[:NOTE_LIMIT],
    )


def _as_float(v) -> float:
    try:
        return round(float(v), 3)
    except (TypeError, ValueError):
        return 0.0


# ── 拆信的手：每模型一个 adapter，业务逻辑零分支 ──────────────


def decode(text: str, kind: str = "strict_json") -> str:
    if kind == "xml_wrapped":       # gemini_4_hydrogen：爱裹 <meta>…</meta>
        text = re.sub(r"</?meta>", "", text)
        text = re.sub(r"^\s*<envelope>|</envelope>\s*$", "", text.strip())
        return text
    if kind == "responses_api_parse":  # gpt_6_2_sol：可能带 code fence
        return re.sub(r"^```[a-zA-Z]*\n|```$", "", text.strip(), flags=re.M)
    return text


def wrap_for_model(text: str, kind: str = "strict_json") -> str:
    """反向 adapter：把信封伪装成该模型习惯的形态（用于回归与夹具）。"""
    if kind == "xml_wrapped":
        return text.replace("=== META ===", "=== META ===\n<meta>", 1).replace(
            "=== DELTA ===", "</meta>\n=== DELTA ===", 1)
    if kind == "responses_api_parse":
        return "```json\n" + text + "```"
    return text


def quirk(model: str) -> dict:
    return PROTO["quirks"].get(model, {"envelope": "strict_json", "output_budget_hard": 400})


def parse_for_model(text: str, model: str) -> Envelope:
    return parse(text, quirk(model).get("envelope", "strict_json"))


def drift(env: Envelope, mandate: dict) -> bool:
    """META.intent ≠ mandate.intent → 活儿变了，不是超时。"""
    return (mandate or {}).get("intent") != env.intent


def hard_clip(env: Envelope, model: str) -> Envelope:
    """output_budget_hard 是跨模型推广的关键栏位：超预算的信封直接判 partial。"""
    budget = int(quirk(model).get("output_budget_hard", 400))
    used, claimed = env.tokens
    env.tokens_used = f"{min(used, budget)} / {budget}"
    if claimed and used > budget:
        env.s = "partial"
    return env
