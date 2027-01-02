"""输出处理：截断、落盘、二进制检测、环境脱敏。

所有工具共用这套规则——输出直接进模型上下文，格式比实现更重要。
"""
from __future__ import annotations

import codecs
import os
from pathlib import Path
from typing import Callable

from .policy import is_dev

#: 单次命令留在内存里的上限，超过就 kill（防 yes / cat /dev/urandom 打爆内存）
MAX_MEM_BYTES = 2 * 1024 * 1024
#: 返回给模型的头 / 尾**字符数**。尾很重要：traceback、编译错误、最终结果都在尾部
#: 对齐 Pi：头 50KB（一次读入大段反汇编，免 sed 分页），尾 10KB。
#: 环境变量 CICI_TOOL_HEAD_CHARS / CICI_TOOL_TAIL_CHARS 可覆盖。
HEAD_CHARS = 50 * 1024
TAIL_CHARS = 10 * 1024
#: 单行超长折叠（#16 2.1）：> LINE_MAX 字符的行留前/后 LINE_KEEP；无明显空白的 base64/hex 只留 BLOB_KEEP
LINE_MAX = 2000
LINE_KEEP = 1000
BLOB_KEEP = 512
#: 二进制输出转 hexdump 的长度
HEXDUMP_BYTES = 2048


def _env_chars(name: str, default: int) -> int:
    """读正整数环境变量覆盖值；没设 / 非法 / <=0 都用默认值。"""
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return val if val > 0 else default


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
)
#: 白名单里若出现这些片段，仍然剔除（防 MYTOKEN_PATH 这类命名）
_SECRET_MARKERS = ("API_KEY", "APIKEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD",
                   "CREDENTIAL", "PRIVATE")


def _env_extra(env: dict[str, str]) -> set[str]:
    """`CICI_ENV_EXTRA=NAME1,NAME2`：显式放行的变量名（大写集合）。"""
    raw = str(env.get("CICI_ENV_EXTRA") or "")
    return {x.strip().upper() for x in raw.split(",") if x.strip()}


def _is_secret_name(k: str) -> bool:
    ku = str(k or "").upper()
    return any(m in ku for m in _SECRET_MARKERS)


def clean_env(env: dict[str, str], *, passthrough: bool | None = None) -> dict[str, str]:
    """只保留白名单变量的值，其余一律不传给子进程。

    不做这一步，模型一句 `exec: env` 就能把 API key / 数据库连接串 / SSH 私钥
    打进 JSONL 和上下文。黑名单不可靠：新供应商的变量名永远在你的名单之外。
    需要调试时设 `CICI_ENV_PASSTHROUGH=1`。

    dev 模式 / passthrough：其余变量照传，但**密钥类名字仍然剔除**（API_KEY / TOKEN /
    SECRET / PASSWORD / PASSWD / CREDENTIAL / PRIVATE）—— 真需要放某个，把它写进
    `CICI_ENV_EXTRA=NAME1,NAME2`（两种模式都生效）。
    """
    extra = _env_extra(env)

    def _keep(k: str) -> bool:
        ku = k.upper()
        if ku == "CICI_ENV_EXTRA":          # 控制变量自身不传
            return False
        return ku in extra or not _is_secret_name(k)

    if passthrough is None and is_dev():
        # dev：放行全部变量（含 CICI_*），但密钥类名字仍剔除（除非在 CICI_ENV_EXTRA 里显式列出）
        return {k: v for k, v in env.items() if _keep(k)}
    if passthrough is None:
        passthrough = env.get("CICI_ENV_PASSTHROUGH") == "1"
    if passthrough:
        return {k: v for k, v in env.items()
                if _keep(k) and (k.upper() in extra or not k.upper().startswith("CICI_"))}

    out: dict[str, str] = {}
    for k, v in env.items():
        ku = k.upper()
        if ku == "CICI_ENV_EXTRA":
            continue
        if ku in extra:
            out[k] = v
            continue
        if ku.startswith("CICI_"):
            continue
        if _is_secret_name(k):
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
    # 增量解码：尾部若正好截断一个多字节 UTF-8 字符，缓冲它而不是抛错。
    # 直接 sample.decode() 会把「合法文本恰好在采样边界被切断」误判成二进制，
    # 导致纯 JSON/中文输出整个变 hexdump（elf_evidence 的 payload 就踩过这个坑）。
    dec = codecs.getincrementaldecoder("utf-8")()
    try:
        dec.decode(sample)  # final=False：不完整尾序列只缓冲、不报错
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


def fold_long_lines(text: str, *, limit: int = LINE_MAX, keep: int = LINE_KEEP,
                    blob_keep: int = BLOB_KEEP) -> str:
    """单行超长折叠：> limit 字符的行保留 head + `…[单行过长省略 N 字符]…` + tail。"""
    if not text:
        return text
    out: list[str] = []
    for line in text.split("\n"):
        if len(line) > limit:
            body = line.strip()
            is_blob = bool(body) and " " not in body and (
                all(ch in "0123456789abcdefABCDEF" for ch in body)
                or all(ch.isalnum() or ch in "+/=-_" for ch in body))
            k = blob_keep if is_blob else keep
            k = min(k, len(line) // 2)
            head, tail = line[:k], line[-k:]
            omitted = len(line) - len(head) - len(tail)
            line = f"{head} …[单行过长省略 {omitted:,} 字符]… {tail}"
        out.append(line)
    return "\n".join(out)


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

    head_chars = _env_chars("CICI_TOOL_HEAD_CHARS", HEAD_CHARS)
    tail_chars = _env_chars("CICI_TOOL_TAIL_CHARS", TAIL_CHARS)
    text = None if binary else data.decode("utf-8", "replace")
    truncated = binary and total > HEXDUMP_BYTES
    if not binary:
        truncated = total > len((text or "")[: head_chars + tail_chars].encode("utf-8"))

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
        parts.append(fold_long_lines(text or ""))
    else:
        head = fold_long_lines((text or "")[:head_chars])
        tail = fold_long_lines((text or "")[-tail_chars:])
        omitted = max(total - len(head.encode("utf-8")) - len(tail.encode("utf-8")), 0)
        tip = f"...[已截断 {omitted:,} 字节"
        if artifact:
            tip += f"，全量见 {artifact}"
        tip += "]..."
        if artifact:
            tip += " 读该文件时用 grep -n 关键词 精准取行，别 sed 分页通读。"
        parts.append(head)
        parts.append(tip)
        parts.append(tail)

    parts.append(_SEPARATOR)
    return "\n".join(parts)
