"""cici_lite 适配器：驱动 `python -m cici_lite --jsonl` 子进程（JSONL over stdio）。

argv：python -m cici_lite --jsonl --workdir <ws> --model <model> --transcript <root>/cici_lite/runs/<tag>.jsonl
cwd 指向仓库根（让 `python -m cici_lite` 能 import）；stdout 每行 JSON → registry.publish；
stdin 写语义命令（user / cancel / budget / exit）。协议见 cici_lite/jsonl.py。
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path
from typing import Any, Optional

from ..runs import ROOT


class LiteAdapter:
    def __init__(
        self,
        sess,
        *,
        registry=None,
        model: str = "",
        workspace: str = ".",
        steps=None,
        cost=None,
        seconds=None,
        tag: Optional[str] = None,
        root: str | Path = ROOT,
        transcript: Optional[str] = None,
        **options: Any,
    ):
        self.sess = sess
        self.registry = registry
        self.root = Path(root)
        self.workspace = str(workspace or ".")
        self._write_lock = threading.Lock()
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self._closed = False
        self._read_thread: Optional[threading.Thread] = None
        self._err_thread: Optional[threading.Thread] = None

        tag_ = str(tag or sess.tag or "")
        if transcript is None and tag_:
            transcript = str(self.root / "cici_lite" / "runs" / f"{tag_}.jsonl")
        argv = [sys.executable, "-m", "cici_lite", "--jsonl", "--workdir", self.workspace]
        if model:
            argv += ["--model", str(model)]
        if steps is not None:
            argv += ["--steps", str(int(steps))]
        if cost is not None:
            argv += ["--cost", str(cost)]
        if seconds is not None:
            argv += ["--seconds", str(seconds)]
        if transcript:
            argv += ["--transcript", str(transcript)]
        self.argv = argv
        self.transcript = transcript

        self.proc = subprocess.Popen(
            argv,
            cwd=str(self.root),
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

    def stderr_tail(self) -> list[str]:
        return list(self._stderr_tail)

    # ---------- 写 stdin ----------
    def send(self, obj: dict) -> None:
        with self._write_lock:
            proc = self.proc
            if self._closed or proc is None or proc.poll() is not None or proc.stdin is None:
                raise RuntimeError("cici_lite 进程未在运行")
            payload = json.dumps(obj, ensure_ascii=False) + "\n"
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
            except (BrokenPipeError, OSError, ValueError) as exc:
                raise RuntimeError(f"写入 cici_lite 失败: {exc}") from exc

    # 语义方法（与 BridgeAdapter 同名，server 的动作分发无需区分 kind）
    def user(self, text: str) -> None:
        self.send({"type": "user", "text": str(text)})

    def cancel(self) -> None:
        self.send({"type": "cancel"})

    def budget(self, **kw) -> None:
        payload: dict[str, Any] = {"type": "budget"}
        for key in ("steps", "cost", "seconds"):
            if key in kw and kw[key] is not None:
                payload[key] = kw[key]
        self.send(payload)

    def exit(self) -> None:
        try:
            self.send({"type": "exit"})
        except RuntimeError:
            pass
