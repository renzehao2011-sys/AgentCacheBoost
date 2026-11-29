"""step 计数器必须原子。

历史 bug：bump() 用 SELECT + UPSERT 做读改写，并发下丢更新（实测 40 次只记到 23）。
ttl_steps 依赖这个计数，丢更新会让「意图冒充进度」的断言永远不过期。

两个进程用起始屏障同时开打，否则进程启动开销会把它们错开，
测出来的「通过」只是没撞上而已。
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import time

import store

ROOT = pathlib.Path(__file__).resolve().parent.parent

WORKER = '''
import sys, pathlib, time
sys.path.insert(0, {root!r})
import store
flag = pathlib.Path({flag!r})
while not flag.exists():          # 起始屏障：两进程同时进入循环
    time.sleep(0.001)
conn = store.connect(pathlib.Path({db!r}))
for _ in range({n}):
    store.bump(conn)
    time.sleep(0.003)             # 制造真实间隔：不睡的话两个进程会整段串行，撞不上
conn.close()
'''


def _race(tmp_path, n: int) -> int:
    db = tmp_path / "atomic.db"
    flag = tmp_path / "go"
    procs = [subprocess.Popen([sys.executable, "-c",
                               WORKER.format(root=str(ROOT), db=str(db), n=n, flag=str(flag))])
             for _ in range(2)]
    time.sleep(0.4)
    flag.write_text("go")
    for p in procs:
        assert p.wait(timeout=120) == 0
    return store.step(store.connect(db))


def test_bump_is_atomic_across_processes(tmp_path):
    got = _race(tmp_path, 50)
    assert got == 100, f"并发 100 次 bump 只记到 {got}（非原子读改写的典型症状）"


def test_bump_single_process(tmp_path):
    conn = store.connect(tmp_path / "s.db")
    assert store.bump(conn, 5) == 5
    assert store.bump(conn) == 6
