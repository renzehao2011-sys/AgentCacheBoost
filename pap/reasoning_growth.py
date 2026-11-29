"""reasoning_growth.py —— 思考膨胀的度量。

为什么不用「思考/正文 占比」：实测一个健康会话思考 50K 字符、正文几百字符，
占比 99% 却完全正常。占比高只说明话少，不说明在膨胀。

有效的指标是**前后半程的累计字符倍数**：
    ratio = 后半程累计思考字符 / 前半程累计思考字符
    ratio < 1.8  正常
    ratio ≥ 1.8  留意（对话在变长，思考跟着变长是常态）
    ratio ≥ 2.5  真在膨胀（同样的活越干越纠结）

纯函数，只吃长度序列，不碰模型 —— 它要能进测试，就不能依赖一次真实调用。
"""
from __future__ import annotations

WATCH = 1.8
INFLATE = 2.5


def growth(lengths: list[int]) -> dict:
    """lengths: 每轮的思考字符数（按时间顺序）。返回累计与倍数。"""
    if len(lengths) < 2:
        return {"turns": len(lengths), "total": sum(lengths), "front": sum(lengths),
                "back": 0, "ratio": 1.0, "verdict": "N/A"}
    half = len(lengths) // 2
    front = sum(lengths[:half]) or 1
    back = sum(lengths[half:])
    ratio = back / front
    verdict = "INFLATE" if ratio >= INFLATE else ("WATCH" if ratio >= WATCH else "OK")
    return {"turns": len(lengths), "total": sum(lengths), "front": front,
            "back": back, "ratio": round(ratio, 2), "verdict": verdict}


def line(lengths: list[int]) -> str:
    g = growth(lengths)
    return (f"reasoning {g['verdict']} turns={g['turns']} total={g['total']} "
            f"front={g['front']} back={g['back']} ratio={g['ratio']}")
