"""cici_hub 适配器（--adapter hub）：TUI 只做表现层，会话由 hub daemon 管理。

HTTP 发命令；SSE 收事件。hub 的 SSE 事件 = cici bridge 原始 JSON 行 + seq，
所以这里直接复用 cici_bridge.translate_line 翻译成 protocol 规范化事件。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

from ..backend import Backend, EventHandler
from .cici_bridge import translate_line


class HubBackend(Backend):
    label = "hub"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8787",
        token: Optional[str] = None,
        session: Optional[str] = None,
        *,
        kind: str = "ctf",
        workspace: str = ".",
        model: Optional[str] = None,
        timeout: float = 10.0,
        reconnect_delay: float = 1.0,
    ):
        self.base_url = str(base_url).rstrip("/")
        self.token = token
        self.session = session
        self.kind = kind
        self.workspace = workspace
        self.model = model
        self.timeout = float(timeout)
        self._reconnect_delay = float(reconnect_delay)
        self._sid: Optional[str] = None
        self._on_event: Optional[EventHandler] = None
        self._last_seq = 0
        self._closed = False
        self._resp: Any = None
        self._thread: Optional[threading.Thread] = None
        self._req_lock = threading.Lock()

    # ---------- HTTP ----------
    def _headers(self, extra: Optional[dict] = None) -> dict:
        headers = dict(extra or {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _req(self, method: str, path: str, body: Any = None) -> Any:
        url = self.base_url + path
        headers = self._headers()
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            msg = raw
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and parsed.get("error"):
                    msg = str(parsed["error"])
            except (ValueError, TypeError):
                pass
            raise RuntimeError(f"{method} {path} → HTTP {exc.code}: {msg or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"无法连接 hub {self.base_url}: {exc.reason}") from exc
        if not raw.strip():
            return {}
        try:
            return json.loads(raw)
        except ValueError:
            return {"raw": raw}

    def _session_path(self, suffix: str = "") -> str:
        if not self._sid:
            raise RuntimeError("hub 会话尚未启动")
        return f"/api/sessions/{self._sid}{suffix}"

    # ---------- 生命周期 ----------
    def start(self, on_event: EventHandler) -> None:
        self._on_event = on_event
        if self.session:
            self._sid = str(self.session)
        else:
            sessions = self._req("GET", "/api/sessions")
            if isinstance(sessions, dict):
                sessions = sessions.get("sessions") or []
            if not isinstance(sessions, list):
                sessions = []
            alive = [s for s in sessions
                     if isinstance(s, dict) and s.get("state") != "dead" and s.get("id")]
            if alive:
                self._sid = str(alive[0]["id"])
            else:
                body = {"kind": self.kind, "workspace": self.workspace}
                if self.model:
                    body["model"] = self.model
                res = self._req("POST", "/api/sessions", body)
                sid = res.get("id") if isinstance(res, dict) else None
                if not sid:
                    raise RuntimeError(f"hub 未返回会话 id: {res!r}")
                self._sid = str(sid)
        self._thread = threading.Thread(
            target=self._sse_loop, args=(on_event,), daemon=True)
        self._thread.start()

    def _open_sse(self, url: str):
        headers = self._headers({"Accept": "text/event-stream"})
        req = urllib.request.Request(url, headers=headers)
        return urllib.request.urlopen(req, timeout=None)

    def _sse_loop(self, on_event: EventHandler) -> None:
        while not self._closed:
            url = self._session_path(f"/events?since={self._last_seq}")
            if self.token:
                url += "&token=" + urllib.parse.quote(self.token)
            resp = None
            try:
                resp = self._open_sse(self.base_url + url)
                self._resp = resp
                for raw in resp:
                    if self._closed:
                        break
                    if isinstance(raw, (bytes, bytearray)):
                        line = raw.decode("utf-8", "replace")
                    else:
                        line = str(raw)
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload:
                        continue
                    try:
                        obj = json.loads(payload)
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(obj, dict):
                        continue
                    seq = obj.get("seq")
                    if isinstance(seq, int):
                        self._last_seq = max(self._last_seq, seq)
                    # hub 自己记的用户消息事件（type=user）只用于状态机，TUI 已本地渲染
                    if obj.get("type") == "user" or obj.get("kind") == "user":
                        continue
                    raw_obj = {k: v for k, v in obj.items() if k != "seq"}
                    evt = translate_line(json.dumps(raw_obj, ensure_ascii=False))
                    if evt is not None and not self._closed:
                        on_event(evt)
            except Exception:
                pass
            finally:
                self._resp = None
                if resp is not None:
                    try:
                        resp.close()
                    except Exception:
                        pass
            if self._closed:
                break
            time.sleep(self._reconnect_delay)

    # ---------- 命令 ----------
    def send(self, text: str) -> None:
        self._req("POST", self._session_path("/messages"), {"text": str(text)})

    def cancel(self) -> None:
        self._req("POST", self._session_path("/interrupt"), {})

    def set_budget(self, steps=None, cost=None, seconds=None) -> None:
        body = {}
        if steps is not None:
            body["steps"] = steps
        if cost is not None:
            body["cost"] = cost
        if seconds is not None:
            body["seconds"] = seconds
        self._req("POST", self._session_path("/budget"), body)

    def set_multi(self, n: int) -> None:
        self._req("POST", self._session_path("/multi"), {"n": int(n)})

    def set_model(self, name: str) -> None:
        self._req("POST", self._session_path("/model"), {"name": str(name)})

    def set_tools(self, names: list[str]) -> None:
        self._req("POST", self._session_path("/tools"), {"list": [str(x) for x in names]})

    def set_setting(self, key: str, value: bool) -> None:
        self._req("POST", self._session_path("/setting"),
                  {"key": str(key), "on": bool(value)})

    def resume(self, tag: str) -> None:
        self._req("POST", self._session_path("/resume"), {"tag": str(tag)})

    def query_mcp(self) -> None:
        self._req("POST", self._session_path("/mcp"), {})

    def team_spawn(self, role: str, task: str) -> None:
        self._req("POST", self._session_path("/team"),
                  {"action": "spawn", "role": str(role), "task": str(task)})

    def team_status(self) -> None:
        self._req("POST", self._session_path("/team"), {"action": "status"})

    def team_off(self) -> None:
        self._req("POST", self._session_path("/team"), {"action": "off"})

    def team_mode(self, on: bool) -> None:
        self._req("POST", self._session_path("/team"),
                  {"action": "on" if on else "off"})

    def team_cancel(self) -> None:
        self._req("POST", self._session_path("/team"), {"action": "cancel"})

    def set_ctf(self, on: bool) -> None:
        self._req("POST", self._session_path("/ctf"), {"on": bool(on)})

    def shutdown(self) -> None:
        self._closed = True
        resp = self._resp
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
