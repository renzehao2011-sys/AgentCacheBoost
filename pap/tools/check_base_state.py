"""check_base_state.py —— 金标的基础体检：起始状态是否本来就已经通过测试。

起始即通过 = 任务在「修一个不存在的问题」，模型不动就对、动了反而挂。
这种任务测的不是能力，是运气。必须查出来。
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
CASES = ROOT / "golden/cases"


def main() -> int:
    bad = []
    for f in sorted(CASES.glob("*.json")):
        c = json.loads(f.read_text(encoding="utf-8"))
        d = pathlib.Path(tempfile.mkdtemp())
        try:
            for rel, body in c["base"].items():
                p = d / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
            (d / "tests").mkdir(exist_ok=True)
            (d / "tests/test_case.py").write_text(c["test"], encoding="utf-8")
            (d / "conftest.py").write_text(
                "import sys, pathlib\n"
                "sys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n"
                "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n", encoding="utf-8")
            r = subprocess.run([sys.executable, "-m", "pytest", "tests/test_case.py", "-q"],
                               cwd=d, capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                bad.append(c["id"])
                print(f"  {c['id']:20s} ⚠ 起始即通过（任务不成立）")
        except Exception as exc:                      # noqa: BLE001
            print(f"  {c['id']:20s} 检查失败 {type(exc).__name__}")
        finally:
            shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(bad)}/{len(list(CASES.glob('*.json')))} 条起始即通过")
    if bad:
        print("需要修:", ", ".join(bad))
    return 0


if __name__ == "__main__":
    sys.exit(main())
