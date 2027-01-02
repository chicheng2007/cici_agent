"""ctf/.env 读写（纯文本行，保注释保顺序）。

写入：同目录 `tempfile.mkstemp` → 写 → `flush` + `os.fsync` → `chmod 0600` → `os.replace`
（原子替换、并发不互相踩、不留 `.tmp`）；`delete_var` 删行保注释。
"""
from __future__ import annotations

import os
import re
import tempfile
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


def delete_var(text: str, key: str) -> str:
    """删掉 `KEY=…` 行（注释与其他行不动）；不存在则原样返回。"""
    pat = re.compile(r"^\s*" + re.escape(key) + r"\s*=")
    out = [line for line in text.splitlines() if not pat.match(line)]
    return ("\n".join(out) + "\n") if out else ""


def read_configured(path: Path | None = None) -> dict[str, str]:
    p = Path(path) if path is not None else env_path()
    return parse(p.read_text(encoding="utf-8")) if p.exists() else {}


def _atomic_write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, p)
        try:
            os.chmod(p, 0o600)          # 旧文件可能是 0644，写一次就收紧
        except OSError:
            pass
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def write_var(key: str, value: str, path: Path | None = None) -> Path:
    return write_vars({key: value}, path=path)


def remove_var(key: str, path: Path | None = None) -> Path:
    """删掉 `KEY=…` 行（原子 0600 写回）。"""
    return write_vars({}, deletes=(key,), path=path)


def write_vars(updates: dict[str, str], *, deletes=(), path: Path | None = None) -> Path:
    """一次原子写入多个键（updates 先写、deletes 后删），全程 0600 + fsync。"""
    p = Path(path) if path is not None else env_path()
    text = p.read_text(encoding="utf-8") if p.exists() else ENV_HEADER
    for k, v in (updates or {}).items():
        text = set_var(text, k, v)
    for k in deletes or ():
        text = delete_var(text, k)
    _atomic_write(p, text)
    return p
