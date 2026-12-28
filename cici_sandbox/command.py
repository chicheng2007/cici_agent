"""把通用 shell/Python 请求变成容器内 argv。"""
from __future__ import annotations

from pathlib import PurePosixPath

from .limits import COMMAND_BYTES, MAX_SECONDS, MIN_SECONDS
from .paths import relative_name


def build_argv(command: str, language: str = "shell") -> list[str]:
    if not isinstance(command, str) or not command.strip() or "\x00" in command:
        raise ValueError("命令不能为空或包含 NUL")
    if len(command.encode("utf-8")) > COMMAND_BYTES:
        raise ValueError(f"命令超过 {COMMAND_BYTES} 字节上限")
    if language == "shell":
        return ["/bin/sh", "-c", command]
    if language != "python":
        raise ValueError("language 必须是 shell 或 python")
    name = relative_name(command, what="Python 脚本")
    return ["/usr/local/bin/python", "-I", "-B", "-u", str(PurePosixPath("/work") / name)]


def check_timeout(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("timeout 必须是秒数")
    try:
        seconds = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("timeout 必须是数字") from exc
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError(f"timeout 必须在 {MIN_SECONDS:g} 到 {MAX_SECONDS:g} 秒之间")
    return seconds
