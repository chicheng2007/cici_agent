from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from cici_hub.notify import Notifier
from cici_hub.registry import Registry
from cici_hub.server import make_server


class FakeAdapter:
    def __init__(self, sess, registry, options):
        self.sess = sess
        self.registry = registry
        self.options = options
        self.lines: list[dict] = []
        self._exited = threading.Event()
        self._dead = False

    @property
    def pid(self):
        return 6262

    def user(self, text):
        self.lines.append({"type": "user", "text": text})

    def cancel(self):
        self.lines.append({"type": "cancel"})

    def exit(self):
        self.lines.append({"type": "exit"})
        self._exited.set()

    def poll(self):
        if self._dead:
            return 1
        return 0 if self._exited.is_set() else None

    def kill(self):
        self._exited.set()


def _hub(tmp_path, **kw):
    reg = Registry(state_path=None)
    created = []

    def factory(kind, sess, *, registry, options):
        a = FakeAdapter(sess, registry, options)
        created.append(a)
        return a

    notifier = kw.pop("notifier", None) or Notifier()
    srv = make_server("127.0.0.1", 0, token="t", registry=reg, adapter_factory=factory,
                      jobs_dir=tmp_path / "jobs", notifier=notifier,
                      start_background=False, **kw)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    return srv, reg, created, notifier, base


def _close(srv):
    srv.stop_background()
    srv.shutdown()
    srv.server_close()


def _call(base, method, path, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": "Bearer t"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        return exc.code, (json.loads(raw) if raw.strip() else {})


def test_max_sessions_rejects_extra(tmp_path):
    srv, reg, created, _n, base = _hub(tmp_path, max_sessions=1)
    try:
        code, _ = _call(base, "POST", "/api/sessions", {"kind": "ctf"})
        assert code == 201
        code, err = _call(base, "POST", "/api/sessions", {"kind": "ctf"})
        assert code == 429 and "max_sessions" in err["error"]
        # 死掉的会话不占名额
        _call(base, "DELETE", f"/api/sessions/{reg.list()[0].id}")
        code, _ = _call(base, "POST", "/api/sessions", {"kind": "ctf"})
        assert code == 201
    finally:
        _close(srv)


def test_idle_kill_and_session_timeout(tmp_path):
    srv, reg, created, notifier, _base = _hub(tmp_path, idle_kill=1.0)
    try:
        sess1 = reg.create(kind="ctf", tag="idle1", workspace=".", model="m")
        sess1.proc = FakeAdapter(sess1, reg, {})
        sess1.state = "idle"
        sess1.updated_at = time.time() - 10
        srv.reap_once()
        assert sess1.state == "dead"
        assert {"type": "exit"} in sess1.proc.lines
        assert any(isinstance(o, dict) and o.get("kind") == "hub"
                   and (o.get("data") or {}).get("event") == "idle-kill"
                   for _s, o in sess1.events)
        assert notifier.sent()[-1]["event"] == "session_end"

        # 正在忙（busy）的会话不会被 idle-kill
        srv.session_timeout = 1.0
        sess2 = reg.create(kind="ctf", tag="busy1", workspace=".", model="m")
        sess2.proc = FakeAdapter(sess2, reg, {})
        sess2.state = "busy"
        sess2.updated_at = time.time()
        srv.reap_once()
        assert sess2.state != "dead"
        sess2.created_at = time.time() - 10
        srv.reap_once()
        assert sess2.state == "dead"
        assert {"type": "cancel"} in sess2.proc.lines
        assert any(isinstance(o, dict) and (o.get("data") or {}).get("event") == "session-timeout"
                   for _s, o in sess2.events)
    finally:
        _close(srv)


def test_reaper_marks_dead_when_process_gone(tmp_path):
    srv, reg, created, notifier, _base = _hub(tmp_path)
    try:
        sess = reg.create(kind="ctf", tag="t1", workspace=".", model="m")
        sess.proc = FakeAdapter(sess, reg, {})
        sess.proc._dead = True          # 进程自己退了，但没发 process-exit 事件
        srv.reap_once()
        assert sess.state == "dead"
        assert notifier.sent()[-1]["event"] == "session_end"
        n = len(notifier.sent())
        srv.reap_once()
        assert len(notifier.sent()) == n   # 不重复通知
    finally:
        _close(srv)


def test_notify_on_answer_and_once(tmp_path):
    srv, reg, created, notifier, _base = _hub(tmp_path)
    try:
        sess = reg.create(kind="ctf", tag="a1", workspace=".", model="m")
        reg.publish(sess, {"kind": "finished", "data": {
            "reason": "answer", "answer": "flag{x}", "steps": 4, "cost": 0.1}})
        reg.publish(sess, {"kind": "finished", "data": {
            "reason": "answer", "answer": "flag{x}", "steps": 4, "cost": 0.1}})
        events = [x["event"] for x in notifier.sent()]
        assert events.count("answer") == 1
        reg.publish(sess, {"kind": "done", "data": {"reason": "process-exit", "code": 0}})
        events = [x["event"] for x in notifier.sent()]
        assert events.count("session_end") == 1
    finally:
        _close(srv)


def test_prune_dead_on_startup(tmp_path):
    reg = Registry(state_path=None)
    reg.create(kind="ctf", tag="dead1", workspace=".", model="m")
    reg.mark_dead(reg.list()[0])
    reg.create(kind="ctf", tag="alive1", workspace=".", model="m")
    srv = make_server("127.0.0.1", 0, registry=reg, prune_dead=True,
                      jobs_dir=tmp_path / "jobs", start_background=False)
    try:
        ids = [s.tag for s in reg.list()]
        assert ids == ["alive1"]
    finally:
        srv.stop_background()
        srv.server_close()
