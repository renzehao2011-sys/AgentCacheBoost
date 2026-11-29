"""claims_audit.py —— claims 的反向指标：漏降级率。

`claims` 的 hash 只覆盖「显式列出的文件」。这不是完备的证据绑定：
a.py 若 import b.py，只 hash a.py 时改 b.py 不会触发降级 —— 断言会在陈旧状态下继续通过。
「18 次 → 2 次」这个数字只有在漏降级率为 0 时才配进 CI 当缓存层，所以必须先量它。

三个场景，每种都问同一个问题：文件变了，该降级的降了吗？
"""
from __future__ import annotations

import sys as _sys, pathlib as _pathlib
_ROOT = _pathlib.Path(__file__).resolve().parent.parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))


import json
import pathlib
import subprocess
import sys
import tempfile

import claims as C
import store


def _mk(files: dict[str, str]) -> pathlib.Path:
    d = pathlib.Path(tempfile.mkdtemp())
    for name, body in files.items():
        (d / name).write_text(body, encoding="utf-8")
    return d


def _pytest(d: pathlib.Path, test: str) -> bool:
    r = subprocess.run([sys.executable, "-m", "pytest", test, "-q", "--no-header"],
                       cwd=d, capture_output=True, text=True, timeout=60)
    return r.returncode == 0


def case_direct(tmp: pathlib.Path) -> dict:
    """单文件直接依赖：应降级，且必然降级。"""
    (tmp / "a.py").write_text("X = 1\n")
    (tmp / "test_a.py").write_text("import a\n\ndef test_x():\n    assert a.X == 1\n")
    conn = store.connect(tmp / "db1.sqlite")
    cid = C.append(conn, "a.X == 1", ev=C.Evidence("test", ["a.py"], node="test_a.py"), root=tmp)
    (tmp / "a.py").write_text("X = 2\n")
    stale = C.sweep(conn, tmp)
    still_green = _pytest(tmp, "test_a.py")      # 实际行为已变，测试会红
    return {"case": "同文件改动", "should": 1, "did": int(cid in stale or bool(stale)),
            "actually_broken": not still_green}


def case_transitive(tmp: pathlib.Path) -> dict:
    """传递依赖：a.py import b.py，只 hash a.py —— 改 b.py 时漏降级。"""
    (tmp / "b.py").write_text("K = 1\n")
    (tmp / "a.py").write_text("from b import K\n\ndef f():\n    return K\n")
    (tmp / "test_a.py").write_text("import a\n\ndef test_f():\n    assert a.f() == 1\n")
    conn = store.connect(tmp / "db2.sqlite")
    C.append(conn, "a.f() == 1", ev=C.Evidence("test", ["a.py"], node="test_a.py"), root=tmp)
    (tmp / "b.py").write_text("K = 2\n")
    stale = C.sweep(conn, tmp)
    return {"case": "传递依赖（未列 b.py）", "should": 1, "did": int(bool(stale)),
            "actually_broken": not _pytest(tmp, "test_a.py")}


def case_transitive_covered(tmp: pathlib.Path) -> dict:
    """同一传递依赖，但把 b.py 也列进证据 —— 应当降级。"""
    (tmp / "b.py").write_text("K = 1\n")
    (tmp / "a.py").write_text("from b import K\n\ndef f():\n    return K\n")
    (tmp / "test_a.py").write_text("import a\n\ndef test_f():\n    assert a.f() == 1\n")
    conn = store.connect(tmp / "db3.sqlite")
    C.append(conn, "a.f() == 1", ev=C.Evidence("test", ["a.py", "b.py"], node="test_a.py"), root=tmp)
    (tmp / "b.py").write_text("K = 2\n")
    stale = C.sweep(conn, tmp)
    return {"case": "传递依赖（已列 b.py）", "should": 1, "did": int(bool(stale)),
            "actually_broken": not _pytest(tmp, "test_a.py")}


def case_env_drift(tmp: pathlib.Path) -> dict:
    """环境漂移：依赖版本/环境变量变了，文件没变 —— hash 绑定看不见。"""
    (tmp / "a.py").write_text("PARAM = 'x'\n")
    (tmp / "test_a.py").write_text("import os, a\n\ndef test_p():\n    assert os.environ.get('MODE') is None\n")
    conn = store.connect(tmp / "db4.sqlite")
    C.append(conn, "环境未设置 MODE", ev=C.Evidence("test", ["a.py"], node="test_a.py"), root=tmp)
    stale = C.sweep(conn, tmp)
    return {"case": "环境漂移（文件未变）", "should": 1, "did": int(bool(stale)),
            "actually_broken": False}


def main() -> int:
    cases = []
    for fn in (case_direct, case_transitive, case_transitive_covered, case_env_drift):
        d = pathlib.Path(tempfile.mkdtemp())
        cases.append(fn(d))
    miss = sum(1 for c in cases if c["should"] and not c["did"])
    real_risk = sum(1 for c in cases if c["actually_broken"] and not c["did"])
    print(f"{'场景':26s} {'应降级':>4} {'实降级':>4} {'实际已坏':>6}")
    for c in cases:
        print(f"{c['case']:26s} {c['should']:>4} {c['did']:>4} {str(c['actually_broken']):>6}")
    print(f"\n漏降级 {miss}/{len(cases)} | 其中「测试真的已经变红却仍判 BACKED」{real_risk} 例")
    print("\n结论口径：漏降级率 > 0 时，claims 只能当加速器，不能当唯一判据 ——"
          "它省的是重复调用，不保证跳过的是安全的。")
    (pathlib.Path("claims_audit.json")).write_text(
        json.dumps({"cases": cases, "miss": miss, "real_risk": real_risk},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
