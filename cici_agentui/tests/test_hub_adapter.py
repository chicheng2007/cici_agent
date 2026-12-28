"""HubBackend 离线单测：会话解析、SSE 翻译/重连、命令路径与 CLI 参数。"""
from __future__ import annotations

import json

from agentui import protocol
from agentui.adapters.hub import HubBackend


class FakeResponse:
    def __init__(self, lines, on_close=None):
        self.lines = list(lines)
        self.on_close = on_close
        self.closed = False

    def __iter__(self):
        return iter(self.lines)

    def close(self):
        self.closed = True
        if self.on_close is not None:
            self.on_close()


def _sse(obj):
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")


def test_start_session_resolution_three_cases(monkeypatch):
    calls = []

    def fake_req(self, method, path, body=None):
        calls.append((method, path, body))
        if method == "GET" and path == "/api/sessions":
            return self._fake_sessions
        if method == "POST" and path == "/api/sessions":
            return {"id": "snew", "tag": "hub-1"}
        return {}

    monkeypatch.setattr(HubBackend, "_req", fake_req)
    monkeypatch.setattr(HubBackend, "_sse_loop", lambda self, on_event: None)

    # 1) 指定 session → 不查也不建
    b = HubBackend("http://x:1", session="s1")
    b._fake_sessions = []
    b.start(lambda e: None)
    assert b._sid == "s1"
    assert calls == []

    # 2) 未指定且列表为空 → POST 新建
    calls.clear()
    b2 = HubBackend("http://x:1", kind="ctf", workspace="/w", model="m1")
    b2._fake_sessions = []
    b2.start(lambda e: None)
    assert b2._sid == "snew"
    assert ("POST", "/api/sessions",
            {"kind": "ctf", "workspace": "/w", "model": "m1"}) in calls

    # 3) 列表有非 dead → 复用第一个
    calls.clear()
    b3 = HubBackend("http://x:1")
    b3._fake_sessions = [
        {"id": "dead1", "state": "dead"},
        {"id": "alive1", "state": "idle"},
        {"id": "alive2", "state": "busy"},
    ]
    b3.start(lambda e: None)
    assert b3._sid == "alive1"
    assert not any(c[0] == "POST" for c in calls)


def test_sse_translates_and_drops_finished(monkeypatch):
    backend = HubBackend("http://x:1", reconnect_delay=0.01)
    backend._sid = "s1"
    events = []

    def on_close():
        backend._closed = True

    resp = FakeResponse([
        _sse({"kind": "assistant", "step": 1, "data": {"content": "hi"}, "seq": 3}),
        _sse({"kind": "finished", "data": {"reason": "answer"}, "seq": 4}),
    ], on_close=on_close)
    monkeypatch.setattr(HubBackend, "_open_sse", lambda self, url: resp)
    backend._sse_loop(events.append)
    assert events == [{"kind": protocol.ASSISTANT, "data": {"text": "hi"}}]
    assert backend._last_seq == 4


def test_command_paths_and_bodies(monkeypatch):
    backend = HubBackend("http://x:1")
    backend._sid = "s1"
    calls = []

    def fake_req(self, method, path, body=None):
        calls.append((method, path, body))
        return {}

    monkeypatch.setattr(HubBackend, "_req", fake_req)
    backend.send("hi")
    backend.cancel()
    backend.set_model("qwen4-max")
    backend.set_budget(steps=5, cost=1.5, seconds=None)
    backend.set_setting("team", True)
    backend.set_tools(["py", "disasm"])
    backend.resume("chat-1")
    backend.set_ctf(True)
    backend.team_mode(True)
    backend.team_mode(False)
    backend.query_mcp()
    assert calls == [
        ("POST", "/api/sessions/s1/messages", {"text": "hi"}),
        ("POST", "/api/sessions/s1/interrupt", {}),
        ("POST", "/api/sessions/s1/model", {"name": "qwen4-max"}),
        ("POST", "/api/sessions/s1/budget", {"steps": 5, "cost": 1.5}),
        ("POST", "/api/sessions/s1/setting", {"key": "team", "on": True}),
        ("POST", "/api/sessions/s1/tools", {"list": ["py", "disasm"]}),
        ("POST", "/api/sessions/s1/resume", {"tag": "chat-1"}),
        ("POST", "/api/sessions/s1/ctf", {"on": True}),
        ("POST", "/api/sessions/s1/team", {"action": "on"}),
        ("POST", "/api/sessions/s1/team", {"action": "off"}),
        ("POST", "/api/sessions/s1/mcp", {}),
    ]


def test_sse_disconnect_reconnects_with_since(monkeypatch):
    backend = HubBackend("http://x:1", reconnect_delay=0.01)
    backend._sid = "s1"
    urls = []
    events = []

    def on_close():
        backend._closed = True

    responses = [
        FakeResponse([_sse({"kind": "assistant", "data": {"content": "a"}, "seq": 5})]),
        FakeResponse([], on_close=on_close),
    ]

    def fake_open(self, url):
        urls.append(url)
        return responses.pop(0)

    monkeypatch.setattr(HubBackend, "_open_sse", fake_open)
    backend._sse_loop(events.append)
    assert len(urls) >= 2
    assert "since=0" in urls[0]
    assert "since=5" in urls[1]
    assert events == [{"kind": "assistant", "data": {"text": "a"}}]


def test_parser_accepts_hub_without_backend(monkeypatch):
    from agentui import __main__ as main_mod

    args = main_mod.build_parser().parse_args(
        ["--adapter", "hub", "--hub", "http://x:1", "--session", "s1"])
    assert args.adapter == "hub"
    assert args.hub == "http://x:1"
    assert args.session == "s1"
    assert args.backend is None

    captured = {}

    class FakeHub:
        def __init__(self, base_url, **kwargs):
            captured["base_url"] = base_url
            captured["kwargs"] = kwargs

    class FakeApp:
        _reload_requested = False

        def __init__(self, backend, title=None):
            captured["backend"] = backend

        def run(self):
            captured["ran"] = True

    monkeypatch.setattr(main_mod, "HubBackend", FakeHub)
    monkeypatch.setattr(main_mod, "AgentUI", FakeApp)
    rc = main_mod.main(["--adapter", "hub", "--hub", "http://x:1", "--session", "s1"])
    assert rc == 0 and captured["ran"] is True
    assert captured["base_url"] == "http://x:1"
    assert captured["kwargs"]["session"] == "s1"
