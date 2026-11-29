"""🔴 安卓皮：全部赶进这里。core 一个字节都不许引用本文件。

三色审计判据一行：删掉这行，换到 CLI 场景它还成立 → 律；不成立 → 皮。
本文件整体是皮：包名、Activity 栈、坐标点击、无障碍 node id、adb 重连逻辑。

它只实现两个东西：把 Worker 的 observe / act / verify 三原语接到 adb 上，
其余（何时停、失败退几步、预算、落盘、verify 铁律）仍由 core 控制律决定。

换场景不换这三个名字：
  浏览器 → DOM + a11y tree / click / 断言
  CLI    → stdout + exit_code          （见 executor.Worker）
  文件   → ast diff / write / 测试通过
  IM 桥  → 消息流 + 已读回执
"""
from __future__ import annotations

import hashlib
import re
import shlex
import subprocess

ADB = "adb"
SERIAL = "SERIAL_PLACEHOLDER"
APP = "com.example.app"
ACTIVITY = "com.example.app/.MainActivity"
TAP_COORD = "540 1200"
ADB_RECONNECT_TRIES = 3


def _sh(cmd: str, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=timeout)


def _ensure_device() -> None:
    for _ in range(ADB_RECONNECT_TRIES):
        if _sh(f"{ADB} -s {SERIAL} get-state").stdout.strip() == "device":
            return
        _sh(f"{ADB} -s {SERIAL} reconnect offline")
    raise RuntimeError("adb 重连失败：暴露实际报错，不要给通用模板")


class AndroidAdapter:
    """皮。以 Worker 的三原语为接口，不往外泄任何安卓概念。"""

    def __init__(self, serial: str = SERIAL, app: str = APP) -> None:
        self.serial = serial
        self.app = app

    # observe：adb screenshot + uiautomator dump
    def observe(self, target: str = "screen") -> dict:
        _ensure_device()
        _sh(f"{ADB} -s {self.serial} exec-out uiautomator dump /dev/tty")
        xml = _sh(f"{ADB} -s {self.serial} shell cat /sdcard/window_dump.xml").stdout
        nodes = [{"id": m.group(1), "text": m.group(2)}
                 for m in re.finditer(r'resource-id="([^"]+)"[^>]*text="([^"]*)"', xml)]
        _sh(f"{ADB} -s {self.serial} exec-out screencap -p > /tmp/obs.png")
        png = open("/tmp/obs.png", "rb").read() if __import__("os").path.exists("/tmp/obs.png") else b""
        return {"target": target, "nodes": nodes,
                "sha": hashlib.sha256(png).hexdigest()[:12], "size": len(png)}

    # act：tap / swipe / input（坐标点击属于皮，故在此）
    def act(self, op: str, payload: str = "", coords: str = TAP_COORD, dry_run: bool = True) -> dict:
        cmds = {
            "tap": f"{ADB} -s {self.serial} shell input tap {coords}",
            "swipe": f"{ADB} -s {self.serial} shell input swipe {coords}",
            "input": f"{ADB} -s {self.serial} shell input text {shlex.quote(payload)}",
            "launch": f"{ADB} -s {self.serial} shell am start -n {ACTIVITY}",
            "keyevent": f"{ADB} -s {self.serial} shell input keyevent {payload}",
        }
        if op not in cmds:
            raise ValueError(f"未知 op: {op}")
        if dry_run:
            return {"applied": False, "diff": f"+ {cmds[op]}", "stat": "+1/-0"}
        r = _sh(cmds[op])
        return {"applied": r.returncode == 0, "stdout": r.stdout.strip(),
                "stdout_hash": hashlib.sha256(r.stdout.encode()).hexdigest()[:8]}

    # verify：屏幕比对 + exit_code
    def verify(self, expect_sha: str = "", threshold: float = 0.97) -> str:
        obs = self.observe()
        if not expect_sha:
            return "FAIL(E_NO_BASELINE)"
        return "PASS(1.000)" if obs["sha"] == expect_sha else "FAIL(E_UI_DIFF)"
