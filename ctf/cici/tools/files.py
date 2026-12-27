"""文件工具：read_file / write_file / list_dir。

两条边界：
1. 路径 resolve 后必须落在 workspace 内（`.env` 这类密钥文件名额外拒绝）。
2. 大文件不整读进内存，二进制不给 U+FFFD。
"""
from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Callable

from .output import is_binary, render
from .policy import is_dev

DEFAULT_READ_LINES = 200
MAX_READ_LINES = 2000

SNIPPET = "读写工作区文件（read_file / write_file / list_dir）"
GUIDELINES = ["大文件分段读。"]
TOOL_META = {
    "read_file": {
        "snippet": "带行号读文本",
        "guidelines": ["大文件分段读。"],
    },
    "write_file": {
        "snippet": "写文件（覆盖/追加）",
        "guidelines": [],
    },
    "list_dir": {
        "snippet": "列出目录",
        "guidelines": [],
    },
}
#: 超过这个尺寸不整读，让模型改用 exec 的 sed / awk 分段
MAX_READ_FILE_BYTES = 20 * 1024 * 1024
#: 单次写入上限，防模型一条命令写满磁盘
MAX_WRITE_FILE_BYTES = 20 * 1024 * 1024

#: 默认拒绝读取的文件名。workspace 就是题目目录，但现实里 .env 常被一起打包，
#: 而 clean_env 只管子进程环境、管不到磁盘文件。
DEFAULT_DENY = (
    # 文件
    ".env", ".env.*", "*.pem", "*.key", "*.token",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    ".netrc", ".git-credentials", ".aws-credentials",
    "credentials", "credentials.json", "secrets.json",
    # 目录型密钥包（按路径段匹配，任何一段命中即拒）
    ".ssh", ".aws", ".docker", ".kube", ".gnupg",
)
#: 想额外挡某些泛词（如题目里就叫 secrets/），用 build(deny=DEFAULT_DENY + ("secrets",))
#: 显式加——默认不拦，否则「找出藏在 secrets 里的密码」这类题直接做不了。


class PathError(ValueError):
    pass


def resolve(workspace: Path, rel: str, *, deny: tuple[str, ...] = DEFAULT_DENY) -> Path:
    """把相对路径解析到工作区内；越界或命中拒绝名单即报错。

    拒绝名单按**路径段**匹配，不只是 basename：`.env/creds.txt`、`.aws/credentials`
    这类目录型密钥包必须整段拦下——只判文件名会让它们整个绕过。
    开发者模式（policy.is_dev()）下放行全部路径（含 ../、绝对路径与拒绝名单）。
    """
    if is_dev():
        raw = (rel or ".").strip()
        p = Path(raw)
        return p.resolve() if p.is_absolute() else (workspace / raw).resolve()
    workspace = workspace.resolve()
    raw = (rel or ".").strip()
    p = (workspace / raw).resolve()
    if p != workspace and workspace not in p.parents:
        raise PathError(f"路径越界：{rel}（只允许工作区内）")
    if deny:
        parts = p.relative_to(workspace).parts if p != workspace else ()
        for name in parts:
            low = name.lower()
            for pat in deny:
                # fnmatch 在 Linux 大小写敏感：.ENV / Secrets 会绕过，统一转小写再比
                if fnmatch.fnmatch(low, pat.lower()):
                    raise PathError(f"路径段命中拒绝清单：{rel}（{name}，可改 build(deny=...) 放开）")
    return p


