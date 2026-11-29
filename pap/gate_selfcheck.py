"""gate_selfcheck.py —— 故障注入：证明测试真的能抓到已知的错。

CHANGE_GATE 第五行的执行体。三次被自己的装置骗过：
  1. build_user() 漏任务正文 → 三轮 0 PASS 被归因给模型
  2. _apply_and_test 硬编码 def stack
  3. _extract_code 硬编码 def stack + >120 字符阈值 + 正则把 "```\\n```python" 匹成空块

每次都是「装置坏了 → 数字看着像结论 → 我信了」。防第四次的办法不是小心，是注入：
把已知的错写回去，看测试会不会红。不会红的地方就是缺口。

做法：逐条把 bug 注入临时副本 → 跑指定测试 → 期望变红 → 恢复 → 期望变绿。
任何一条没被抓到，脚本退出码非 0，并把缺口打出来。
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent
PY = sys.executable

# (名字, 文件, 原文片段, 注入后的片段, 用来抓它的测试)
MUTATIONS = [
    ("抽取退回历史版本（硬编码+阈值+无兜底）", "experiments/ab.py",
     '    code_like = [b for b in blocks if re.search(r"^\\s*(?:def |class |import |from )", b, re.M)]\n'
     '    if code_like:\n'
     '        return max(code_like, key=len)\n'
     '    if blocks:\n'
     '        return max(blocks, key=len)',
     '    good = [b for b in blocks if re.search(r"^def stack\\(", b, re.M)]\n'
     '    if good:\n'
     '        return max(good, key=len)\n'
     '    if blocks and max(len(b) for b in blocks) > 120:\n'
     '        return max(blocks, key=len)\n'
     '    return ""',
     "tests/test_ab_harness.py"),
    ("抽取加回长度阈值", "experiments/ab.py",
     '    if code_like:\n        return max(code_like, key=len)',
     '    if code_like and max(len(b) for b in code_like) > 120:\n        return max(code_like, key=len)\n    if code_like:\n        return ""',
     "tests/test_ab_harness.py"),
    ("抽取正则退回空块陷阱", "experiments/ab.py",
     'blocks = re.findall(r"^```(?:\\w+)?[ \\t]*\\n(.*?)^```", text, re.S | re.M)',
     'blocks = re.findall(r"```(?:python|py)?\\s*\\n(.*?)```", text, re.S)',
     "tests/test_ab_harness.py"),
    ("build_user 丢掉任务正文", "build_system.py",
     '    if (ir.get("task") or "").strip():\n        lines.append(ir["task"].strip())',
     '    if False:\n        lines.append("")',
     "tests/test_build_user.py"),
    ("claims 不展开传递依赖", "claims.py",
     '        expanded = expand_deps(root, sorted(ev.files))',
     '        expanded = sorted(ev.files)',
     "tests/test_claims.py"),
    # 注：真发生过的 bug 是「SELECT+UPSERT 竞态」，但它在 SQLite 上无法稳定复现
    # （实测 3 次试验 100/100，微秒级窗口撞不上）。故障注入只对可稳定复现的故障有效，
    # 竞态类靠代码审查 + 单测覆盖。这里换成等价且可复现的「忘记 commit」。
    ("bump 忘记 commit", "store.py",
     '    conn.commit()\n    return step(conn)',
     '    return step(conn)',
     "tests/test_store_atomic.py"),
    ("build_system 忽略 carries_envelope（瘦槽也被塞信封）", "build_system.py",
     '    if slot in (proto["slots"].get("carries_envelope") or []):',
     '    if True:',
     "tests/test_lean_slot.py"),
    ("骨架只列键名也放行（该判不达标）", "skel_quality.py",
     'if decl_slots(skeleton):\n        return "slots"',
     'if decl_slots(skeleton) or LIST_RE.search(skeleton):\n        return "slots"',
     "tests/test_skel_quality.py"),
    ("禁令形态被误判为 product-grade", "skel_quality.py",
     '    if LIST_RE.search(skeleton):\n        return "listing_only"',
     '    if LIST_RE.search(skeleton):\n        return "slots"',
     "tests/test_skel_quality.py"),
    ("信封放过空 ok", "envelope.py",
     '        if s_v == "ok" and delta_body in ("", "- (empty)") and arts_empty:',
     '        if False:',
     "tests/test_envelope.py"),
]


def run_tests(test_file: str) -> tuple[bool, str]:
    r = subprocess.run([PY, "-m", "pytest", test_file, "-q", "-x", "--no-header"],
                       cwd=ROOT, capture_output=True, text=True, timeout=300)
    tail = (r.stdout or r.stderr).strip().splitlines()[-1:] or [""]
    return r.returncode == 0, tail[0][:90]


def main() -> int:
    rows, misses = [], []
    for name, fname, old, new, test in MUTATIONS:
        src = ROOT / fname
        backup = src.with_suffix(".py.gatebak")
        shutil.copy2(src, backup)
        try:
            text = src.read_text(encoding="utf-8")
            if old not in text:
                rows.append((name, "跳过", f"锚点不在 {fname} 里"))
                misses.append(name)
                continue
            src.write_text(text.replace(old, new, 1), encoding="utf-8")
            caught, tail = run_tests(test)
        finally:
            shutil.copy2(backup, src)
            backup.unlink()
        green_before, _ = run_tests(test)
        status = "抓到" if (not caught and green_before) else "漏了"
        rows.append((name, status, ("注入后红：是 | 恢复后绿："
                                    + ("是" if green_before else "否")))
                     if status == "抓到" else (name, status, tail))
        if status != "抓到":
            misses.append(name)

    print(f"{'注入的故障':22s} {'结果':6s} 证据")
    for name, status, evidence in rows:
        print(f"{name:22s} {status:6s} {evidence}")
    print()
    if misses:
        print(f"缺口 {len(misses)} 条：{', '.join(misses)}")
        print("这些 bug 注入后测试仍绿 → 现在的绿色不能证明装置是好的。先补测试。")
        return 1
    print(f"{len(rows)} 条已知故障全部被测试抓到，且恢复后转绿。")
    print("这才是「装置可信」的证据：不是测试通过，是「故意弄坏时它一定红」。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
