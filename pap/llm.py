"""llm.py —— 每模型一个 adapter，业务逻辑零 branch。

- 密钥只从环境变量取，绝不进 prompt / SQLite / reject_log；启动一道 grep 自检，扫到 sk- 就拒启。
- 离线模式（默认，PAP_OFFLINE=1）：返回夹具信封，保证 CI 与回归不联网、不烧钱。
- 真调用走 OpenAI 兼容 HTTP（urllib，不引第三方包）。
"""
from __future__ import annotations

import json
import os
import time
import pathlib
import urllib.error
import urllib.request

import build_system as bs
import envelope as E

PROTO = bs.load_protocol()
QUIRKS = PROTO["quirks"]
SECRET_PREFIX = ("sk-", "Bearer ")


def quirk(model: str) -> dict:
    return QUIRKS.get(model, {"envelope": "strict_json", "output_budget_hard": 400})


def assert_no_secret_in(text: str) -> None:
    for pre in SECRET_PREFIX:
        if pre in text:
            raise SystemExit(f"启动自检失败：明文密钥出现在将要发送的内容里（{pre}…）")


def startup_self_check(root: str | pathlib.Path = ".") -> None:
    """扫 .env / SQLite / reject_log：密钥只许在环境变量里。"""
    root = pathlib.Path(root)
    hits = []
    for p in list(root.glob("**/.env")) + list(root.glob("**/reject_log.jsonl")) + \
            list(root.glob("**/*.db")) + list(root.glob("**/*.sqlite")):
        try:
            blob = p.read_bytes()[:200_000]
        except OSError:
            continue
        if b"sk-" in blob:
            hits.append(str(p))
    if hits:
        raise SystemExit("启动自检失败：这些文件里有明文密钥 → " + ", ".join(hits))


def offline() -> bool:
    return os.environ.get("PAP_OFFLINE", "1") != "0"


def effective_budget(model: str, max_tokens: int | None = None) -> int:
    """reasoning 模型的防呆：正文预算给太小 = 白花钱买空信封（实测 400 → 正文 0 字）。"""
    q = quirk(model)
    want = int(max_tokens or q.get("output_budget_hard", 400))
    floor = int(q.get("output_budget_min", 0)) if q.get("reasoning_model") else 0
    return max(want, floor)


def call(model: str, system: bytes, user: str, max_tokens: int | None = None,
         stub_text: str | None = None) -> dict:
    """返回 {text, tokens_in, tokens_out, hit_rate, cached}。"""
    q = quirk(model)
    budget = effective_budget(model, max_tokens)
    if offline():
        text = stub_text if stub_text is not None else _stub_envelope(model, budget)
        sys_tokens = max(1, len(system) // 4)
        out_tokens = max(1, min(budget, len(text) // 4))
        return {"text": text, "tokens_in": sys_tokens + len(user) // 4,
                "tokens_out": out_tokens,
                "hit_rate": 0.94 if q.get("prefix_frozen") else 0.0, "cached": True}
    assert_no_secret_in(user)
    assert_no_secret_in(system.decode("utf-8", "ignore"))
    base = os.environ["PAP_BASE_URL"].rstrip("/")
    key = os.environ["PAP_API_KEY"]
    # temperature：之前没设，全部实验跑在 provider 默认温度下，
    # 导致同一任务两轮之间结论翻转（金标三轮失败集合全不同）。
    # 默认 0 让测试确定；要复现旧的随机行为用 PAP_TEMPERATURE 显式覆盖。
    temp = float(os.environ.get("PAP_TEMPERATURE", "0"))
    payload = {
        "model": os.environ.get("PAP_MODEL_ID", model),
        "messages": [{"role": "system", "content": system.decode("utf-8")},
                     {"role": "user", "content": user}],
        "max_tokens": budget,
        "temperature": temp,
    }
    # 默认缓存的存活时间很短（约 5–10 分钟），长间隔后等于冷启动。
    # 这个 provider 接受该字段（实测不报错），但短窗口内无法验证是否真的延长，
    # 所以默认不发，需要更好的冷启动表现时用环境变量显式打开。
    retention = os.environ.get("PAP_CACHE_RETENTION", "").strip()
    if retention:
        payload["prompt_cache_retention"] = retention
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + "/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {key}"})
    last = None
    for attempt in range(3):                        # 手机网络会抖，把抖动当结论是最贵的错误
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read().decode("utf-8"))
            break
        except Exception as exc:                    # noqa: BLE001
            last = exc
            time.sleep(2 + 3 * attempt)
    else:
        raise SystemExit(f"调用失败，暴露实际报错不套模板：{last!r}")
    text = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    cache = usage.get("prompt_cache_hit_tokens", 0)
    miss = usage.get("prompt_cache_miss_tokens", 0) or 1
    return {"text": text,
            "tokens_in": usage.get("prompt_tokens", 0),
            "tokens_out": usage.get("completion_tokens", 0),
            "hit_rate": round(cache / (cache + miss), 3), "cached": False}


def _stub_envelope(model: str, budget: int) -> str:
    env = E.Envelope(s="ok", conf=0.98, next="ME", intent="mutate",
                     tokens_used=f"{min(312, budget)} / {budget}",
                     verify="PASS(0.981)", artifacts=["hash:3a1f"],
                     delta=["- mut: ui.json#/a/b set {\"x\":1}"],
                     note="改了登录态判定，2 个边界用例未过，已挂起。")
    return E.emit(env)
