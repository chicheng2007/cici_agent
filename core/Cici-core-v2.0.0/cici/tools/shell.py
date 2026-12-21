"""exec：执行 shell 命令。

逐块读 + 超限立即 kill：不能先 communicate() 再切，`yes` / `cat /dev/urandom`
会把内存打爆；而"只 set 标志不 kill"会让主线程等满 timeout——管道写满后子进程阻塞，
既不退出也不报错，一次空转就能把 kernel 的 budget.seconds 吃光。
"""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from .env import clean_env
from .output import MAX_MEM_BYTES, render

DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = 600


def _shell_prefix(command: str) -> list[str]:
    # [PI-ALIGN] Pi 用 /bin/bash（getShellConfig: Unix 优先 /bin/bash），core 原版是 /bin/sh(dash)
    if os.name == "nt":
        return ["cmd", "/c", command]
    return ["/bin/bash", "-c", command]


def _spawn_kwargs() -> dict:
    """单开一个进程组：kill 时要连孙子一起杀。

    `sh -c "nmap ..."` 里 sh 只是外壳，kill(sh) 后 nmap 还活着、还握着 stdout 管道，
    reader 线程跟着永久阻塞 —— 一次超时就泄漏一个线程 + 一个高 CPU 子进程。
    """
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_tree(proc: subprocess.Popen) -> None:
    """杀整个进程树（POSIX 用进程组，Windows 用 taskkill /T）。

    父进程已退出时进程组仍可能存在（成员未退完），所以不等 poll()。
    """
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=5)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        return
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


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
        **_spawn_kwargs(),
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
                    # 立即杀进程组：只 kill 外层 sh 的话，子进程会阻塞在写管道上直到 timeout
                    overflow.set()
                    _kill_tree(proc)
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
        _kill_tree(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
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
        tool="bash",  # [PI-ALIGN]
        call=command if len(command) <= 200 else command[:200] + "…",
        data=data,
        exit_code=exit_code,
        elapsed_ms=elapsed_ms,
        note=note,
        art_sink=art_sink,
        truncate_mode="tail",  # [PI-ALIGN] Pi bash 保留输出尾部（结果/报错在尾）
    )
