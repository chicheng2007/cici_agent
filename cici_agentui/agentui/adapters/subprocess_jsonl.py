"""通用子进程适配器：接入任何会说 agentui 协议（JSONL over stdio）的后端。

本模块不含任何具体后端的业务知识 —— 只负责进程生命周期与逐行翻译
（protocol.normalize_line）。要接协议特殊的后端，请自写适配器实现
Backend 接口，而不是往核心里塞业务逻辑。
"""
from __future__ import annotations

import os
import subprocess
import threading
from typing import Optional, Sequence

from .. import protocol
from ..backend import Backend, EventHandler


class SubprocessJsonlBackend(Backend):
    """启动子进程，经其 stdin/stdout 用 JSONL 通信。"""

    def __init__(
        self,
        argv: Sequence[str],
        cwd: Optional[str] = None,
        env: Optional[dict] = None,
        label: Optional[str] = None,
    ):
        if not argv:
            raise ValueError("argv 不能为空")
        self._argv = [str(a) for a in argv]
        self._cwd = cwd
        self._env = {**os.environ, **(env or {})}
        self.label = label or self._argv[0]
        self._proc: Optional[subprocess.Popen] = None
        self._on_event: Optional[EventHandler] = None
        self._write_lock = threading.Lock()

    # ---------- 生命周期 ----------
    def start(self, on_event: EventHandler) -> None:
        self._on_event = on_event
        self._proc = subprocess.Popen(
            self._argv,
            cwd=self._cwd,
            env=self._env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        threading.Thread(target=self._read_loop, daemon=True).start()

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        for line in proc.stdout:
            evt = self._translate_line(line)
            if evt is not None:
                self._emit(evt)
        try:
            code = proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            code = proc.poll()
        self._emit({"kind": protocol.LOG, "data": {"text": f"[adapter] 子进程已退出 (code={code})"}})
        self._emit({"kind": protocol.DONE, "data": {"reason": "process-exit", "code": code}})

    def _translate_line(self, line: str) -> Optional[dict]:
        """逐行翻译钩子：默认按通用协议规范化；特殊后端适配器可覆盖。"""
        return protocol.normalize_line(line)

    def _shutdown_line(self) -> str:
        """关闭时写给后端的最后一行：默认是通用协议的 shutdown 消息。"""
        return protocol.encode_shutdown()

    def _emit(self, evt: dict) -> None:
        cb = self._on_event
        if cb is not None:
            cb(evt)

    # ---------- 消息 ----------
    def send(self, text: str) -> None:
        self._write(protocol.encode_user(text))

    def cancel(self) -> None:
        # 只发取消请求：如何/是否中断由后端自己决定，TUI 不越俎代庖杀进程。
        self._write(protocol.encode_cancel())

    def set_budget(self, steps=None, cost=None, seconds=None) -> None:
        self._write(protocol.encode_budget(steps=steps, cost=cost, seconds=seconds))

    def set_multi(self, n: int) -> None:
        self._write(protocol.encode_multi(n))

    def set_model(self, name: str) -> None:
        self._write(protocol.encode_model(name))

    def reload_model(self) -> None:
        self._write(protocol.encode_reload_model())

    def resume(self, tag: str) -> None:
        self._write(protocol.encode_resume(tag))

    def set_setting(self, key: str, value: bool) -> None:
        self._write(protocol.encode_setting(key, value))

    def set_tools(self, names: list[str]) -> None:
        self._write(protocol.encode_tools(names))

    def query_mcp(self) -> None:
        self._write(protocol.encode_mcp())

    def team_spawn(self, role: str, task: str) -> None:
        self._write(protocol.encode_team(role, task))

    def team_status(self) -> None:
        self._write(protocol.encode_team(action="status"))

    def team_off(self) -> None:
        self._write(protocol.encode_team(action="off"))

    def set_ctf(self, on: bool) -> None:
        self._write(protocol.encode_ctf(on))

    def team_mode(self, on: bool) -> None:
        self._write(protocol.encode_team(action="on" if on else "off"))

    def team_cancel(self) -> None:
        self._write(protocol.encode_team(action="cancel"))

    def shutdown(self) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None:
            self._proc = None
            return
        self._write(self._shutdown_line())
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        finally:
            self._proc = None

    # ---------- 内部 ----------
    def _write(self, payload: str) -> None:
        proc = self._proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            self._emit({"kind": protocol.ERROR, "data": {"text": "子进程未在运行，无法发送"}})
            return
        with self._write_lock:
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._emit({"kind": protocol.ERROR, "data": {"text": f"写入子进程失败: {exc}"}})
