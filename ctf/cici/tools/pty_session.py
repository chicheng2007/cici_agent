"""交互式会话：给 pwn / 需要 stdin-stdout 双向的题用。

基于 POSIX pty（标准库），不依赖 pwntools。一个工具 session，action 选动作：

    session(action="start", command=...)                 -> sid
    session(action="send",  sid=..., text=... | hex=...)
    session(action="recv",  sid=..., timeout=..., wait=...)
    session(action="close", sid=...)

为什么要 PTY 而不是 exec：
    `printf 'A'*72 | ./vuln` 是一次性的、拿不到提示符、没法读回「程序在等输入」这件事。
    栈溢出要把二进制载荷（含 \\x00）准确送进去、并且读回崩溃/hit 的输出——
    管道做不到交互，pty 可以。

安全：和 `exec` 同一威胁模型——宿主权限、workspace 为 cwd，不是沙箱。
"""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from pathlib import Path

from .output import clean_env
from .registry import BuildContext, Registry

#: PTY 是 POSIX 的能力。Windows 上 not a tty /  /  都不存在，
#: 这时整个工具组降级为不可用（其它工具照常），而不是让 import 直接炸掉整个 CLI。
try:
    import select
    import tty

    HAS_PTY = True
except ImportError:                       # Windows
    select = None                         # type: ignore[assignment]
    tty = None                            # type: ignore[assignment]
    HAS_PTY = False

#: 一次 recv 最多攒这么多字节（防止 `while true; do echo x; done` 打爆内存）
MAX_RECV = 256 * 1024
#: 会话里最多同时存在这么多个
MAX_SESSIONS = 4

SNIPPET = "PTY 会话"
GUIDELINES = ["交互式程序用 session。"]


class Session:
    def __init__(self, argv: list[str], cwd: Path, env: dict[str, str] | None = None):
        if not HAS_PTY:
            raise RuntimeError("PTY 会话需要 POSIX（Linux/macOS/WSL）；Windows 上用不了")
        self.master, slave = os.openpty()
        # raw 模式：关掉行缓冲和回显。否则程序里的 read(0, buf, n) 会一直等换行，
        # 二进制载荷（含 \x00）也没法原样送达。
        try:
            tty.setraw(slave)
            tty.setraw(self.master)
        except Exception:
            pass
        # 只从宿主继承过滤后的环境；额外变量由本次会话显式传入。
        try:
            child_env = clean_env(dict(os.environ))
            if env:
                child_env.update(env)
            self.proc = subprocess.Popen(
                argv, cwd=str(cwd), stdin=slave, stdout=slave, stderr=slave,
                start_new_session=True, close_fds=True, env=child_env,
            )
        except BaseException:
            os.close(self.master)
            raise
        finally:
            os.close(slave)
        self.argv = argv
        self._closed = False

    # -- I/O -------------------------------------------------------------
    def send(self, data: bytes) -> int:
        os.write(self.master, data)
        return len(data)

    def recv(self, timeout: float = 1.0, wait: str | None = None) -> bytes:
        """读最多 timeout 秒。给了 wait 就提前返回（等到或超时都返回已读到的）。"""
        end = time.monotonic() + max(0.0, min(timeout, 30.0))
        out = bytearray()
        needle = wait.encode() if wait else None
        while len(out) < MAX_RECV:
            left = end - time.monotonic()
            if left <= 0:
                break
            if select is None:
                break
            try:
                ready, _, _ = select.select([self.master], [], [], left)
            except (OSError, ValueError):
                break
            if not ready:
                break
            try:
                chunk = os.read(self.master, 65536)
            except OSError:
                break            # EIO：子进程已退出
            if not chunk:
                break
            out += chunk
            if needle and needle in out:
                break
        return bytes(out)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            os.close(self.master)
        except OSError:
            pass
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except (OSError, ProcessLookupError):
                    self.proc.kill()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


SPEC: dict = {
    "type": "function",
    "function": {
        "name": "session",
        "description": (
            "PTY 交互会话（pwn / 菜单程序用）。action: "
            "start（启动，给 command / argv）｜ send（发数据，给 sid + text 或 hex）｜ "
            "recv（读输出，给 sid，可带 timeout / wait）｜ close（结束，给 sid）。"
            "二进制载荷（含 \\x00）用 hex 发；text 不会自动加换行，需要就自己写 \\n。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "send", "recv", "close"],
                           "description": "要做什么"},
                "command": {"type": "string",
                            "description": "start: 如 ./vuln 或 python3 exp.py（按 shell 规则分词）"},
                "argv": {"type": "array", "items": {"type": "string"},
                         "description": "start: 可选的显式参数列表（优先于 command）"},
                "sid": {"type": "string", "description": "会话 id（start 返回，如 s1）"},
                "text": {"type": "string", "description": "send: 按 UTF-8 发送"},
                "hex": {"type": "string", "description": "send: 十六进制串，如 41414141"},
                "timeout": {"type": "number", "description": "recv: 秒，默认 1，上限 30"},
                "wait": {"type": "string", "description": "recv: 等到这个子串出现就返回"},
            },
            "required": ["action"],
        },
    },
}


