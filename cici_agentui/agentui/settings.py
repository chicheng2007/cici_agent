"""TUI 持久化设置（~/.cici_tui_settings.json；不在仓库里，/update 的 git pull 清不掉）。"""
from __future__ import annotations

import json
import os
from pathlib import Path

SETTINGS_PATH = Path.home() / ".cici_tui_settings.json"
DEFAULTS = {"self_tools": False, "team": False, "computer_use": False,
            "dev": False, "tips": True, "tools": None}   # tools=None → 跟 bridge 默认（files,py）


def _resolve(path: Path | None) -> Path:
    # 调用时再取 SETTINGS_PATH，方便测试 monkeypatch 模块常量
    return Path(path) if path is not None else Path(SETTINGS_PATH)


def load_settings(path: Path | None = None) -> dict:
    """{**DEFAULTS, **已保存的}；多出来的键原样保留；缺文件/坏 JSON/非 dict → 只回 DEFAULTS，不抛。"""
    p = _resolve(path)
    saved: dict = {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            saved = raw
    except (OSError, json.JSONDecodeError, ValueError):
        saved = {}
    out = dict(DEFAULTS)
    out.update(saved)
    return out


def save_settings(d: dict, path: Path | None = None) -> None:
    """先读现有文件（保留未知键）→ update(d) → 原子写（tmp + os.replace）。"""
    p = _resolve(path)
    existing: dict = {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            existing = raw
    except (OSError, json.JSONDecodeError, ValueError):
        existing = {}
    existing.update(d or {})
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    try:
        tmp.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        os.replace(tmp, p)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
