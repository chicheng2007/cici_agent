"""通知：会话出答案 / 结束、批量任务结束时发 webhook 或跑自定义命令（都用标准库）。

- webhook：POST JSON（`--notify-webhook http://…`）
- cmd：`--notify-cmd "python script.py --flag"`，payload JSON 从 stdin 传入，环境变量
  额外带 `CICI_HUB_EVENT`（事件名）、`CICI_HUB_PAYLOAD`（同一份 JSON 字符串）
发送一律异步（守护线程）+ 吞掉所有异常，绝不拖慢 / 弄崩 hub。
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import time
import urllib.request


class Notifier:
    def __init__(self, cmd=None, webhook=None, timeout: float = 5.0, max_log: int = 50):
        self.cmd = str(cmd).strip() if cmd else None
        self.webhook = str(webhook).strip() if webhook else None
        self.timeout = float(timeout)
        self._lock = threading.Lock()
        self._sent: list[dict] = []
        self._max_log = int(max_log)
        self._threads: list[threading.Thread] = []

    @property
    def enabled(self) -> bool:
        return bool(self.cmd or self.webhook)

    def sent(self) -> list[dict]:
        with self._lock:
            return list(self._sent)

    def send(self, event: dict) -> None:
        if not isinstance(event, dict):
            return
        payload = dict(event)
        payload.setdefault("ts", time.time())
        with self._lock:
            self._sent.append({"ts": payload["ts"], "event": payload.get("event")})
            del self._sent[:-self._max_log]
        if not self.enabled:
            return                     # 没配 cmd/webhook：只记一笔（sent() 可见），不真发
        if self.webhook:
            self._spawn(self._post, payload)
        if self.cmd:
            self._spawn(self._run, payload)

    def _spawn(self, fn, payload: dict) -> None:
        t = threading.Thread(target=fn, args=(payload,), daemon=True)
        self._threads = [x for x in self._threads if x.is_alive()][-8:]
        self._threads.append(t)
        t.start()

    def _post(self, payload: dict) -> None:
        try:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                self.webhook, data=data, method="POST",
                headers={"Content-Type": "application/json; charset=utf-8",
                         "User-Agent": "cici_hub"})
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp.read()
        except Exception:  # noqa: BLE001
            pass

    def _split_cmd(self) -> list[str]:
        try:
            return shlex.split(self.cmd, posix=(os.name != "nt"))
        except ValueError:
            return self.cmd.split()

    def _run(self, payload: dict) -> None:
        try:
            text = json.dumps(payload, ensure_ascii=False)
            env = dict(os.environ)
            env["CICI_HUB_EVENT"] = str(payload.get("event") or "")
            env["CICI_HUB_PAYLOAD"] = text
            subprocess.run(self._split_cmd(), input=text, text=True, env=env,
                           timeout=self.timeout, capture_output=True)
        except Exception:  # noqa: BLE001
            pass

    def join(self, timeout: float = 2.0) -> None:
        """等已发出的通知线程收尾（测试用）。"""
        for t in list(self._threads):
            t.join(timeout)
