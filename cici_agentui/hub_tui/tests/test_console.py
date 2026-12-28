"""HubTUI（独立目录 cici_agentui/hub_tui）离线单测：monkeypatch HubClient._req。"""
from __future__ import annotations

import asyncio

from hub_tui import HubClient, HubConsoleApp, parse_batch_args, parse_new_args
from textual.widgets import DataTable, Input, Static


async def _wait(pred, pilot, timeout=6.0):
    import time as _t
    deadline = _t.monotonic() + timeout
    while _t.monotonic() < deadline:
        await asyncio.sleep(0.02)
        await pilot.pause()
        if pred():
            return True
    return False


def test_parse_helpers():
    items, opts = parse_batch_args("misc1,web1 --parallel 3 --model m9 --kind lite")
    assert items == [{"challenge": "misc1"}, {"challenge": "web1"}]
    assert opts == {"parallel": 3, "model": "m9", "kind": "lite"}
    items, opts = parse_batch_args("crypto1")
    assert items == [{"challenge": "crypto1"}] and opts == {"parallel": 2}
    for bad in ("", "--parallel 2"):
        try:
            parse_batch_args(bad)
            raise AssertionError("应该报错")
        except ValueError:
            pass
    assert parse_new_args("ctf 解 misc1") == ("ctf", "解 misc1")
    assert parse_new_args("lite") == ("lite", "")
    assert parse_new_args("直接给任务") == ("ctf", "直接给任务")
    assert parse_new_args("") == ("ctf", "")


class FakeHub:
    def __init__(self):
        self.calls: list[tuple] = []
        self.sessions = [
            {"id": "s1", "state": "idle", "kind": "ctf", "tag": "hub-1",
             "model": "m1", "steps": 3, "cost": 0.02},
            {"id": "s2", "state": "dead", "kind": "lite", "tag": "lite-1",
             "model": "m2", "steps": 0, "cost": 0.0},
            {"id": "ext:ctf:chat-9", "external": True, "state": "done", "kind": "ctf",
             "tag": "chat-9", "model": "m-ext", "steps": 4, "cost": 0.1,
             "challenge": "misc1", "ok": True, "reason": "success",
             "files": ["summary.json", "transcript.jsonl", "writeup.md"]},
        ]
        self.jobs = [
            {"id": "j1", "state": "running", "parallel": 2, "total": 2,
             "counts": {"done": 1, "running": 1}},
        ]
        self.health = {"ok": True, "version": "0.3.1", "pid": 1, "sessions": 2,
                       "features": ["jobs", "external", "notify", "lite"]}

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/health":
            return self.health
        if method == "GET" and path in ("/api/sessions", "/api/sessions?external=1"):
            return self.sessions
        if method == "GET" and path == "/api/external/ctf/chat-9":
            return self.sessions[2]
        if method == "GET" and path.startswith("/api/external/"):
            return {}
        if method == "GET" and path == "/api/jobs":
            return self.jobs
        if method == "POST" and path == "/api/jobs":
            return {"id": "jnew", "state": "queued", "total": len(body["items"])}
        if method == "GET" and path == "/api/jobs/j1":
            return {"id": "j1", "state": "done", "parallel": 1, "total": 1,
                    "items": [{"index": 0, "challenge": "misc1", "status": "done",
                               "result": {"ok": True, "reason": "answer",
                                          "answer": "flag{x}", "steps": 2, "cost": 0.01}}]}
        if method == "POST" and path == "/api/jobs/j1/cancel":
            return {"id": "j1", "state": "cancelled"}
        if method == "POST" and path == "/api/sessions":
            return {"id": "snew", "tag": "hub-new"}
        if method == "DELETE" and path == "/api/sessions/s1":
            return {"ok": True}
        return {}


def _patch(monkeypatch):
    fake = FakeHub()
    monkeypatch.setattr(HubClient, "_req",
                        lambda self, method, path, body=None: fake(method, path, body))
    return fake


