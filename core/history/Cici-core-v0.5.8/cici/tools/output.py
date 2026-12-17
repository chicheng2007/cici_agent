"""输出处理：截断、落盘、二进制检测、环境脱敏。

所有工具共用这套规则——输出直接进模型上下文，格式比实现更重要。
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

#: 单次命令留在内存里的上限，超过就 kill（防 yes / cat /dev/urandom 打爆内存）
MAX_MEM_BYTES = 2 * 1024 * 1024
#: 返回给模型的头 / 尾**字符数**。尾很重要：traceback、编译错误、最终结果都在尾部
HEAD_CHARS = 6000
TAIL_CHARS = 2000
#: 二进制输出转 hexdump 的长度
HEXDUMP_BYTES = 2048

#: 分隔线。刻意不用 `----`（diff / grep / man 输出里到处都是，
#: 模型做正则或分段时容易误判工具输出结束）
_SEPARATOR = "═══ end ═══"

#: 白名单：只有这些前缀的环境变量会传给子进程。
#: 反过来做（黑名单）永远追不上新出现的密钥变量名（AWS_ACCESS_KEY_ID / DATABASE_URL / ...）。
ENV_ALLOW_PREFIX = (
    "PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "USER", "USERNAME",
    "SHELL", "TMP", "TMPDIR", "TEMP", "XDG_", "PYTHON", "EDITOR", "PAGER",
    "NODE_", "GOPATH", "GOROOT", "VIRTUAL_ENV", "CONDA",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    # Windows 必需：缺 SystemRoot / COMSPEC 时 cmd.exe 展不开 %SystemRoot%\system32，
    # 系统命令全部找不到；缺 APPDATA/LOCALAPPDATA 时 pip/pytest/git 读不到用户级配置。
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
    "PROGRAMDATA", "PROGRAMFILES", "COMMONPROGRAMFILES", "PROCESSOR_", "NUMBER_OF_PROCESSORS",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
)
#: 白名单里若出现这些片段，仍然剔除（防 MYTOKEN_PATH 这类命名）
_SECRET_MARKERS = ("API_KEY", "APIKEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD",
                   "CREDENTIAL", "PRIVATE")


def clean_env(env: dict[str, str], *, passthrough: bool | None = None) -> dict[str, str]:
    """只保留白名单变量的值，其余一律不传给子进程。

    不做这一步，模型一句 `exec: env` 就能把 API key / 数据库连接串 / SSH 私钥
    打进 JSONL 和上下文。黑名单不可靠：新供应商的变量名永远在你的名单之外。
    需要调试时设 `CICI_ENV_PASSTHROUGH=1`。
    """
    if passthrough is None:
        passthrough = env.get("CICI_ENV_PASSTHROUGH") == "1"
    if passthrough:
        return {k: v for k, v in env.items() if not k.upper().startswith("CICI_")}

    out: dict[str, str] = {}
    for k, v in env.items():
        ku = k.upper()
        if ku.startswith("CICI_"):
            continue
        if any(m in ku for m in _SECRET_MARKERS):
            continue
        if any(ku.startswith(p) for p in ENV_ALLOW_PREFIX):
            out[k] = v
    return out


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
    if not binary:
        truncated = total > len((text or "")[: HEAD_CHARS + TAIL_CHARS].encode("utf-8"))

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
        parts.append(text or "")
    else:
        head = (text or "")[:HEAD_CHARS]
        tail = (text or "")[-TAIL_CHARS:]
        omitted = max(total - len(head.encode("utf-8")) - len(tail.encode("utf-8")), 0)
        tip = f"...[已截断 {omitted:,} 字节"
        if artifact:
            tip += f"，全量见 {artifact}"
        tip += "]..."
        parts.append(head)
        parts.append(tip)
        parts.append(tail)

    parts.append(_SEPARATOR)
    return "\n".join(parts)