def _iter_lines(p: Path, start: int, limit: int) -> list[str]:
    """只读需要的行，不把整文件塞进内存。"""
    out: list[str] = []
    with p.open("r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if i < start:
                continue
            if len(out) >= limit:
                break
            out.append(line.rstrip("\n"))
    return out


def read_file(
    path: str,
    start_line: int = 1,
    limit: int = DEFAULT_READ_LINES,
    *,
    workspace: Path,
    art_sink: Callable[[str, bytes], str] | None = None,
    deny: tuple[str, ...] = DEFAULT_DENY,
) -> str:
    p = resolve(workspace, path, deny=deny)
    if not p.exists():
        return render(tool="read_file", call=path, data=f"文件不存在：{path}".encode(), exit_code=1)
    if p.is_dir():
        return render(tool="read_file", call=path,
                      data=f"{path} 是目录，请用 list_dir".encode(), exit_code=1)

    size = p.stat().st_size
    start = max(0, int(start_line or 1) - 1)
    limit = max(1, min(int(limit or DEFAULT_READ_LINES), MAX_READ_LINES))

    # 先看尺寸（大文件不管二进制还是文本都不整读），再看是不是二进制
    if size > MAX_READ_FILE_BYTES:
        return render(
            tool="read_file", call=path, exit_code=1,
            data=(f"文件太大（{size / 1024 / 1024:.1f} MB > {MAX_READ_FILE_BYTES // 1024 // 1024} MB）。"
                  f"改用 exec: sed -n '{start + 1},{start + limit}p' {path}").encode(),
        )

    # 二进制：走 hexdump，不要 decode 成满屏 U+FFFD
    with p.open("rb") as fh:
        head = fh.read(4096)
    if head and is_binary(head):
        raw = p.read_bytes() if size <= MAX_READ_FILE_BYTES else head
        return render(tool="read_file", call=path, data=raw, exit_code=0,
                      note="二进制文件，建议用 exec 跑 file / binwalk / strings",
                      art_sink=art_sink)

    chunk = _iter_lines(p, start, limit)
    if not chunk:
        total = sum(1 for _ in p.open("r", encoding="utf-8", errors="replace"))
        body = f"（没有内容：文件共 {total} 行，start_line={start + 1}）"
        return render(tool="read_file", call=f"{path}:{start_line}+{limit}",
                      data=body.encode(), exit_code=0)

    width = len(str(start + len(chunk)))
    body = "\n".join(f"{start + i + 1:>{width}} | {ln}" for i, ln in enumerate(chunk))
    if len(chunk) >= limit:
        body += f"\n...[可能还有更多行，用 start_line={start + limit + 1} 继续]..."

    return render(tool="read_file", call=f"{path}:{start_line}+{limit}",
                  data=body.encode(), exit_code=0, art_sink=art_sink)


def write_file(
    path: str,
    content: str,
    mode: str = "w",
    *,
    workspace: Path,
    deny: tuple[str, ...] = DEFAULT_DENY,
) -> str:
    p = resolve(workspace, path, deny=deny)
    if p == workspace.resolve():
        return render(tool="write_file", call=path, data="不能写入工作区根目录".encode(), exit_code=1)
    m = str(mode or "w").lower()
    if m not in ("w", "a"):
        return render(tool="write_file", call=path,
                      data=f"非法 mode={mode!r}，只允许 w 或 a".encode(), exit_code=1)
    data = (content or "").encode("utf-8")
    if len(data) > MAX_WRITE_FILE_BYTES:
        return render(tool="write_file", call=path, exit_code=1,
                      data=(f"内容太大（{len(data) / 1024 / 1024:.1f} MB > "
                            f"{MAX_WRITE_FILE_BYTES // 1024 // 1024} MB），请分段写").encode())
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("ab" if m == "a" else "wb") as fh:
        fh.write(data)
    try:
        shown = p.relative_to(workspace.resolve())
    except ValueError:
        shown = p
    body = f"已{'追加' if m == 'a' else '写入'} {shown}（{len(data)} 字节）"
    return render(tool="write_file", call=path, data=body.encode(), exit_code=0)


def list_dir(
    path: str = ".",
    *,
    workspace: Path,
    art_sink: Callable[[str, bytes], str] | None = None,
    deny: tuple[str, ...] = DEFAULT_DENY,
) -> str:
    p = resolve(workspace, path, deny=deny)
    if not p.exists():
        return render(tool="list_dir", call=path, data=f"目录不存在：{path}".encode(), exit_code=1)
    if not p.is_dir():
        return render(tool="list_dir", call=path, data=f"{path} 不是目录".encode(), exit_code=1)

    rows = []
    for e in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name)):
        try:
            size = e.stat().st_size
        except OSError:
            size = 0
        if e.is_dir():
            rows.append(f"DIR   {e.name}/")
        else:
            rows.append(f"FILE  {e.name}  ({size:,} 字节)")
    body = "\n".join(rows) if rows else "（空目录）"
    return render(tool="list_dir", call=path, data=body.encode(), exit_code=0, art_sink=art_sink)


READ_SPEC = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "带行号读取工作区内的文本文件。大文件用 start_line/limit 分段读。",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "相对工作区根目录的路径"},
                "start_line": {"type": "integer", "description": "起始行，1 起，默认 1"},
                "limit": {"type": "integer",
                          "description": "最多读多少行，默认 200，上限 2000"},
            },
            "required": ["path"],
        },
    },
}

WRITE_SPEC = {
    "type": "function",
    "function": {
        "name": "write_file",
        "description": "写入工作区内的文件，自动创建父目录。mode=w 覆盖，mode=a 追加。",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "mode": {"type": "string", "enum": ["w", "a"], "description": "默认 w"},
            },
            "required": ["path", "content"],
        },
    },
}

LIST_SPEC = {
    "type": "function",
    "function": {
        "name": "list_dir",
        "description": "列出目录内容，标记文件/目录与大小。",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "默认 ."}},
            "required": [],
        },
    },
}


def register(reg: Registry, ctx: BuildContext) -> None:
    reg.add("read_file", READ_SPEC,
            lambda args: read_file(
                str(args.get("path") or ""),
                start_line=args.get("start_line") or 1,
                limit=args.get("limit") or DEFAULT_READ_LINES,
                workspace=ctx.workspace, art_sink=ctx.dump, deny=ctx.deny))
    reg.add("write_file", WRITE_SPEC,
            lambda args: write_file(
                str(args.get("path") or ""),
                str(args.get("content") or ""),
                mode=str(args.get("mode") or "w"),
                workspace=ctx.workspace, deny=ctx.deny))
    reg.add("list_dir", LIST_SPEC,
            lambda args: list_dir(
                str(args.get("path") or "."),
                workspace=ctx.workspace, art_sink=ctx.dump, deny=ctx.deny))
