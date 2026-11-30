"""executor.py —— Worker 只有 observe / act / verify 三原语 + 一张 allowlist。

act 默认产 diff，不产 apply（红线 2）。L2 永远需要人工点头，没有「这次比较稳」。
换场景只换 adapter：浏览器 = DOM+a11y；CLI = stdout+exit_code；文件 = ast diff+测试。
"""
from __future__ import annotations

import difflib

import ast

import code_anchors
import fnmatch
import hashlib
import pathlib
import subprocess
from dataclasses import dataclass

import build_system as bs

PROTO = bs.load_protocol()
ALLOW = PROTO["l0"]["allowlist"]
DENY = PROTO["l0"]["denylist"]


ANCHOR_MIN_LINES = 40   # 小文件的锚点和全文差不多长，生成反而是噪声
MAX_DETAIL_BYTES = 8000 # 展开也不是无限给：超大文件照样会挤爆上下文


@dataclass
class Observation:
    target: str
    exists: bool
    sha: str
    size: int
    anchors: str = ""     # 结构锚点，仅大 .py 文件有；原来回填全文锚定旧接口，回锚点只给结构
    text: str = ""        # 展开后的全文，只有 detail=True 时填；与 anchors 互斥

    def as_line(self) -> str:
        return f"obs {self.target} sha:{self.sha} {self.size}B" if self.exists else f"obs {self.target} MISSING"


def _signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple:
    """函数的参数结构：(位置参数名, 默认值个数, *args名, **kwargs名)。

    只比"结构"不比注解与默认值 —— 这些是允许改的（任务常要求改默认值），
    但参数个数与顺序一旦变化，调用方就会断。
    """
    a = fn.args
    return (tuple(x.arg for x in a.args),
            len(a.defaults),
            a.vararg.arg if a.vararg else None,
            a.kwarg.arg if a.kwarg else None)


def _find_function(tree: ast.AST, name: str):
    for sub in ast.walk(tree):
        if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name == name:
            return sub
    return None


