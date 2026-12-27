"""py：常驻 Python 解释器。

一个工具，跨调用保状态——变量、import、函数定义都留在子进程里，
和终端里敲 python 一个体验。crypto 题跑 z3/sage 脚本、pwn 题接 pwntools、
数据分析迭代调试，都不用每次 `python -c` 重头来。

为什么是子进程而不是进程内 exec()：
    - 进程内 exec 会把死循环 / os._exit / 段错误直接打进 agent 本体，杀不掉；
    - 子进程可以超时 kill、崩溃后自动重启，状态丢了也丢得干净；
    - 威胁模型和 exec 一致（宿主权限、workspace 为 cwd、不是沙箱）。

协议：父进程把代码行写进 stdin，末尾单独一行哨兵；驱动脚本把攒下的代码
compile+exec 进持久命名空间，traceback 打到 stdout，再回一行 DONE 哨兵。
父进程的读线程攒到 DONE 为止；超时 → kill → 下次调用自动重启（并告知状态已清空）。

跨平台：纯 pipes + 线程，Windows / POSIX 都能跑（PTY 组在 Windows 是降级的，
这个是补位——Windows 上模型也要能跑 z3）。

安全：子进程 env 走 clean_env 白名单（同 exec），CICI_* 与密钥类变量一律不进；
session_env（如 CICI_FLAG）刻意不给——flag 只属于 PTY 会话工具。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .output import clean_env, render
from .registry import BuildContext, Registry

DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 120

SNIPPET = "Python 解释器"
GUIDELINES = ["状态计算用 py。"]
#: 单次调用留在内存里的输出上限，超过的部分丢弃并计数（防 while True: print 打爆内存）
MAX_OUT_BYTES = 1024 * 1024

_END = "@@CICI_PY_END@@"
_DONE = "@@CICI_PY_DONE@@"
#: 二进制管道里读到的是 bytes，哨兵必须按 bytes 比——拿 str 比永远 False
_DONE_B = _DONE.encode()

#: 驱动脚本：逐行读 stdin，攒到 END 哨兵就整段 exec，命名空间跨调用持久。
_DRIVER = (
    "import sys, traceback\n"
    "_g = {'__name__': '__cici_py__'}\n"
    "_buf = []\n"
    "for _line in sys.stdin:\n"
    f"    if _line.strip() == '{_END}':\n"
    "        _src = ''.join(_buf); _buf = []\n"
    "        if _src.strip():\n"
    "            try:\n"
    "                exec(compile(_src, '<cici-py>', 'exec'), _g)\n"
    "            except BaseException:\n"
    "                traceback.print_exc(file=sys.stdout)\n"
    "        sys.stdout.write('" + _DONE + "' + chr(10)); sys.stdout.flush()\n"
    "    else:\n"
    "        _buf.append(_line)\n"
)


def _resolve_python() -> str:
    """挑一个能跑的解释器，让 py 和 exec 里的 python3 对齐。

    顺序：CICI_PY（给了直接用，不再探）→ PATH 的 python3 → PATH 的 python
    → sys.executable。所有 PATH 候选先跑 `-c "import sys"` 探活：Windows 的
    WindowsApps/python3 是 Store 存根，which 找得到但一跑就失败（rc != 0）。
    全都不通时退回 sys.executable（当前进程总在跑 Python）。
    """
    override = (os.environ.get("CICI_PY") or "").strip()
    if override:
        return override
    candidates: list[str] = []
    for cand in (shutil.which("python3"), shutil.which("python"), sys.executable):
        if cand and cand not in candidates:
            candidates.append(cand)
    for cand in candidates:
        try:
            probe = subprocess.run(
                [cand, "-c", "import sys"], capture_output=True, timeout=5
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            return cand
    return sys.executable


class PySession:
    """一个常驻解释器。run() 永远返回渲染后的字符串，不抛异常。"""

    def __init__(self, workspace: Path):
        self.ws = Path(workspace).resolve()
        self.proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._buf = bytearray()
        self._dropped = 0
        self._done = threading.Event()
        self._dead_reason: str | None = None   # 上次是怎么死的（重启时告知模型）
        self._lock = threading.Lock()

    # -- 生命周期 --------------------------------------------------------
    def _spawn(self) -> None:
        env = clean_env(dict(os.environ))
        self.proc = subprocess.Popen(
            [_resolve_python(), "-u", "-c", _DRIVER],
            cwd=str(self.ws),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        )
        self._buf = bytearray()
        self._dropped = 0
        self._done.clear()
        self._reader = threading.Thread(target=self._read, args=(self.proc,), daemon=True)
        self._reader.start()

    def _read(self, proc: subprocess.Popen) -> None:
        """读线程：常驻到进程 EOF。DONE 只唤醒本次调用，线程不退——
        进程跨调用活着，后面每轮的 DONE 都得有人接。
        满了就丢但继续读，别把子进程堵死。

        只认自己那个 proc：超时 kill 后旧读线程可能还阻塞在 readline 上，
        它醒来若无脑置 _done，会把新一轮调用骗成「立刻完成、输出为空」。
        """
        assert proc.stdout
        try:
            while True:
                line = proc.stdout.readline()
                if not line:
                    break                                   # EOF：子进程没了
                if line.strip() == _DONE_B:
                    if self.proc is proc:
                        self._done.set()
                    continue
                room = MAX_OUT_BYTES - len(self._buf)
                if room > 0:
                    self._buf.extend(line[:room])
                else:
                    self._dropped += len(line)
        except Exception:
            pass
        finally:
            if self.proc is proc:
                self._done.set()      # 醒了再说，主线程按死亡处理

    def _kill(self) -> None:
        if self.proc is None:
            return
        try:
            self.proc.kill()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=5)
        except Exception:
            pass
        for pipe in (self.proc.stdin, self.proc.stdout):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        self.proc = None
        self._reader = None

    def close(self) -> None:
        with self._lock:
            self._kill()

    # -- 一次调用 --------------------------------------------------------
    def run(self, args: dict[str, Any]) -> str:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return render(tool="py", call="", exit_code=1,
                          data="参数错误：code 必填（要执行的 Python 代码）".encode())
        try:
            timeout = max(1.0, min(float(args.get("timeout") or DEFAULT_TIMEOUT),
                                   float(MAX_TIMEOUT)))
        except (TypeError, ValueError):
            timeout = float(DEFAULT_TIMEOUT)
        reset = bool(args.get("reset"))

        note_parts: list[str] = []
        with self._lock:
            if reset:
                self._kill()
                self._spawn()
                note_parts.append("已重置：解释器重启，状态清空")
            elif self.proc is None or self.proc.poll() is not None or not self._done.is_set():
                # 死了 / 上次超时被杀 / 读线程已醒但没跑完 —— 一律重启
                if self.proc is not None:
                    note_parts.append(self._dead_reason or "解释器已重启（上次运行异常退出），状态清空")
                self._kill()
                self._spawn()

            self._buf = bytearray()
            self._dropped = 0
            self._done.clear()

            started = time.monotonic()
            payload = (code if code.endswith("\n") else code + "\n") + _END + "\n"
            try:
                assert self.proc and self.proc.stdin
                self.proc.stdin.write(payload.encode("utf-8"))
                self.proc.stdin.flush()
            except (OSError, AssertionError, ValueError) as e:
                self._dead_reason = f"解释器无法写入（{type(e).__name__}），已重启"
                self._kill()
                return render(tool="py", call=_brief(code), exit_code=1,
                              data=f"写入失败：{type(e).__name__}: {e}\n下次调用会自动重启解释器。".encode())

            ok = self._done.wait(timeout)
            elapsed_ms = int((time.monotonic() - started) * 1000)

            if not ok:
                # 超时：杀掉（子进程可能正卡在死循环里），状态随进程一起没
                self._dead_reason = f"超时 {timeout:g}s 被杀，解释器已重启，状态清空"
                self._kill()
                note_parts.append(self._dead_reason)
                return render(tool="py", call=_brief(code), exit_code=None,
                              elapsed_ms=elapsed_ms, note="；".join(note_parts),
                              data=b"")

            data = bytes(self._buf)
            exit_code = 0 if self.proc and self.proc.poll() is None else 1
            if exit_code != 0:
                # 哨兵都回了但进程没了：驱动自己崩了（极端情况）
                self._dead_reason = "驱动进程意外退出，解释器已重启，状态清空"
                note_parts.append(self._dead_reason)
                self._kill()
            if self._dropped:
                note_parts.append(f"输出超过 {MAX_OUT_BYTES // (1024 * 1024)} MB，丢弃了 {self._dropped:,} 字节")

            return render(tool="py", call=_brief(code), data=data,
                          exit_code=exit_code, elapsed_ms=elapsed_ms,
                          note="；".join(note_parts) or None)


def _brief(code: str) -> str:
    first = code.strip().splitlines()[0] if code.strip() else ""
    return first if len(first) <= 120 else first[:120] + "…"


SPEC = {
    "type": "function",
    "function": {
        "name": "py",
        "description": (
            "常驻 Python 解释器：变量 / import / 函数定义跨调用保留（像终端里敲 python）。"
            "适合 z3 求解、pwntools、迭代跑数据分析脚本。代码原样执行，"
            "要看到输出必须 print()；报错不会弄死解释器，traceback 会返回给你。"
            "reset=true 重启解释器并清空状态。"
            "解释器 = PATH 里的 python3（CICI_PY 可指定）。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "要执行的 Python 代码（可多行）"},
                "timeout": {"type": "number", "description": f"秒，默认 {DEFAULT_TIMEOUT}，上限 {MAX_TIMEOUT}"},
                "reset": {"type": "boolean", "description": "true = 重启解释器、清空全部状态"},
            },
            "required": ["code"],
        },
    },
}


def register(reg: Registry, ctx: BuildContext) -> None:
    session = PySession(ctx.workspace)  # session_env 刻意不给：flag 只属于 PTY 会话
    reg.add("py", SPEC, session.run)
    # build() 的 cleanup 钩子会调它（dispatch.cleanup）
    ctx.extras["py_session"] = session
