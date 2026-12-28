"""驱动 ctf bridge 子进程（JSONL over stdio）。

argv：python -m cici bridge --workdir <ws> --tag <tag> --model <model> [--tools ...]
cwd 指向仓库的 ctf/（让 `python -m cici` 能 import 到 cici）。
stdout 每行 JSON → registry.publish（SSE 事件 = 原始 JSON 行 + seq）；stdin 写语义命令。
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Any, Iterable, Optional

from ..runs import CTF_DIR


class BridgeAdapter:
    def __init__(
        self,
        sess,
        *,
        registry=None,
        model: str = "",
        workspace: str = ".",
        tools: Optional[Iterable[str]] = None,
        multi: int = 0,
        steps=None,
        cost=None,
        seconds=None,
        tag: Optional[str] = None,
        ctf_dir: str | Path = CTF_DIR,
        task: str = "",
        ctf: bool = False,
    ):
        self.sess = sess
        self.registry = registry
        self._model = str(model or "")
        self.workspace = str(workspace or ".")
        self.ctf_dir = Path(ctf_dir)
        self._write_lock = threading.Lock()
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self._closed = False
        self._read_thread: Optional[threading.Thread] = None
        self._err_thread: Optional[threading.Thread] = None

        tag_ = str(tag or sess.tag or "")
        argv = [
            sys.executable, "-m", "cici", "bridge",
            "--workdir", self.workspace,
            "--tag", tag_,
            "--model", self._model,
        ]
        if tools:
            argv += ["--tools", ",".join(str(x) for x in tools)]
        if multi:
            argv += ["--multi", str(int(multi))]
        if steps is not None:
            argv += ["--steps", str(int(steps))]
        if cost is not None:
            argv += ["--cost", str(cost)]
        if seconds is not None:
            argv += ["--seconds", str(seconds)]
        if task:
            argv += ["--task", str(task)]
        self.argv = argv

        self.proc = subprocess.Popen(
            argv,
            cwd=str(self.ctf_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._read_thread = threading.Thread(target=self._read, daemon=True)
        self._read_thread.start()
        self._err_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._err_thread.start()
        if ctf:
            try:
                self.ctf(True)
            except RuntimeError:
                pass

    # ---------- 进程属性 ----------
    @property
    def pid(self) -> Optional[int]:
        return getattr(self.proc, "pid", None)

    def poll(self) -> Optional[int]:
        return self.proc.poll()

    def wait(self, timeout: Optional[float] = None):
        return self.proc.wait(timeout=timeout)

    def kill(self) -> None:
        try:
            if self.proc.poll() is None:
                self.proc.kill()
        except OSError:
            pass

    # ---------- 读线程 ----------
    def _publish(self, obj: dict) -> None:
        if self.registry is not None:
            self.registry.publish(self.sess, obj)
        else:
            # 无 registry 的兜底（正常使用总会传 registry）
            self.sess.seq += 1
            self.sess.events.append((self.sess.seq, obj))

    def _read(self) -> None:
        proc = self.proc
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except (ValueError, TypeError):
                        obj = {"kind": "log", "data": {"text": line[:400]}}
                    if not isinstance(obj, dict):
                        obj = {"kind": "log", "data": {"text": str(obj)[:400]}}
                    self._publish(obj)
        finally:
            try:
                code = proc.wait(timeout=2)
            except Exception:
                code = proc.poll()
            self._publish({"kind": "done", "data": {"reason": "process-exit", "code": code}})

    def _drain_stderr(self) -> None:
        try:
            if self.proc.stderr is not None:
                for line in self.proc.stderr:
                    line = line.rstrip("\n")
                    if line:
                        self._stderr_tail.append(line)
        except (OSError, ValueError):
            pass

    # ---------- 写 stdin ----------
    def send(self, obj: dict) -> None:
        with self._write_lock:
            proc = self.proc
            if self._closed or proc is None or proc.poll() is not None or proc.stdin is None:
                raise RuntimeError("bridge 进程未在运行")
            payload = json.dumps(obj, ensure_ascii=False) + "\n"
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError) as exc:
                raise RuntimeError(f"写入 bridge 失败: {exc}") from exc

    # 语义方法
    def user(self, text: str) -> None:
        self.send({"type": "user", "text": str(text)})

    def cancel(self) -> None:
        self.send({"type": "cancel"})

    def budget(self, **kw) -> None:
        payload: dict[str, Any] = {"type": "budget"}
        for key in ("steps", "cost", "seconds", "tokens"):
            if key in kw and kw[key] is not None:
                payload[key] = kw[key]
        self.send(payload)

    def model(self, name: str) -> None:
        self.send({"type": "model", "name": str(name)})

    # 兼容别名
    def set_model(self, name: str) -> None:
        self.model(name)

    def tools(self, names: Iterable[str]) -> None:
        self.send({"type": "tools", "list": [str(x) for x in (names or [])]})

    def setting(self, key: str, on) -> None:
        self.send({"type": "setting", "key": str(key), "on": bool(on)})

    def multi(self, n: int) -> None:
        self.send({"type": "multi", "n": int(n)})

    def resume(self, tag: str) -> None:
        self.send({"type": "resume", "tag": str(tag)})

    def mcp(self) -> None:
        self.send({"type": "mcp"})

    def team(self, obj: Any) -> None:
        payload: dict[str, Any] = {"type": "team"}
        if isinstance(obj, dict):
            for key in ("action", "role", "task"):
                if key in obj and obj[key] is not None:
                    payload[key] = obj[key]
        elif obj is not None:
            payload["action"] = str(obj)
        payload.setdefault("action", "status")
        self.send(payload)

    def ctf(self, on) -> None:
        self.send({"type": "ctf", "on": bool(on)})

    def exit(self) -> None:
        try:
            self.send({"type": "exit"})
        except RuntimeError:
            pass