class Worker:
    def __init__(self, root: str | pathlib.Path, mandate: dict) -> None:
        self.root = pathlib.Path(root)
        self.mandate = mandate
        self.risk = mandate.get("risk", "L1")

    # —— allowlist 是唯一门禁，不在表里直接拒绝 ——
    def _allowed(self, rel: str) -> bool:
        if not any(fnmatch.fnmatch(rel, p) for p in ALLOW):
            return False
        return not any(fnmatch.fnmatch(rel, p) for p in DENY)

    def observe(self, target: str, detail: bool = False) -> Observation:
        """detail=False 给锚点（结构），True 给全文（展开）。

        两段式：第一次锚点让模型知道改哪里，第二次全文让它真的能改。
        只有锚点没有展开时，实测闭环 0/3 —— 模型反复 observe 同一张表，最后乱改。
        """
        p = self.root / target
        if not p.exists():
            return Observation(target, False, "", 0)
        if p.is_dir():
            # 模型会请求 observe 一个目录（实测 src/）。列出可改文件，别抛异常把整条闭环带走。
            files = sorted(q.name for q in p.iterdir() if q.is_file())
            return Observation(target, True, "", len(files), "",
                               "目录，包含：" + ", ".join(files[:40]))
        try:
            b = p.read_bytes()
        except OSError as exc:
            # 读不了就说读不了。观察是只读动作，任何 OSError 都不该中断闭环。
            return Observation(target, True, "", 0, "", f"读取失败：{exc.strerror}")
        if detail:
            try:
                body = b.decode("utf-8")
            except UnicodeDecodeError:
                return Observation(target, True, hashlib.sha256(b).hexdigest()[:12], len(b))
            if len(b) > MAX_DETAIL_BYTES:
                body = body[:MAX_DETAIL_BYTES] + "\n# …（已截断）"
            return Observation(target, True, hashlib.sha256(b).hexdigest()[:12], len(b), "", body)
        anchors = text = ""
        if p.suffix == ".py":
            try:
                body_src = b.decode("utf-8")
            except UnicodeDecodeError:
                body_src = ""
            if body_src and len(body_src.splitlines()) < ANCHOR_MIN_LINES:
                # 小文件直接给全文：锚点对它没意义，只给 sha+行数等于什么都没给。
                # 实测过这个错：只回 stat 时模型看不到原签名，自己编了 stack(coupons, subtotal)。
                text = body_src
            elif body_src:
                try:
                    anchors = code_anchors.anchors(body_src)
                except SyntaxError:
                    text = body_src      # 解析不了就别装聪明，原样给
        return Observation(target, True, hashlib.sha256(b).hexdigest()[:12], len(b),
                           anchors, text)

    def act(self, target: str, new_text: str, dry_run: bool = True) -> dict:
        if not self._allowed(target):
            raise PermissionError(f"{target} 不在 allowlist")
        p = self.root / target
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        diff = "".join(difflib.unified_diff(
            old.splitlines(True), new_text.splitlines(True),
            fromfile=f"a/{target}", tofile=f"b/{target}"))
        stat = _stat(old, new_text)
        if self.risk == "L2":
            return {"applied": False, "diff": diff, "stat": stat, "reason": "L2 需人工点头"}
        if dry_run:
            return {"applied": False, "diff": diff, "stat": stat, "reason": "dry_run"}
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(new_text, encoding="utf-8")
        return {"applied": True, "diff": diff, "stat": stat,
                "hash": hashlib.sha256(p.read_bytes()).hexdigest()[:12]}

    def set_docstring(self, target: str, name: str, new_doc: str,
                      dry_run: bool = True) -> dict:
        """只换函数的 docstring，函数体一个字节不动。

        为什么需要它：任务说「补 docstring」时，模型会直接给一段 docstring 字符串
        （而不是整个 def）。实测 g16 三次里有两次是这样 —— 那时用 replace_function
        会判「没有 def」，把正确意图当成格式错误，白烧两轮。
        """
        path = self.root / target
        old = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(old)
        except SyntaxError as exc:
            raise ValueError(f"{target} 本身不是合法 Python：{exc.msg}") from exc
        fn = _find_function(tree, name)
        if fn is None:
            raise ValueError(f"{target} 里没有 def {name}")

        doc = new_doc.strip()
        for q in ('"""', "'''"):
            if doc.startswith(q) and doc.endswith(q) and len(doc) > 5:
                doc = doc[3:-3].strip()
        if not doc:
            raise ValueError(f"{name} 的新 docstring 是空的")

        lines = old.splitlines(True)
        b0 = fn.body[0]
        has_doc = (isinstance(b0, ast.Expr) and isinstance(b0.value, ast.Constant)
                   and isinstance(b0.value.value, str))
        if has_doc:
            start, end = b0.lineno - 1, b0.end_lineno
            indent = " " * b0.col_offset
        else:
            start = end = fn.body[0].lineno - 1
            indent = " " * fn.body[0].col_offset

        quoted = '"""'
        body = f"{indent}{quoted}\n" + "".join(
            f"{indent}{ln}\n" if ln.strip() else "\n" for ln in doc.splitlines()) + f"{indent}{quoted}\n"
        text = "".join(lines[:start]) + body + "".join(lines[end:])

        try:
            new_tree = ast.parse(text)
        except SyntaxError as exc:
            raise ValueError(f"{name} 改完不是合法 Python：{exc.msg}") from exc
        new_fn = _find_function(new_tree, name)
        if new_fn is None:
            raise ValueError(f"改完找不到 def {name}")
        if _signature(new_fn) != _signature(fn):
            raise ValueError(f"{name} 的签名被改了，但这次只该换 docstring")

        diff = "".join(difflib.unified_diff(
            old.splitlines(True), text.splitlines(True),
            fromfile=f"a/{target}", tofile=f"b/{target}"))
        if not dry_run:
            path.write_text(text, encoding="utf-8")
        return {"applied": True, "stat": _stat(old, text),
                "hash": hashlib.sha256(text.encode()).hexdigest()[:12],
                "diff": diff, "docstring_only": True}

    def replace_function(self, target: str, name: str, new_src: str,
                         dry_run: bool = True, allow_signature_change: bool = False) -> dict:
        """只替换一个函数的源码，文件其余字节原样保留。

        为什么要它：185 行的文件让模型整份重写，输出会被预算截断，
        `load_protocol` 这类函数直接丢 —— 实测 L4 两组都 0/5 且报同一个 ImportError。
        编辑粒度才是那个规模的瓶颈，不是看得见看不见。

        用 AST 定位行范围，不用正则：缩进、装饰器、嵌套都能对上。
        """
        if not self._allowed(target):
            raise PermissionError(f"{target} 不在 allowlist")
        p = self.root / target
        if not p.exists():
            raise FileNotFoundError(target)
        old = p.read_text(encoding="utf-8")
        try:
            tree = ast.parse(old)
        except SyntaxError as exc:
            # 上一轮把文件写坏了也要能报出来，不能让执行体崩掉 —— 崩溃会中断整条闭环
            raise ValueError(f"{target} 当前不是合法 Python：{exc.msg}（第 {exc.lineno} 行）") from exc
        node = None
        for sub in ast.walk(tree):
            if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name == name:
                node = sub
                break
        body = new_src.rstrip("\n") + "\n"
        if node is None:
            # 函数不存在 = 新增（任务里「增加 X 函数」是常见要求）。
            # 原实现直接 KeyError，导致「不能新增」被误判成「模型不会写」——
            # 实测 g06 撞了 6 次，全是这堵墙。追加到末尾后再 AST 校验一次。
            text = old.rstrip("\n") + "\n\n\n" + body
            try:
                ast.parse(text)
            except SyntaxError as exc:
                raise ValueError(f"新增 {name} 后不是合法 Python：{exc.msg}") from exc
            diff = "".join(difflib.unified_diff(
                old.splitlines(True), text.splitlines(True),
                fromfile=f"a/{target}", tofile=f"b/{target}"))
            stat = _stat(old, text)
            if self.risk == "L2":
                return {"applied": False, "diff": diff, "stat": stat, "reason": "L2 需人工点头"}
            if dry_run:
                return {"applied": False, "diff": diff, "stat": stat, "reason": "dry_run"}
            p.write_text(text, encoding="utf-8")
            return {"applied": True, "diff": diff, "stat": stat, "added": name}
        # 替换后的新函数要能解析出来 —— 模型常在这三处翻车：
        #   改名/删函数（g05 → ImportError: cannot import name 'stack'）
        #   改签名（g16 任务只是补 docstring，它把参数改了）
        #   删分支（g12 把 threshold 删了）
        try:
            new_tree = ast.parse(body)
        except SyntaxError as exc:
            raise ValueError(f"{name} 的新源码不是合法 Python：{exc.msg}") from exc
        new_fn = _find_function(new_tree, name)
        if new_fn is None:
            raise ValueError(
                f"你写的代码里没有 def {name} —— 任务要求修改它，不是改名或删除。"
                f"请保持函数名 `{name}` 不变，只改函数体内的实现。")
        if not allow_signature_change and _signature(new_fn) != _signature(node):
            before = _signature(node)
            after = _signature(new_fn)
            raise ValueError(
                f"{name} 的参数列表被改了：{before[0]} → {after[0]}。"
                f"任务没有要求改签名。请保持原签名 {before[0]} 不变，只改函数体里的实现。")

        lines = old.splitlines(True)
        start = min([d.lineno for d in node.decorator_list] + [node.lineno]) - 1
        end = node.end_lineno
        removed = end - start
        added = body.count("\n")
        if removed >= 12 and added < removed * 0.5:
            # 例如 20 行的函数被 6 行取代 —— 多半是「顺手简化」，会把别人的分支删掉。
            raise ValueError(
                f"{name} 原来 {removed} 行，你只写了 {added} 行。"
                f"如果只是改其中一处，请保留其余部分，不要整份重写。"
                f"（提示：在原文基础上改，而不是重新写一遍。）")
        text = "".join(lines[:start]) + body + "".join(lines[end:])
        diff = "".join(difflib.unified_diff(
            old.splitlines(True), text.splitlines(True),
            fromfile=f"a/{target}", tofile=f"b/{target}"))
        stat = _stat(old, text)
        if self.risk == "L2":
            return {"applied": False, "diff": diff, "stat": stat, "reason": "L2 需人工点头"}
        if dry_run:
            return {"applied": False, "diff": diff, "stat": stat, "reason": "dry_run"}
        p.write_text(text, encoding="utf-8")
        return {"applied": True, "diff": diff, "stat": stat,
                "hash": hashlib.sha256(p.read_bytes()).hexdigest()[:12]}

    def verify(self, test_path: str, threshold: float = 0.97) -> tuple[str, str]:
        """CLI 适配器：stdout + exit_code。返回 ("PASS(1.000)"|"FAIL(E1)", 证据片段)。"""
        try:
            r = subprocess.run(["python3", "-m", "pytest", test_path, "-q", "--no-header"],
                               cwd=self.root, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return "FAIL(E_TIMEOUT)", "timeout"
        passed = r.returncode == 0
        out = (r.stdout or r.stderr).strip().splitlines()
        if passed:
            return "PASS(1.000)", (out[-1][:120] if out else "")
        # 失败时只回「3 failed」等于让模型闭着眼睛重试：它不知道哪条挂了、断言差多少。
        # 三种行都要：FAILED（测试名 + 断言）、ERROR（收集期错误）、E   （SyntaxError 的行号）。
        # 少了第三种，模型写出语法错误后只会看到 "1 error"，然后继续瞎改 —— 实测如此。
        failed = [ln.strip() for ln in out if ln.startswith(("FAILED", "ERROR"))][:2]
        errs = [ln.strip() for ln in out if ln.startswith("E   ")][:2]
        summary = out[-1][:60] if out else ""
        body = " | ".join(failed + errs)
        return "FAIL(E1)", ((body + " || " + summary) if body else summary)[:500]


def _stat(old: str, new: str) -> str:
    plus = minus = 0
    for ln in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm=""):
        if ln.startswith("+") and not ln.startswith("+++"):
            plus += 1
        elif ln.startswith("-") and not ln.startswith("---"):
            minus += 1
    return f"+{plus}/-{minus}"
