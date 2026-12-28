"""Linux worker 的权限边界。只在容器入口调用，不在宿主导入时修改任何权限。"""
from __future__ import annotations

import ctypes
import os
import signal
from contextlib import contextmanager

TASK_ID = 65534


def harden_worker() -> None:
    import resource

    if os.getresuid() != (0, 0, 0) or os.getresgid() != (0, 0, 0):
        raise RuntimeError('worker must start as container root')
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.setgroups([])
    libc = ctypes.CDLL(None, use_errno=True)
    # PR_SET_DUMPABLE=4，PR_SET_NO_NEW_PRIVS=38。失败时不启动任务。
    for option, value in ((4, 0), (38, 1)):
        if libc.prctl(option, value, 0, 0, 0) != 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))


@contextmanager
def task_filesystem():
    """只改变当前线程的文件系统身份。无需 CHOWN 或 DAC_OVERRIDE。"""
    libc = ctypes.CDLL(None, use_errno=True)
    # setfs*id 返回旧值，失败不保证置 errno，因此每一步必须回读。
    try:
        libc.setfsgid(TASK_ID)
        libc.setfsuid(TASK_ID)
        if libc.setfsuid(-1) != TASK_ID or libc.setfsgid(-1) != TASK_ID:
            raise PermissionError('cannot switch filesystem identity')
        yield
    finally:
        libc.setfsuid(0)
        libc.setfsgid(0)
        if libc.setfsuid(-1) != 0 or libc.setfsgid(-1) != 0:
            raise PermissionError('cannot restore filesystem identity')


def stop_task(proc) -> None:
    """不授予 CAP_KILL。仅发信号期间借用目标的有效 UID；真实/保存 UID 始终为 0。"""
    if proc.returncode is not None:
        return
    os.seteuid(TASK_ID)
    try:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    finally:
        os.seteuid(0)