class Manager:
    """会话表。dispatch 每次调用都过它，id 单调递增。"""

    def __init__(self, workspace: Path, env: dict[str, str] | None = None):
        self.ws = workspace
        self.env = env or {}
        self.sessions: dict[str, Session] = {}
        self._seq = 0

    def start(self, command: str, argv: list[str] | None = None) -> tuple[str, str]:
        if len(self.sessions) >= MAX_SESSIONS:
            return "", f"会话数已达上限（{MAX_SESSIONS}），先 close 一个"
        try:
            args = [str(a) for a in (argv or [])] or shlex.split(command)
        except ValueError as e:
            return "", f"命令解析失败：{e}"
        if not args:
            return "", "command 为空"
        try:
            sess = Session(args, self.ws, self.env)
        except (OSError, RuntimeError, subprocess.SubprocessError) as e:
            return "", f"启动失败：{e}"
        self._seq += 1
        sid = f"s{self._seq}"
        self.sessions[sid] = sess
        return sid, ""

    def get(self, sid: str) -> Session | None:
        return self.sessions.get(str(sid))

    def close(self, sid: str) -> bool:
        sess = self.sessions.pop(str(sid), None)
        if not sess:
            return False
        sess.close()
        return True

    def close_all(self) -> None:
        for sid in list(self.sessions):
            self.close(sid)


def register(reg: Registry, ctx: BuildContext) -> None:
    """挂上 session 工具（一个工具，action 选动作）。没有 PTY（Windows）时什么都不做。"""
    if not HAS_PTY:
        return

    from .output import render

    mgr = Manager(ctx.workspace, ctx.extras.get("session_env"))
    ctx.extras["pty_manager"] = mgr         # build 结束时由调用方 cleanup

    def handler(args: dict) -> str:
        return _dispatch(mgr, str((args or {}).get("action") or ""), args or {}, render)

    reg.add("session", SPEC, handler)


def _dispatch(mgr: Manager, action: str, args: dict, render) -> str:
    action = action.strip().lower()
    sid = str(args.get("sid") or "")

    if action == "start":
        new_sid, err = mgr.start(str(args.get("command") or ""), args.get("argv") or None)
        if err:
            return render(tool="session", call=f"start {str(args.get('command') or '')[:50]}",
                          data=err.encode(), exit_code=1)
        cmd = " ".join(mgr.sessions[new_sid].argv)
        return render(tool="session", call=f"start {cmd[:70]}", exit_code=0,
                      data=(f"已启动 {new_sid}：{cmd}" + chr(10)
                            + f"（用 session(action=recv, sid={new_sid}) 读输出）").encode())

    if action not in ("send", "recv", "close"):
        return render(tool="session", call=action[:40], exit_code=1,
                      data=f"未知 action：{action}（可选 start / send / recv / close）".encode())

    sess = mgr.get(sid)
    if not sess:
        return render(tool="session", call=sid, exit_code=1,
                      data=f"没有会话 {sid}（可用的：{', '.join(mgr.sessions) or '无'}）".encode())

    if action == "send":
        if args.get("hex"):
            try:
                data = bytes.fromhex(str(args["hex"]))
            except ValueError as e:
                return render(tool="session", call=sid, exit_code=1,
                              data=f"hex 解析失败：{e}".encode())
        else:
            data = str(args.get("text") or "").encode()
        if not data:
            return render(tool="session", call=sid, exit_code=1, data="没有要发送的内容".encode())
        try:
            n = sess.send(data)
        except OSError as e:
            return render(tool="session", call=sid, exit_code=1,
                          data=f"写入失败（可能已退出）：{e}".encode())
        return render(tool="session", call=f"{sid} ({n} 字节)", data=b"", exit_code=0)

    if action == "recv":
        body = sess.recv(float(args.get("timeout") or 1.0), args.get("wait") or None)
        state = "运行中" if sess.alive() else f"已退出（{sess.proc.returncode}）"
        return render(tool="session", call=f"{sid} {state}",
                      data=body or "（无输出）".encode(), exit_code=0)

    # action == "close"
    ok = mgr.close(sid)
    return render(tool="session", call=sid, exit_code=0 if ok else 1,
                  data=(f"{sid} 已结束" if ok else f"没有会话 {sid}").encode())
