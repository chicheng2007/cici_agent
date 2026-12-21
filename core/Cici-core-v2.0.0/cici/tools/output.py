"""输出处理：截断、落盘、二进制检测、环境脱敏。

所有工具共用这套规则——输出直接进模型上下文，格式比实现更重要。
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

#: 单次命令留在内存里的上限，超过就 kill（防 yes / cat /dev/urandom 打爆内存）
MAX_MEM_BYTES = 2 * 1024 * 1024
# [PI-ALIGN] 输出上限对齐 Pi 1.10.0（truncate.js）：2000 行 / 50KB，先到先截。
# 原版 core 是 head 6000 字符 + tail 2000 字符（共 8K），比 Pi 小 6 倍多，
# 导致逆向题里"一次读入大段反汇编"做不到，只能 sed 分页通读（v0.30 实测 16 步浪费在分页）。
MAX_LINES = 2000
MAX_BYTES = 50 * 1024
#: 二进制输出转 hexdump 的长度
HEXDUMP_BYTES = 2048

#: 分隔线。刻意不用 `----`（diff / grep / man 输出里到处都是，
#: 模型做正则或分段时容易误判工具输出结束）
_SEPARATOR = "═══ end ═══"

from .env import clean_env  # noqa: F401  (re-export：老代码从 output 导入)


def is_binary(data: bytes) -> bool:
    if not data:
        return False
    sample = data[:4096]
    if b"\x00" in sample:
        return True
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def hexdump(data: bytes, limit: int = HEXDUMP_BYTES) -> str:
    chunk = data[:limit]
    lines = []
    for off in range(0, len(chunk), 16):
        row = chunk[off : off + 16]
        left = " ".join(f"{b:02x}" for b in row[:8])
        right = " ".join(f"{b:02x}" for b in row[8:])
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        lines.append(f"{off:08x}  {left:<23}  {right:<23}  |{asc}|")
    return "\n".join(lines)


def format_size(n: int) -> str:
    if n < 1024:
        return f"{n}B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f}KB"
    return f"{n / 1024 / 1024:.1f}MB"


def _truncate_lines(text: str, *, head: bool, max_lines: int = MAX_LINES,
                    max_bytes: int = MAX_BYTES) -> tuple[str, bool, int, int]:
    """[PI-ALIGN] 按行 + 字节双维度截断（truncate.js 的 truncateHead/Tail）。

    head=True 取开头（read 用），False 取结尾（bash 用，traceback/结果在尾）。
    UTF-8 安全：逐行累加字节，不切断多字节字符。返回 (文本, 是否截断, 显示行数, 总行数)。
    """
    lines = text.split("\n")
    total_lines = len(lines)
    picked: list[str] = []
    used = 0
    truncated = False
    seq = lines if head else reversed(lines)
    for line in seq:
        b = len(line.encode("utf-8")) + (1 if picked else 0)
        if len(picked) >= max_lines or used + b > max_bytes:
            truncated = True
            break
        picked.append(line)
        used += b
    if not head:
        picked.reverse()
    return "\n".join(picked), truncated, len(picked), total_lines


def truncate_head(text: str, **kw) -> tuple[str, bool, int, int]:
    return _truncate_lines(text, head=True, **kw)


def truncate_tail(text: str, **kw) -> tuple[str, bool, int, int]:
    return _truncate_lines(text, head=False, **kw)


def render(
    *,
    tool: str,
    call: str,
    data: bytes,
    exit_code: int | None = None,
    elapsed_ms: int | None = None,
    artifact: Path | str | None = None,
    note: str | None = None,
    art_sink: Callable[[str, bytes], str] | None = None,
    truncate_mode: str = "head",  # [PI-ALIGN] bash=tail（结果在尾），read=head
) -> str:
    """把原始输出渲染成模型可读的字符串。

    形状：
        $ exec: ls -la
        exit=0 | 12 ms | 共 482 字节
        ═══ end ═══
        <内容>
        ═══ end ═══

    `art_sink(label, data) -> str`：输出超限且没有现成 artifact 时，由它落盘并返回
    显示路径。这样 list_dir / read_file 这类不经 shell 的工具也能给模型一个回溯路径。
    """
    total = len(data)
    binary = is_binary(data)

    parts = [f"$ {tool}: {call}"]

    status = []
    if exit_code is not None:
        status.append(f"exit={exit_code}")
    if elapsed_ms is not None:
        status.append(f"{elapsed_ms} ms")
    status.append(f"共 {total:,} 字节" + ("（二进制）" if binary else ""))
    if note:
        status.append(note)
    parts.append(" | ".join(status))
    parts.append(_SEPARATOR)

    text = None if binary else data.decode("utf-8", "replace")
    truncated = binary and total > HEXDUMP_BYTES
    shown = text or ""
    shown_lines = total_lines = 0
    if not binary:
        tf = truncate_tail if truncate_mode == "tail" else truncate_head
        shown, truncated, shown_lines, total_lines = tf(shown)

    # 没有现成 artifact 时，超限就自动落一份，保证模型总有路可回溯
    if truncated and artifact is None and art_sink is not None:
        try:
            artifact = art_sink(tool, data)
        except Exception:
            artifact = None

    if total == 0:
        parts.append("无输出")
    elif binary:
        body = hexdump(data)
        if truncated:
            tip = f"...[二进制只显示前 {HEXDUMP_BYTES} 字节"
            if artifact:
                tip += f"，全量见 {artifact}"
            tip += "]..."
            body += "\n" + tip
        parts.append(body)
    elif not truncated:
        parts.append(shown)
    else:
        tip = f"...[已截断：显示 {shown_lines}/{total_lines} 行 · {format_size(MAX_BYTES)} 上限"
        if artifact:
            tip += f"，全量见 {artifact}"
        tip += "]..."
        if truncate_mode == "tail":
            parts.append(tip)   # 尾部模式：提示在前，正文（尾部）在后
            parts.append(shown)
        else:
            parts.append(shown)  # 头部模式：正文在前，提示在后
            parts.append(tip)

    parts.append(_SEPARATOR)
    return "\n".join(parts)

__all__ = [
    "MAX_MEM_BYTES", "MAX_LINES", "MAX_BYTES", "HEXDUMP_BYTES",
    "clean_env", "is_binary", "hexdump", "format_size",
    "truncate_head", "truncate_tail", "render",
]