def test_client_methods(monkeypatch):
    fake = _patch(monkeypatch)
    c = HubClient("http://x:1", workspace="w", model="m0")
    assert c.list_sessions()[0]["id"] == "s1"
    assert fake.calls[-1] == ("GET", "/api/sessions?external=1", None)
    assert c.get_external("ctf", "chat-9")["tag"] == "chat-9"
    c.list_sessions(include_external=False)
    assert fake.calls[-1] == ("GET", "/api/sessions", None)
    assert c.create_session(kind="ctf", task="解 misc1", ctf=True)["id"] == "snew"
    assert fake.calls[-1] == ("POST", "/api/sessions",
                              {"kind": "ctf", "workspace": "w", "task": "解 misc1", "ctf": True})
    assert c.submit_job([{"challenge": "misc1"}], parallel=3, model="m9", kind="ctf")["id"] == "jnew"
    assert fake.calls[-1][2] == {"items": [{"challenge": "misc1"}], "parallel": 3,
                                 "kind": "ctf", "model": "m9"}
    assert c.get_job("j1")["items"][0]["result"]["answer"] == "flag{x}"
    assert c.cancel_job("j1")["state"] == "cancelled"
    assert c.delete_session("s1")["ok"] is True
    # 没返回 id / 错误响应要报错
    monkeypatch.setattr(HubClient, "_req", lambda self, m, p, body=None: {})
    for fn in (lambda: c.create_session(), lambda: c.submit_job([{"challenge": "a"}])):
        try:
            fn()
            raise AssertionError("应该报错")
        except RuntimeError:
            pass


def test_console_lists_sessions_and_jobs(monkeypatch):
    fake = _patch(monkeypatch)
    app = HubConsoleApp(HubClient("http://x:1"), refresh_interval=60.0)

    async def run():
        async with app.run_test(size=(120, 34)) as pilot:
            await _wait(lambda: app.query_one("#sessions", DataTable).row_count == 3, pilot)
            assert app.query_one("#jobs", DataTable).row_count == 1
            top = str(app.query_one("#top", Static).render())
            assert "会话 3" in top and "hub 2" in top and "外部 1" in top and "任务 1" in top
            assert "v0.3.1" in top
            assert ("GET", "/api/sessions?external=1", None) in fake.calls
            assert ("GET", "/api/health", None) in fake.calls

    asyncio.run(run())


def test_console_batch_and_new(monkeypatch):
    fake = _patch(monkeypatch)
    app = HubConsoleApp(HubClient("http://x:1", workspace="w"), refresh_interval=60.0)

    async def run():
        async with app.run_test(size=(120, 34)) as pilot:
            await _wait(lambda: app.query_one("#sessions", DataTable).row_count == 3, pilot)
            box = app.query_one("#input", Input)
            await pilot.press("b")
            await _wait(lambda: box.has_class("on"), pilot)
            box.value = "misc1,web1 --parallel 3 --model m9"
            await pilot.press("enter")
            await _wait(lambda: any(c[0] == "POST" and c[1] == "/api/jobs" for c in fake.calls), pilot)
            post = [c for c in fake.calls if c[0] == "POST" and c[1] == "/api/jobs"]
            assert post[-1][2]["items"] == [{"challenge": "misc1"}, {"challenge": "web1"}]
            assert post[-1][2]["parallel"] == 3 and post[-1][2]["model"] == "m9"
            await _wait(lambda: not box.has_class("on"), pilot)
            await pilot.press("n")
            await _wait(lambda: box.has_class("on"), pilot)
            box.value = "ctf 解 misc1"
            await pilot.press("enter")
            await _wait(lambda: any(c[0] == "POST" and c[1] == "/api/sessions" for c in fake.calls), pilot)
            created = [c for c in fake.calls if c[0] == "POST" and c[1] == "/api/sessions"]
            assert created[-1][2] == {"kind": "ctf", "workspace": "w",
                                      "task": "解 misc1", "ctf": True}
            await pilot.press("b")
            await _wait(lambda: box.has_class("on"), pilot)
            await pilot.press("enter")
            await _wait(lambda: not box.has_class("on"), pilot)
            assert not box.has_class("on")

    asyncio.run(run())


