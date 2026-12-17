"""exec：执行 shell 命令。

逐块读 + 超限立即 kill：不能先 communicate() 再切，`yes` / `cat /dev/urandom`
会把内存打爆；而"只 set 标志不 kill"会让主线程等满 timeout——管道写满后子进程阻塞，
既不退出也不报错，一次空转就能把 kernel 的 budget.seconds 吃光。
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from .output import MAX_MEM_BYTES, clean_env, render
from .registry import BuildContext, Registry

DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = 600


def _shell_prefix(command: str) -> list[str] | str:
    if os.name == "nt":
        # Windows 必须整条返回字符串：Popen 拿到 str 就原样交给 CreateProcess；
        # 拿 list 会走 list2cmdline，把命令里的 `"` 逐个转义成 `\"`，
        # 而 cmd 不认 `\"` 转义——引号会原样漏进子进程参数里。
        # /s：不做 cmd 的引号剥除启发式，只剥最外层一对引号，中间原样透传——
        # 命令以引号开头（"C:\带空格\prog.exe" ...）或含嵌套引号时都不会散架。
        return f'cmd /s /c "{command}"'
    return ["/bin/sh", "-c", command]


def run_command(
    command: str,
    *,
    workspace: Path,
    timeout: float = DEFAULT_TIMEOUT,
    art_sink: Callable[[str, bytes], str] | None = None,
) -> str:
    """执行命令并渲染结果。art_sink 由 build() 注入，负责落盘并返回显示路径。"""
    timeout = max(1.0, min(float(timeout or DEFAULT_TIMEOUT), float(MAX_TIMEOUT)))
    started = time.monotonic()

    proc = subprocess.Popen(
        _shell_prefix(command),
        cwd=str(workspace),
        env=clean_env(dict(os.environ)),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        bufsize=0,
    )

    buf = bytearray()
    overflow = threading.Event()

    def _reader() -> None:
        try:
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    return
                room = MAX_MEM_BYTES - len(buf)
                if room > 0:
                    buf.extend(chunk[:room])
                if len(chunk) > room:
                    # 立即杀：只 set 标志的话，子进程会阻塞在写管道上直到 timeout
                    overflow.set()
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    return
        except Exception:
            return

    t = threading.Thread(target=_reader, daemon=True)
    t.start()

    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            proc.kill()
        except Exception:
            pass
        proc.wait(timeout=5)
    t.join(timeout=2)
    try:
        if proc.stdout:
            proc.stdout.close()
    except Exception:
        pass

    elapsed_ms = int((time.monotonic() - started) * 1000)
    data = bytes(buf)

    note = None
    exit_code = proc.returncode
    if overflow.is_set():
        note = f"输出超过 {MAX_MEM_BYTES // (1024 * 1024)} MB，进程已被杀"
        exit_code = None
    elif timed_out:
        note = f"超时 {timeout:g}s，进程已被杀"
        exit_code = None

    return render(
        tool="exec",
        call=command if len(command) <= 200 else command[:200] + "…",
        data=data,
        exit_code=exit_code,
        elapsed_ms=elapsed_ms,
        note=note,
        art_sink=art_sink,
    )


EXEC_SPEC = {
    "type": "function",
    "function": {
        "name": "exec",
        "description": (
            "在工作区为 cwd 执行 shell 命令（宿主权限，不是沙箱）。"
            "适合跑 nmap/sqlmap/binwalk/strings/grep/python 等。"
            "读大文件原文请用 read_file，不要用 cat。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "要执行的命令"},
                "timeout": {"type": "integer",
                            "description": "超时秒数，默认 120，上限 600"},
            },
            "required": ["command"],
        },
    },
}


def register(reg: Registry, ctx: BuildContext) -> None:
    reg.add(
        "exec", EXEC_SPEC,
        lambda args: run_command(
            str(args.get("command") or ""),
            workspace=ctx.workspace,
            timeout=args.get("timeout") or DEFAULT_TIMEOUT,
            art_sink=ctx.dump,
        ),
    )
