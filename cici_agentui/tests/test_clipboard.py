"""系统剪贴板兜底读写（monkeypatch subprocess.run，不碰真实剪贴板）。"""
from __future__ import annotations

import base64
import re
import subprocess
import sys
from types import SimpleNamespace

from agentui import clipboard


def test_win32_read_uses_powershell(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    calls = []

    def fake_run(argv, **kw):
        calls.append((argv, kw))
        return SimpleNamespace(returncode=0, stdout="hello\n")

    monkeypatch.setattr(clipboard.subprocess, "run", fake_run)
    assert clipboard.read_clipboard() == "hello\n"
    argv = calls[0][0]
    assert argv[0] == "powershell"
    assert any("Get-Clipboard -Raw" in a for a in argv)

    def boom(*a, **k):
        raise FileNotFoundError("no powershell")

    monkeypatch.setattr(clipboard.subprocess, "run", boom)
    assert clipboard.read_clipboard() == ""


def test_linux_xclip_and_wl_paste(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(clipboard, "_is_wsl", lambda: False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=b"from-xclip\n")

    monkeypatch.setattr(clipboard.subprocess, "run", fake_run)

    monkeypatch.setattr(clipboard.shutil, "which",
                        lambda n: "/usr/bin/xclip" if n == "xclip" else None)
    assert clipboard.read_clipboard() == "from-xclip\n"
    assert calls[-1] == ["xclip", "-selection", "clipboard", "-o"]

    calls.clear()
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setattr(
        clipboard.shutil, "which",
        lambda n: f"/usr/bin/{n}" if n in ("wl-paste", "xclip") else None)
    assert clipboard.read_clipboard() == "from-xclip\n"
    assert calls[-1] == ["wl-paste", "--no-newline"]


def test_win32_write_base64_encodes_text(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    calls = []

    def fake_run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(clipboard.subprocess, "run", fake_run)
    assert clipboard.write_clipboard("中文测试") is True
    argv = calls[-1]
    enc = argv[argv.index("-EncodedCommand") + 1]
    script = base64.b64decode(enc).decode("utf-16-le")
    assert "Set-Clipboard -Value $t" in script
    m = re.search(r"FromBase64String\('([^']+)'\)", script)
    assert m is not None
    assert base64.b64decode(m.group(1)).decode("utf-8") == "中文测试"


def test_failures_and_timeout_return_empty_or_false(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    monkeypatch.setattr(clipboard.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=1, stdout=b""))
    assert clipboard.read_clipboard() == ""
    assert clipboard.write_clipboard("x") is False

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("cmd", 2)

    monkeypatch.setattr(clipboard.subprocess, "run", timeout)
    assert clipboard.read_clipboard() == ""
    assert clipboard.write_clipboard("x") is False
