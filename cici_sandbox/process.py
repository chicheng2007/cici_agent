"""运行外部 CLI 时有界读取 stdout/stderr，避免宿主内存被子进程输出耗尽。"""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, Mapping, Sequence


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    stdout_truncated: bool = False
    stderr_truncated: bool = False


def _read_limited(pipe, limit: int) -> tuple[bytes, bool]:
    data = bytearray()
    overflow = False
    with pipe:
        while chunk := pipe.read(16 * 1024):
            room = limit + 1 - len(data)
            if room > 0:
                data.extend(chunk[:room])
            if len(chunk) > max(0, room):
                overflow = True
    return bytes(data[:limit]), overflow or len(data) > limit


def _kill_group(proc: subprocess.Popen) -> None:
    # wait() 已回收时不可再使用旧的进程组编号。
    if proc.returncode is not None:
        return
    if os.name == 'nt':
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        return
    # 在 poll()/wait() 回收组长前杀整组，避免 PID/PGID 复用时误伤别的进程。
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _wait_unreaped(proc: subprocess.Popen, timeout: float) -> bool:
    """用 WNOWAIT 观察退出，不提前回收组长 PID；返回是否在期限内退出。"""
    if (os.name == 'nt' or not hasattr(os, 'waitid') or not hasattr(os, 'WNOWAIT')
            or not hasattr(os, 'P_PID')):
        try:
            proc.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False
    deadline = time.monotonic() + timeout
    while True:
        try:
            info = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return proc.poll() is not None
        if info is not None and info.si_pid:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(0.01, remaining))


def run_bounded(argv: Sequence[str], *, input_text: str | None = None,
                cwd: str | None = None, env: Mapping[str, str] | None = None,
                user: int | None = None, group: int | None = None,
                extra_groups: Sequence[int] | None = None,
                terminate_group: Callable[[subprocess.Popen], None] | None = None,
                timeout: float, stdout_limit: int, stderr_limit: int) -> ProcessResult:
    """启动 argv；两路输出始终排空，但缓冲至多为调用者给定上限。"""
    if (not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
            or not 0 < timeout <= 300 or stdout_limit < 1 or stderr_limit < 1):
        raise ValueError('timeout 必须在 0–300 秒内，输出上限必须大于零')
    payload = input_text.encode('utf-8') if input_text is not None else None
    proc = subprocess.Popen(
        list(argv), cwd=cwd, env=env,
        user=user, group=group, extra_groups=extra_groups,
        stdin=subprocess.PIPE if payload is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=(os.name != 'nt'),
        close_fds=True,
    )
    captured: dict[str, tuple[bytes, bool]] = {}
    active: list[threading.Thread] = []

    def receive(key, stream, limit):
        try:
            captured[key] = _read_limited(stream, limit)
        except OSError:
            captured[key] = (b'', True)

    def send():
        try:
            with proc.stdin as stream:
                stream.write(payload)
        except OSError:
            pass  # 子进程提前关闭 stdin

    def start(target, *args):
        thread = threading.Thread(target=target, args=args, daemon=True)
        thread.start()
        active.append(thread)

    try:
        start(receive, 'stdout', proc.stdout, stdout_limit)
        start(receive, 'stderr', proc.stderr, stderr_limit)
        if payload is not None:
            start(send)
        timed_out = not _wait_unreaped(proc, float(timeout))
    finally:
        # 支持 WNOWAIT 的平台先回收同组后台任务，再回收组长。
        (terminate_group or _kill_group)(proc)
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('子进程未能在清理期限内退出') from exc
        finally:
            # 每个管道只由对应线程关闭；未能启动线程的管道需要主线程回收。
            streams = (proc.stdout, proc.stderr, proc.stdin)
            for stream in streams[len(active):]:
                if stream is not None:
                    stream.close()
            deadline = time.monotonic() + 1
            for thread in active:
                thread.join(timeout=max(0, deadline - time.monotonic()))

    out, out_overflow = captured.get('stdout', (b'', True))
    err, err_overflow = captured.get('stderr', (b'', True))
    return ProcessResult(
        returncode=proc.returncode,
        stdout=out.decode('utf-8', 'replace'),
        stderr=err.decode('utf-8', 'replace'),
        timed_out=timed_out,
        stdout_truncated=out_overflow,
        stderr_truncated=err_overflow,
    )
