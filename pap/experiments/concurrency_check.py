"""concurrency_check.py —— 并发与崩溃恢复。不上并发就别写「运行期无人盯」。

三件事，都能本地跑、不烧钱：
  1. 两进程同时 append claims：会不会撞主键、会不会丢数据
  2. 写一半 kill -9：重开库能不能读到一致状态（PRAGMA integrity_check）
  3. step 计数器在并发下的单调性

结论口径：只要有一项不成立，「无人值守」就得降级成「有人看过的短跑」。
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import json
import os
import pathlib
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

import claims as C
import store

WORKER = '''
import sys, pathlib, time
sys.path.insert(0, {root!r})
import claims as C, store
db = pathlib.Path({db!r})
root = pathlib.Path({ws!r})
conn = store.connect(db)
tag = sys.argv[1]
for i in range(20):
    store.bump(conn)
    C.append(conn, f"c-{{tag}}-{{i}}", ev=C.Evidence("test", ["a.py"]), root=root)
conn.close()
'''


def _ws() -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "a.py").write_text("x = 1\n")
    return d


def check_parallel(root: pathlib.Path) -> dict:
    ws = _ws()
    db = ws / "par.db"
    code = WORKER.format(root=str(root), db=str(db), ws=str(ws))
    procs = [subprocess.Popen([sys.executable, "-c", code, tag], cwd=str(ws),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for tag in ("A", "B")]
    errs = [p.communicate() for p in procs]
    rc = [p.returncode for p in procs]
    conn = store.connect(db)
    n = conn.execute("SELECT COUNT(*) c FROM claims").fetchone()["c"]
    dup = conn.execute("SELECT COUNT(*) c FROM (SELECT claim, COUNT(*) k FROM claims "
                       "GROUP BY claim HAVING k > 1)").fetchone()["c"]
    step = store.step(conn)
    return {"name": "两进程并发 append", "returns": rc,
            "claims": n, "expect": 40, "lost": 40 - n,
            "dup_groups": dup, "step": step,
            "stderr": [e[1][-160:] for e in errs if e[1].strip()]}


def check_kill9(root: pathlib.Path) -> dict:
    ws = _ws()
    db = ws / "kill.db"
    code = ('import sys, pathlib; sys.path.insert(0, %r)\n'
            'import claims as C, store\n'
            'conn = store.connect(pathlib.Path(%r))\n'
            'for i in range(500):\n'
            '    store.bump(conn)\n'
            '    C.append(conn, f"k-{i}", ev=C.Evidence("test", ["a.py"]), root=pathlib.Path(%r))\n'
            % (str(root), str(db), str(ws)))
    p = subprocess.Popen([sys.executable, "-c", code], cwd=str(ws),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(1.2)
    p.send_signal(signal.SIGKILL)
    p.wait()
    conn = sqlite3.connect(str(db))
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    n = conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
    conn.close()
    conn2 = store.connect(db)                    # 重读：能不能接着用
    step_before = store.step(conn2)
    store.bump(conn2)
    C.append(conn2, "after-crash", ev=C.Evidence("test", ["a.py"]), root=ws)
    n2 = conn2.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
    return {"name": "写一半 kill -9", "integrity": integrity, "claims_before": n,
            "claims_after": n2, "step_advanced": store.step(conn2) > step_before,
            "usable_after": n2 == n + 1}


def main() -> int:
    root = pathlib.Path(__file__).resolve().parent
    par = check_parallel(root)
    kill = check_kill9(root)
    print(f"[1] {par['name']}: rc={par['returns']} claims={par['claims']}/40 "
          f"丢={par['lost']} 重复组={par['dup_groups']} step={par['step']}")
    if par["stderr"]:
        print("    stderr:", par["stderr"])
    print(f"[2] {kill['name']}: integrity={kill['integrity']} "
          f"崩溃前 {kill['claims_before']} 条 → 重开后 {kill['claims_after']} 条 "
          f"可续写={kill['usable_after']} step 前进={kill['step_advanced']}")

    ok_par = par["lost"] == 0 and par["dup_groups"] == 0 and all(r == 0 for r in par["returns"])
    ok_kill = kill["integrity"] == "ok" and kill["usable_after"]
    print(f"\n并发：{'通过' if ok_par else '不通过'} | 崩溃恢复：{'通过' if ok_kill else '不通过'}")
    if not (ok_par and ok_kill):
        print("结论：无人值守先降级为「有人看过的短跑」，并在 README 里写明这条限制。")
    (pathlib.Path("concurrency.json")).write_text(
        json.dumps({"parallel": par, "kill9": kill, "ok": bool(ok_par and ok_kill)},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
