"""变异测试：错的和对的一起跑。

思路：把 base 代码故意改坏（施加「变异」），再跑金标的断言。
- 变红 → 断言抓住了错误（变异被杀死，**这是好的**）
- 仍绿 → 断言太弱或根本是摆设（变异存活，**这是问题**）

金标 PASS 只说明模型把代码写对了，不说明测试能抓住「写错了」。
这两个是两件事，本工具测后一件。

用法：
    python3 tools/mutation_check.py              # 全部金标（慢，约 3 分钟）
    python3 tools/mutation_check.py g01 g12      # 指定条目
    python3 tools/mutation_check.py --sample 3   # 每条只取 3 个变异（run.sh 用）

输出：每条金标的 kill rate = 杀死数 / 变异数。

存活变异分两类，处理方式完全不同：

  1. 等价变异 —— 改了行为和没改一样（如给未使用的常量 +1）。
     合法存活，**不用管**。

  2. 未覆盖变异 —— 改了行为，但金标的测试本来就不测那个分支。
     例如 g04 的任务是「修 int 返回」，测试只测 pct 分支；
     此时改坏 amount 分支不会变红，**这是设计如此，不是缺陷**。

因此 kill rate 不是越高越好，而是要分清存活的是哪一类。
低于 50% 才需要人工看一眼。
"""
from __future__ import annotations

import ast
import copy
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

CASES = pathlib.Path(__file__).resolve().parent.parent / "golden" / "cases"
PYTEST_TIMEOUT = 60


# ---------------------------------------------------------------- 变异算子

class _Mutator(ast.NodeTransformer):
    """按「第 n 个可变异节点」施加一处变异。

    每次只改一处——这是变异测试的规矩。一次改多处，分不清是哪个变异被杀。
    """

    CMP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
           ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
    BIN = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.FloorDiv, ast.FloorDiv: ast.Mult}

    def __init__(self, target: int):
        self.target = target
        self.seen = 0
        self.done = False

    def _hit(self) -> bool:
        take = self.seen == self.target
        self.seen += 1
        if take:
            self.done = True
        return take

    def visit_Compare(self, node):
        self.generic_visit(node)
        if node.ops and type(node.ops[0]) in self.CMP and self._hit():
            node.ops = [self.CMP[type(node.ops[0])]()] + node.ops[1:]
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if type(node.op) in self.BIN and self._hit():
            node.op = self.BIN[type(node.op)]()
        return node

    def visit_Constant(self, node):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool) and self._hit():
            return ast.Constant(value=node.value + 1)
        return node

    def visit_AugAssign(self, node):
        self.generic_visit(node)
        if type(node.op) in self.BIN and self._hit():
            node.op = self.BIN[type(node.op)]()
        return node


def count_sites(src: str) -> int:
    tree = ast.parse(src)
    m = _Mutator(-1)          # target=-1 永不命中，只数数
    m.visit(tree)
    return m.seen


def mutate(src: str, n: int) -> str | None:
    """在 src 上施加第 n 号变异，返回新源码；无法变异返回 None。"""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    m = _Mutator(n)
    new = m.visit(copy.deepcopy(tree))
    if not m.done:
        return None
    try:
        ast.fix_missing_locations(new)
        return ast.unparse(new)
    except Exception:                                     # noqa: BLE001
        return None


# ---------------------------------------------------------------- 执行

def run_case(case: dict, src_override: dict | None = None) -> bool:
    """跑一条金标的断言；src_override 提供时用它替换 base。返回 True=PASS。"""
    d = pathlib.Path(tempfile.mkdtemp(prefix="mut_"))
    try:
        src = src_override if src_override is not None else case["base"]
        for rel, body in src.items():
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        (d / "tests").mkdir(exist_ok=True)
        (d / "tests/test_case.py").write_text(case["test"], encoding="utf-8")
        (d / "conftest.py").write_text(
            "import sys, pathlib\n"
            "sys.path.insert(0, str(pathlib.Path(__file__).parent / 'src'))\n"
            "sys.path.insert(0, str(pathlib.Path(__file__).parent))\n", encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "pytest", "tests/test_case.py", "-q"],
                           cwd=d, capture_output=True, text=True, timeout=PYTEST_TIMEOUT)
        return r.returncode == 0
    except Exception:                                     # noqa: BLE001
        return False
    finally:
        shutil.rmtree(d, ignore_errors=True)


def check_one(path: pathlib.Path, sample: int = 0) -> dict:
    case = json.loads(path.read_text(encoding="utf-8"))
    cid = case["id"]
    kills = total = 0
    survivors: list[str] = []

    for rel, body in case["base"].items():
        sites = count_sites(body)
        step = max(1, sites // sample) if sample else 1
        for n in range(0, sites, step):
            mutated = mutate(body, n)
            if mutated is None or mutated == body:
                continue
            total += 1
            src = dict(case["base"])
            src[rel] = mutated
            if run_case(case, src):
                survivors.append(f"{rel}#{n}")
            else:
                kills += 1

    rate = kills / total if total else 0.0
    return {"id": cid, "kills": kills, "total": total, "rate": rate,
            "survivors": survivors[:6]}


def main(argv: list[str]) -> int:
    files = sorted(CASES.glob("*.json"))
    args = argv[1:]
    sample = 0
    if "--sample" in args:
        i = args.index("--sample")
        sample = int(args[i + 1])
        args = args[:i] + args[i + 2:]
    if args:
        want = set(args)
        files = [f for f in files if f.stem in want or f.stem.split("_")[0] in want]
    if not files:
        print("没有匹配的金标")
        return 1

    print(f"变异测试：{len(files)} 条金标\n")
    print(f"{'条':24s} {'杀死/总数':>10s}  {'kill rate':>9s}")
    print("-" * 50)
    rows, weak = [], []
    for f in files:
        r = check_one(f, sample)
        rows.append(r)
        flag = "⚠" if r["rate"] < 0.5 else " "
        print(f"{flag}{r['id']:23s} {r['kills']:>4d}/{r['total']:<5d}  {r['rate']:>8.0%}")
        if r["rate"] < 0.5:
            weak.append(r)

    tot_k = sum(r["kills"] for r in rows)
    tot_n = sum(r["total"] for r in rows)
    print("-" * 50)
    print(f"{'合计':24s} {tot_k:>4d}/{tot_n:<5d}  {tot_k/tot_n if tot_n else 0:>8.0%}")

    if weak:
        print(f"\n⚠ {len(weak)} 条 kill rate < 50%，断言抓不住「写错」：")
        for r in weak:
            print(f"   {r['id']}: 存活变异 {r['survivors']}")
        print("\n   处理：加一条能区分该变异的断言，或确认这个变异其实等价（改不改都一样）")
    else:
        print("\n全部 >= 50%：断言对错误敏感")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
