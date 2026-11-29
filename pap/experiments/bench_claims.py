"""bench_claims.py —— claims 复用的真实收益。本地跑真 pytest，不打网、不花钱。

对照组：
  A 无账本：每步改一个文件，每步跑全部测试文件（这是没有外置记忆时的默认行为）
  B 有账本：CLAIMS 记 hash；每步只 sweep，只跑 STALE 的那一个

度量：pytest 调用次数、总 wall time、以及「跑出来的信息量」（FAIL 次数 + 决策变更次数）。
ROI = 产生新信息的调用数 / 总调用数 —— 这是协议 C6 的口径。
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import pathlib
import subprocess
import sys
import tempfile
import time

import claims as C
import store

FILES = ["mod_a.py", "mod_b.py", "mod_c.py"]
BODIES = {
    "mod_a.py": "def f_a(x):\n    return x + 1\n",
    "mod_b.py": "def f_b(x):\n    return x * 2\n",
    "mod_c.py": "def f_c(x):\n    return x - 3\n",
}
TESTS = {
    "mod_a.py": ("test_a.py", "from mod_a import f_a\n\ndef test():\n    assert f_a(1) == 2\n"),
    "mod_b.py": ("test_b.py", "from mod_b import f_b\n\ndef test():\n    assert f_b(2) == 4\n"),
    "mod_c.py": ("test_c.py", "from mod_c import f_c\n\ndef test():\n    assert f_c(5) == 2\n"),
}
# 6 步：依次改 b、a、c、b、a、c；第 3、6 步故意写坏，用来验证「跑出 FAIL」也算信息
STEPS = [("mod_b.py", True), ("mod_a.py", True), ("mod_c.py", False),
         ("mod_b.py", True), ("mod_a.py", True), ("mod_c.py", False)]


def _ws() -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    for f, b in BODIES.items():
        (d / f).write_text(b)
    for f, (tn, tb) in TESTS.items():
        (d / tn).write_text(tb)
    (d / "conftest.py").write_text("")
    return d


def run_pytest(d: pathlib.Path, test_file: str) -> tuple[bool, float]:
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "pytest", test_file, "-q", "--no-header"],
                       cwd=d, capture_output=True, text=True, timeout=120)
    return r.returncode == 0, time.time() - t0


def main() -> int:
    print("实验：6 步任务，3 个源文件 / 3 个测试文件，真 pytest\n")

    # ── 方案 A：无账本，每步跑全部 ──
    d = _ws()
    calls_a, t_a, info_a = 0, 0.0, 0
    for i, (f, good) in enumerate(STEPS):
        body = BODIES[f] if good else BODIES[f].replace(" + 1", " + 2").replace(" * 2", " * 3").replace(" - 3", " - 4")
        (d / f).write_text(body)
        for f2 in FILES:
            ok, dt = run_pytest(d, TESTS[f2][0])
            calls_a += 1
            t_a += dt
            if not ok:
                info_a += 1
    print(f"A 无账本：pytest {calls_a} 次 / {t_a:.2f}s / FAIL 信息 {info_a} 条 "
          f"/ ROI {info_a / calls_a:.2f}")

    # ── 方案 B：CLAIMS + hash 复用 ──
    d = _ws()
    conn = store.connect(d / "app.db")
    ids = {f: C.append(conn, f"{f} 行为不变", ev=C.Evidence("test", [f]), root=d) for f in FILES}
    calls_b, t_b, info_b = 0, 0.0, 0
    for i, (f, good) in enumerate(STEPS):
        store.bump(conn)
        body = BODIES[f] if good else BODIES[f].replace(" + 1", " + 2").replace(" * 2", " * 3").replace(" - 3", " - 4")
        (d / f).write_text(body)
        stale = C.sweep(conn, d)                     # 只降级 hash 变了的
        for cid in stale:
            f2 = [k for k, v in ids.items() if v == cid][0]
            ok, dt = run_pytest(d, TESTS[f2][0])     # 只跑失配的那一个
            calls_b += 1
            t_b += dt
            if not ok:
                info_b += 1
            # 修好后重新绑定（真实流程里由下一次 GREEN 建立）
            (d / f2).write_text(BODIES[f2])       # 修复
            C.rebind(conn, cid, d)                # 同一断言，证据刷新回 BACKED
            store.bump(conn)
    print(f"B 有账本：pytest {calls_b} 次 / {t_b:.2f}s / FAIL 信息 {info_b} 条 "
          f"/ ROI {info_b / calls_b:.2f}")

    print(f"\n省下：{calls_a - calls_b} 次调用（{(1 - calls_b / calls_a) * 100:.0f}%）、"
          f"{t_a - t_b:.2f}s（{(1 - t_b / t_a) * 100:.0f}%）")
    print("注意：B 的 FAIL 条数少，是因为它只在证据失效时才问；不是漏测，是没白测。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
