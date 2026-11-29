"""regress.py —— 金标 20 条 × 4 模型离线回归。失败即 block merge。

  python regress.py                 # 全量
  python regress.py --models deepseek_v4_1_flash,hy4_flash

判据：intent/risk 抽取正确、信封正则校验通过、META 六字段可读、NOTE ≤120、
      Loop Rate < 8%、单轮账单 < 0.5 元。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import build_system as bs
import compiler
import envelope as E
import llm

ROOT = pathlib.Path(__file__).resolve().parent
GOLDEN = ROOT / "protocol" / "golden20.jsonl"
MODELS = ["deepseek_v4_1_flash", "hy4_flash", "gpt_6_2_sol", "mimo_v2_6_pro"]
PRICE = {"hit": 0.02, "miss": 0.2, "out": 2.0}


def load_cases() -> list[dict]:
    return [json.loads(ln) for ln in GOLDEN.read_text(encoding="utf-8").splitlines() if ln.strip()]


def run(models: list[str] | None = None, quiet: bool = False) -> dict:
    models = models or MODELS
    cases = load_cases()
    fails: list[str] = []
    empty_delta = 0
    tokens_in = tokens_out = 0
    total = 0

    for model in models:
        q = E.quirk(model)
        slot = "v_simple" if q.get("role") == "compiler_and_stress_test" else "v_project"
        system = bs.build_system(slot)
        for case in cases:
            total += 1
            ir = compiler.compile_intent(case["task"])
            tag = f"{model}/{case['id']}"
            if ir["intent"] != case["intent"]:
                fails.append(f"{tag} intent={ir['intent']} want {case['intent']}")
            if ir["mandate"]["risk"] != case["risk"]:
                fails.append(f"{tag} risk={ir['mandate']['risk']} want {case['risk']}")

            env = E.Envelope(s="ok", conf=0.97, next="ME", intent=ir["intent"],
                             tokens_used=f"{min(300, q['output_budget_hard'])} / {q['output_budget_hard']}",
                             verify="PASS(1.000)", artifacts=["hash:aa11"],
                             delta=["- mut: src/x.py#/f set 1"], note="改一处，测试全绿。")
            text = E.wrap_for_model(E.emit(env), q.get("envelope", "strict_json"))
            res = llm.call(model, system, bs.build_user(ir), stub_text=text)
            tokens_in += res["tokens_in"]
            tokens_out += res["tokens_out"]
            try:
                back = E.parse_for_model(res["text"], model)
                E.check(E.emit(back))
            except Exception as exc:                      # 信封格式失败要暴露原文
                fails.append(f"{tag} envelope: {exc}")
                continue
            if len(E.meta_prefix(res["text"])) < 6:
                fails.append(f"{tag} META 前缀不可读")
            if not back.delta:
                empty_delta += 1
            if len(back.note) > E.NOTE_LIMIT:
                fails.append(f"{tag} NOTE 超限")
            if E.drift(back, {"intent": ir["intent"]}):
                fails.append(f"{tag} drift 误报")

    loop_rate = round(empty_delta / total, 3) if total else 0.0
    yuan = round(tokens_in / 1e6 * (PRICE["hit"] * 0.94 + PRICE["miss"] * 0.06)
                 + tokens_out / 1e6 * PRICE["out"], 4)
    result = {"cases": len(cases), "models": len(models), "checks": total,
              "fails": fails, "loop_rate": loop_rate, "yuan": yuan,
              "ok": not fails and loop_rate < 0.08 and yuan < 0.5}
    if not quiet:
        print(f"golden {len(cases)}×{len(models)}={total} checks | fails={len(fails)} "
              f"| loop_rate={loop_rate} | 账单 {yuan} 元")
        for f in fails[:20]:
            print("  FAIL", f)
        print("PASS" if result["ok"] else "BLOCK MERGE")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="")
    a = ap.parse_args()
    ms = [m.strip() for m in a.models.split(",") if m.strip()] or None
    sys.exit(0 if run(ms)["ok"] else 1)