def test_console_attach_detail_cancel_stop(monkeypatch):
    fake = _patch(monkeypatch)
    app = HubConsoleApp(HubClient("http://x:1"), refresh_interval=60.0)

    async def run():
        async with app.run_test(size=(120, 34)) as pilot:
            await _wait(lambda: app.query_one("#sessions", DataTable).row_count == 3, pilot)
            await pilot.press("j")
            await pilot.pause()
            await pilot.press("enter")
            await _wait(lambda: "flag{x}" in str(app.query_one("#detail", Static).render()), pilot)
            detail = str(app.query_one("#detail", Static).render())
            assert "flag{x}" in detail and "misc1" in detail
            await pilot.press("c")
            await _wait(lambda: ("POST", "/api/jobs/j1/cancel", {}) in fake.calls, pilot)
            await pilot.press("s")
            await pilot.pause()
            await pilot.press("d")
            await _wait(lambda: ("DELETE", "/api/sessions/s1", None) in fake.calls, pilot)
            await pilot.press("enter")
            await pilot.pause()

    asyncio.run(run())
    assert app.return_value == {"attach": "s1"}


def test_console_handles_hub_down(monkeypatch):
    def boom(self, method, path, body=None):
        raise RuntimeError("无法连接 hub http://x:1: refused")

    monkeypatch.setattr(HubClient, "_req", boom)
    app = HubConsoleApp(HubClient("http://x:1"), refresh_interval=60.0)

    async def run():
        async with app.run_test(size=(120, 34)) as pilot:
            await _wait(lambda: "连接失败" in str(app.query_one("#top", Static).render()), pilot)
            top = str(app.query_one("#top", Static).render())
            assert "连接失败" in top
            assert app.query_one("#sessions", DataTable).row_count == 0

    asyncio.run(run())


def test_agentui_untouched():
    """hub_tui 走独立客户端：agentui 的 HubBackend 不因 hub v0.2 加新方法。"""
    from agentui.adapters.hub import HubBackend
    for attr in ("list_jobs", "list_sessions", "attach_session", "submit_job"):
        assert not hasattr(HubBackend, attr), f"agentui.adapters.hub 不该有 {attr}"


def test_console_external_session_readonly(monkeypatch):
    fake = _patch(monkeypatch)
    app = HubConsoleApp(HubClient("http://x:1"), refresh_interval=60.0)

    async def run():
        async with app.run_test(size=(120, 34)) as pilot:
            await _wait(lambda: app.query_one("#sessions", DataTable).row_count == 3, pilot)
            table = app.query_one("#sessions", DataTable)
            await pilot.press("s")
            await pilot.pause()
            table.move_cursor(row=2)            # ext:ctf:chat-9
            await pilot.pause()
            await pilot.press("enter")
            await _wait(lambda: "外部会话（只读）" in str(app.query_one("#detail", Static).render()), pilot)
            detail = str(app.query_one("#detail", Static).render())
            assert "chat-9" in detail and "summary.json" in detail
            # d 不能删外部会话
            await pilot.press("d")
            await _wait(lambda: "外部会话只读" in str(app.query_one("#hint", Static).render())
                        or "外部会话只读" in str(app.query_one("#top", Static).render()), pilot)
            assert not any(c[0] == "DELETE" for c in fake.calls)
            # 外部会话列表里有 ext· 前缀的状态
            state_cell = table.get_row_at(2)[1]
            assert state_cell == "ext·done"

    asyncio.run(run())


def test_console_warns_on_old_daemon(monkeypatch):
    """daemon 是 v0.2（没有 external 能力）→ 顶栏明确提示要重启 daemon。"""
    fake = _patch(monkeypatch)
    fake.health = {"ok": True, "version": "0.2.0", "pid": 1, "sessions": 0}
    app = HubConsoleApp(HubClient("http://x:1"), refresh_interval=60.0)

    async def run():
        async with app.run_test(size=(130, 34)) as pilot:
            await _wait(lambda: "过旧" in str(app.query_one("#top", Static).render()), pilot)
            top = str(app.query_one("#top", Static).render())
            assert "v0.2.0" in top and "过旧" in top and "start-hub.ps1" in top

    asyncio.run(run())
