"""系统剪贴板读写（TUI 兜底；首选 Textual 的 OSC 52，读剪贴板只能靠平台命令）。"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

_TIMEOUT = 2.0


def _is_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text(errors="ignore").lower()
    except OSError:
        return False


def _ps_exe() -> str | None:
    """win32 → "powershell"；WSL → "powershell.exe"；其余 → None。"""
    if sys.platform == "win32":
        return "powershell"
    if _is_wsl() and shutil.which("powershell.exe"):
        return "powershell.exe"
    return None


def _flags() -> dict:
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if flags:
            return {"creationflags": flags}
    return {}


def _run(argv: list[str], *, timeout: float = _TIMEOUT) -> str | None:
    """运行读命令，返回 stdout 文本；失败 / 非零 / 超时返回 None（不抛）。"""
    try:
        res = subprocess.run(
            argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, **_flags())
    except Exception:
        return None
    if getattr(res, "returncode", 1) != 0:
        return None
    out = getattr(res, "stdout", b"") or b""
    if isinstance(out, (bytes, bytearray)):
        return out.decode("utf-8", errors="replace")
    return str(out)


def _pipe(argv: list[str], text: str, *, timeout: float = _TIMEOUT) -> bool:
    """把 text 喂给写命令；成功返回 True，失败 / 超时返回 False（不抛）。"""
    try:
        res = subprocess.run(
            argv, input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=timeout, **_flags())
    except Exception:
        return False
    return getattr(res, "returncode", 1) == 0


def read_clipboard() -> str:
    """读系统剪贴板文本；不可用 / 失败返回 ""。"""
    ps = _ps_exe()
    if ps:
        return _run([ps, "-NoProfile", "-NonInteractive", "-Command",
                     "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"]) or ""
    if sys.platform == "darwin":
        return _run(["pbpaste"]) or ""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        return _run(["wl-paste", "--no-newline"]) or ""
    if shutil.which("xclip"):
        return _run(["xclip", "-selection", "clipboard", "-o"]) or ""
    return ""


def write_clipboard(text: str) -> bool:
    """写系统剪贴板（文本经 base64 传，避免引号/中文问题）；失败返回 False。"""
    ps = _ps_exe()
    if ps:
        b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        script = ("$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"
                  + b64 + "')); Set-Clipboard -Value $t")
        enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        return _run([ps, "-NoProfile", "-NonInteractive", "-EncodedCommand", enc]) is not None
    if sys.platform == "darwin":
        return _pipe(["pbcopy"], text)
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        return _pipe(["wl-copy"], text)
    if shutil.which("xclip"):
        return _pipe(["xclip", "-selection", "clipboard", "-i"], text)
    return False
