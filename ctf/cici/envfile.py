"""ctf/.env 读写（纯文本行，保注释保顺序；写入用 tmp + os.replace 原子替换）。"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .providers import ROOT

ENV_HEADER = "# ctf/.env —— 由 TUI /login 或 provider 工具生成/修改（.gitignore 已忽略，别提交）\n"


def env_path() -> Path:
    return Path(ROOT) / ".env"


def is_placeholder(value: str | None) -> bool:
    """看起来是示例占位符而不是真 key（与 providers.is_placeholder_key 同口径）。"""
    v = str(value or "").strip()
    if not v:
        return True
    low = v.lower()
    if low in ("sk-xxxxxxxx", "sk-xxx", "xxx", "changeme") or set(low) <= {"x", "-", "0", "1"}:
        return True
    if "<" in v or ">" in v or low.startswith(("your", "sk-xxx", "replace")):
        return True
    return False


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def set_var(text: str, key: str, value: str) -> str:
    """已存在 `KEY=…` 行就原地替换；否则追加到末尾。其余行（含注释）原样。"""
    value = str(value).replace("\r", "").replace("\n", "").strip()
    pat = re.compile(r"^\s*" + re.escape(key) + r"\s*=")
    out: list[str] = []
    replaced = False
    for line in text.splitlines():
        if pat.match(line):
            out.append(f"{key}={value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{key}={value}")
    return "\n".join(out) + "\n"


def read_configured(path: Path | None = None) -> dict[str, str]:
    p = Path(path) if path is not None else env_path()
    return parse(p.read_text(encoding="utf-8")) if p.exists() else {}


def write_var(key: str, value: str, path: Path | None = None) -> Path:
    p = Path(path) if path is not None else env_path()
    text = p.read_text(encoding="utf-8") if p.exists() else ENV_HEADER
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    try:
        tmp.write_text(set_var(text, key, value), encoding="utf-8")
        os.replace(tmp, p)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return p
