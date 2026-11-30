"""router.py —— 两级事件过滤 / 订阅直通 / Watchdog。约 300 行，无 daemon。

核心两条：
1. 路由本身是纯成本，每多一跳就多一次全局上下文重读。所以「有人认领过 → 直通，Router 不醒」。
2. Watchdog 是纯代码零 LLM，判 drift 不判 crash：drift 不是超时，是「活儿变了」。

跑法：
  python router.py --demo            # 离线全链路（编译器 → 执行体 → 信封 → verify → 账本）
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import time
from dataclasses import dataclass, field

import build_system as bs
import claims as C
import envelope as E
import ledger
import store

PROTO = bs.load_protocol()
L0CFG = PROTO["l0"]
WD = PROTO["watchdog"]

L0, L1, L2 = "L0", "L1", "L2"


# ── 事件与路由结果 ─────────────────────────────────────────────


@dataclass
class Event:
    thread_id: str
    path: str
    intent: str = "mutate"
    payload: dict = field(default_factory=dict)

    @property
    def intent_hash(self) -> str:
        blob = json.dumps({"intent": self.intent, "payload": self.payload},
                          sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


@dataclass
class Routing:
    verdict: str                 # direct | fastpath | sem_pass | rejected | queued
    worker_id: str | None = None
    mandate: dict | None = None
    reason: str = ""


# ── 订阅直通表 ────────────────────────────────────────────────


class Mailbox:
    def __init__(self) -> None:
        self.items: list[Event] = []

    def put(self, ev: Event) -> None:
        self.items.append(ev)


class Router:
    def __init__(self, conn, sem=None) -> None:
        self.conn = conn
        self.sem = sem                       # L1 语义层（MiMo 档，约 3 分/次）；可为空
        self.mailboxes: dict[str, Mailbox] = {}
        self.counters = {"l0_reject": 0, "l0_dedup": 0, "l0_cooldown": 0,
                         "l1_calls": 0, "direct": 0, "spawn": 0}

    # —— L0：正则 + stat + 哈希，0 token ——
    def in_allowlist(self, path: str) -> bool:
        return (any(fnmatch.fnmatch(path, p) for p in L0CFG["allowlist"])
                and not any(fnmatch.fnmatch(path, p) for p in L0CFG["denylist"]))

    def _deduped(self, ev: Event) -> bool:
        key = f"{ev.thread_id}|{ev.intent_hash}"
        row = self.conn.execute("SELECT ts FROM dedup WHERE key=?", (key,)).fetchone()
        now = int(time.time())
        if row and now - int(row["ts"]) < int(L0CFG["dedup_window_sec"]):
            return True
        self.conn.execute("INSERT INTO dedup(key,ts) VALUES(?,?) "
                          "ON CONFLICT(key) DO UPDATE SET ts=excluded.ts", (key, now))
        self.conn.commit()
        return False

    def _cooling(self, ev: Event) -> bool:
        row = self.conn.execute("SELECT ts FROM dedup WHERE key=? ORDER BY ts DESC LIMIT 1",
                                (f"cool|{ev.thread_id}",)).fetchone()
        now = int(time.time())
        if row and now - int(row["ts"]) < int(L0CFG["cooldown_sec"]):
            return True
        return False

    def fastpath(self, ev: Event) -> Routing | None:
        if not self.in_allowlist(ev.path):
            self.counters["l0_reject"] += 1
            return None
        return self._spawn(ev, risk=L1, reason="fastpath:allowlist")

    def sem_eval(self, ev: Event):
        """只答三问：值不值得做 / risk 几级 / 要不要现在做。"""
        if self.sem is None:
            return (True, L1, True)
        self.counters["l1_calls"] += 1
        return self.sem(ev)

    # —— 派发 ——
    def dispatch(self, ev: Event) -> Routing:
        ws = [r["worker_id"] for r in self.conn.execute(
            "SELECT worker_id FROM subs WHERE thread_id=?", (ev.thread_id,)).fetchall()]
        if ws:                                  # 有人认领过 → 直通，Router 不醒
            self.counters["direct"] += 1
            for w in ws:
                self.mailboxes.setdefault(w, Mailbox()).put(ev)
            return Routing("direct", worker_id=ws[0], reason="subs_hit")

        if self._deduped(ev):
            self.counters["l0_dedup"] += 1
            return Routing("rejected", reason="dedup_window")
        if self._cooling(ev):
            self.counters["l0_cooldown"] += 1
            return Routing("queued", reason="cooldown")

        fp = self.fastpath(ev)
        if fp:
            return fp

        worth, risk, now = self.sem_eval(ev)
        if not worth:
            return Routing("rejected", reason="sem:not_worth")
        if not now:
            return Routing("queued", reason="sem:later")
        if risk == L2:
            self.conn.execute(
                "INSERT INTO inbox(ts,mandate_id,note,delta,risk,decision) VALUES(?,?,?,?,?,?)",
                (int(time.time()), None, "L2 需人工点头", "", L2, None))
            self.conn.commit()
        return self._spawn(ev, risk=risk, reason="sem_pass")

    def _spawn(self, ev: Event, risk: str, reason: str) -> Routing:
        wid = f"w:{ev.thread_id}:{ev.intent_hash[:6]}"
        self.counters["spawn"] += 1
        mandate = sign_mandate(ev, risk)
        self.conn.execute("INSERT OR IGNORE INTO subs(thread_id,worker_id) VALUES(?,?)",
                          (ev.thread_id, wid))
        self.conn.execute("INSERT INTO dedup(key,ts) VALUES(?,?) ON CONFLICT(key) DO UPDATE "
                          "SET ts=excluded.ts", (f"cool|{ev.thread_id}", int(time.time())))
        self.conn.commit()
        verdict = "sem_pass" if reason.startswith("sem") else "fastpath"
        return Routing(verdict, worker_id=wid, mandate=mandate, reason=reason)


def sign_mandate(ev: Event, risk: str = L1) -> dict:
    """TTL 是「无 TTL 就不敢放手」的来源；它只进 user 段，不进 system 段。"""
    b = PROTO["budget_defaults"]
    return {
        "id": "mnt_" + hashlib.sha256(
            f"{ev.thread_id}|{ev.intent_hash}|{int(time.time() // 60)}".encode()).hexdigest()[:8],
        "issuer": PROTO["ir"]["issuer"],
        "scope": {"paths": [ev.path], "net": "deny", "fs": "readwrite"},
        "budget": {"tokens_out": b["tokens_out"], "steps": b["steps"], "wall_sec": b["wall_sec"]},
        "risk": risk,
        "ttl_sec": b["ttl_sec"],
        "revocable_by": ["ME", "watchdog"],
    }


# ── Watchdog：四条规则，纯 Python ─────────────────────────────


@dataclass
class RunState:
    meta: dict
    mandate: dict
    empty_streak: int = 0
    verify_fail_code: str = ""
    verify_fail_streak: int = 0
    accept_passed: bool = False
    obs_same_path: int = 0


def watchdog(st: RunState) -> list[str]:
    acts: list[str] = []
    if st.empty_streak >= WD["empty_delta_streak"]:
        acts.append("abort:empty_delta")
    if st.verify_fail_streak >= WD["same_verify_fail"]:
        acts.append("degrade_to_readonly+ask_ME")
    used, budget = _tokens(st.meta)
    if budget and used / budget > WD["token_ratio_max"] and not st.accept_passed:
        acts.append("force_finish:emit_partial")
    if st.obs_same_path >= WD.get("observe_repeat", 2) and not st.accept_passed:
        acts.append("force_mut_or_abort:observe_loop")
    if st.mandate and st.meta.get("intent") and st.meta["intent"] != st.mandate.get("intent"):
        acts.append("revoke:drift")           # 活儿变了
    return acts


def _tokens(meta: dict) -> tuple[int, int]:
    try:
        a, b = str(meta.get("tokens_used", "0 / 0")).split("/")
        return int(a), int(b)
    except ValueError:
        return 0, 0


# ── 离线全链路演示（不联网、无密钥）──────────────────────────

def _demo() -> int:
    """演示入口已移到 pipeline.demo() —— router 不 import 任何上层模块。

    原先这里 from pipeline import run_once，让 L1 反向依赖 L5（越层）。
    迁走后 router.py 的 import 里没有任何 L3/L4/L5 模块，只有 claims/ledger/store
    ——那三条是 Watchdog 判 drift 真的要读的，刻意保留（见 docs/DEPENDENCY.md）。
    """
    print("router demo 已移到 pipeline.demo()，请运行：python3 pipeline.py --demo")
    return 0


if __name__ == "__main__":
    raise SystemExit(_demo())
