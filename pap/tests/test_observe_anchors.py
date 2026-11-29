"""observe 的锚点档位：大 .py 给锚点，小文件和非 .py 不给。

原来 obs 回填全文会把模型锚定在旧实现上（实测沿用旧签名），改回 stat 又丢了结构。
锚点是第三档：够它知道有哪些函数，不够它照抄旧实现。
"""
from __future__ import annotations

import pathlib

import build_system as bs
import executor


def _worker(tmp_path: pathlib.Path):
    proto = bs.load_protocol()
    mandate = {"id": "m1", "issuer": "t", "risk": "L0",
               "scope": {"paths": ["*"], "net": "deny", "fs": "readwrite"},
               "budget": {}, "ttl_sec": 60}
    return executor.Worker(tmp_path, mandate)


def test_big_py_gets_anchors(tmp_path):
    body = "\n".join(f"def f{i}(x):\n    return x + {i}\n" for i in range(30))
    (tmp_path / "big.py").write_text(body, encoding="utf-8")
    o = _worker(tmp_path).observe("big.py")
    assert o.anchors, "大文件应有锚点"
    assert "|F|f0|" in o.anchors


def test_small_py_gives_full_text(tmp_path):
    """小文件给全文，不是给空。

    只回 sha+行数的版本让模型看不到原签名，它自己编了 stack(coupons, subtotal) —— 闭环 0/6。
    """
    src = "def f():\n    return 1\n"
    (tmp_path / "small.py").write_text(src, encoding="utf-8")
    o = _worker(tmp_path).observe("small.py")
    assert o.anchors == ""
    assert o.text == src


def test_big_py_still_two_stage(tmp_path):
    body = "\n".join(f"def f{i}(x):\n    return x + {i}\n" for i in range(30))
    (tmp_path / "big.py").write_text(body, encoding="utf-8")
    w = _worker(tmp_path)
    assert w.observe("big.py").anchors and not w.observe("big.py").text
    assert w.observe("big.py", detail=True).text


def test_non_py_has_no_anchors(tmp_path):
    (tmp_path / "data.txt").write_text("x" * 5000, encoding="utf-8")
    assert _worker(tmp_path).observe("data.txt").anchors == ""


def test_anchors_not_in_line(tmp_path):
    """as_line 是日志与 PROGRESS 用的，必须保持一行，不许把锚点塞进去。"""
    body = "\n".join(f"def f{i}(x):\n    return x\n" for i in range(30))
    (tmp_path / "big.py").write_text(body, encoding="utf-8")
    line = _worker(tmp_path).observe("big.py").as_line()
    assert "\n" not in line and "def f0" not in line


def test_detail_gives_text_not_anchors(tmp_path):
    """第二次 observe 必须给出和第一次不同的东西，否则模型永远拿不到函数体。"""
    body = "\n".join(f"def f{i}(x):\n    return x + {i}\n" for i in range(30))
    (tmp_path / "big.py").write_text(body, encoding="utf-8")
    w = _worker(tmp_path)
    shallow, deep = w.observe("big.py"), w.observe("big.py", detail=True)
    assert shallow.anchors and not shallow.text
    assert deep.text and not deep.anchors
    assert "return x + 0" in deep.text      # 函数体在
    assert "return x + 0" not in shallow.anchors


def test_detail_truncates_huge_file(tmp_path):
    huge = "\n".join(f"def f{i}(x):\n    return x + {i}\n" for i in range(2000))
    (tmp_path / "huge.py").write_text(huge, encoding="utf-8")
    o = _worker(tmp_path).observe("huge.py", detail=True)
    assert "已截断" in o.text
    assert len(o.text.encode()) < executor.MAX_DETAIL_BYTES + 200


def test_detail_on_missing(tmp_path):
    o = _worker(tmp_path).observe("nope.py", detail=True)
    assert not o.exists and not o.text
