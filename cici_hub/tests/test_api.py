from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from cici_hub import runs
from cici_hub.registry import Registry
from cici_hub.server import make_server


class FakeAdapter:
    def __init__(self, sess, registry, options):
        self.sess = sess
        self.registry = registry
        self.options = options
        self.lines: list[dict] = []
        self._exited = threading.Event()

    @property
    def pid(self):
        return 4242

    def user(self, text):
        self.lines.append({"type": "user", "text": text})

    def cancel(self):
        self.lines.append({"type": "cancel"})

    def budget(self, **kw):
        d = {"type": "budget"}
        d.update({k: v for k, v in kw.items() if v is not None})
        self.lines.append(d)

    def model(self, name):
        self.lines.append({"type": "model", "name": name})

    def tools(self, names):
        self.lines.append({"type": "tools", "list": list(names)})

    def setting(self, key, on):
        self.lines.append({"type": "setting", "key": key, "on": bool(on)})

    def multi(self, n):
        self.lines.append({"type": "multi", "n": n})

    def resume(self, tag):
        self.lines.append({"type": "resume", "tag": tag})

    def mcp(self):
        self.lines.append({"type": "mcp"})

    def team(self, obj):
        self.lines.append({"type": "team", **obj})

    def ctf(self, on):
        self.lines.append({"type": "ctf", "on": bool(on)})

    def exit(self):
        self.lines.append({"type": "exit"})
        self._exited.set()

    def poll(self):
        return 0 if self._exited.is_set() else None

    def kill(self):
        self._exited.set()


@pytest.fixture
def hub(tmp_path):
    created = []

    def factory(kind, sess, *, registry, options):
        adapter = FakeAdapter(sess, registry, options)
        created.append(adapter)
        return adapter

    reg = Registry(state_path=None)
    srv = make_server("127.0.0.1", 0, token="t", registry=reg, adapter_factory=factory,
                      jobs_dir=tmp_path / "jobs")
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever,
                              kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    yield {
        "srv": srv, "base": f"http://127.0.0.1:{port}", "token": "t",
        "created": created, "registry": reg,
    }
    srv.shutdown()
    srv.server_close()


def call(base, method, path, body=None, token=None):
    url = base + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        return exc.code, (json.loads(raw) if raw.strip() else {})


def test_auth_required_and_health(hub):
    code, _ = call(hub["base"], "GET", "/api/health")
    assert code == 401
    code, _ = call(hub["base"], "GET", "/api/health", token="wrong")
    assert code == 401
    code, body = call(hub["base"], "GET", "/api/health", token="t")
    assert code == 200 and body["ok"] is True
    assert body["sessions"] == 0
    # v0.3：health 报能力清单（控制台据此判断 daemon 是否过旧）
    assert "jobs" in body["features"] and "external" in body["features"]


def test_create_and_list_session(hub):
    code, body = call(hub["base"], "POST", "/api/sessions",
                      {"kind": "ctf", "workspace": ".", "model": "deepseek-flash"},
                      token="t")
    assert code == 201 and body["id"].startswith("s")
    assert body["tag"].startswith("hub-")
    sid = body["id"]
    assert hub["created"][0].options["model"] == "deepseek-flash"
    code, items = call(hub["base"], "GET", "/api/sessions", token="t")
    assert code == 200 and len(items) == 1 and items[0]["id"] == sid
    code, detail = call(hub["base"], "GET", f"/api/sessions/{sid}", token="t")
    assert code == 200 and detail["state"] == "idle"
    code, err = call(hub["base"], "POST", "/api/sessions", {"kind": "bogus"}, token="t")
    assert code == 400 and "kind" in err["error"]
    # v0.2：lite 也能起会话了
    code, lite = call(hub["base"], "POST", "/api/sessions", {"kind": "lite"}, token="t")
    assert code == 201 and lite["id"].startswith("s")
    code, _ = call(hub["base"], "DELETE", f"/api/sessions/{lite['id']}", token="t")
    assert code == 200


def test_every_session_action_writes_expected_line(hub):
    code, body = call(hub["base"], "POST", "/api/sessions", {"kind": "ctf"}, token="t")
    sid = body["id"]
    adapter = hub["created"][0]
    base = f"/api/sessions/{sid}"
    cases = [
        ("messages", {"text": "hello"}, {"type": "user", "text": "hello"}),
        ("interrupt", {}, {"type": "cancel"}),
        ("budget", {"steps": 60}, {"type": "budget", "steps": 60}),
        ("model", {"name": "qwen4-max"}, {"type": "model", "name": "qwen4-max"}),
        ("tools", {"list": ["py", "disasm"]}, {"type": "tools", "list": ["py", "disasm"]}),
        ("setting", {"key": "self_tools", "on": True},
         {"type": "setting", "key": "self_tools", "on": True}),
        ("multi", {"n": 3}, {"type": "multi", "n": 3}),
        ("resume", {"tag": "chat-1"}, {"type": "resume", "tag": "chat-1"}),
        ("mcp", {}, {"type": "mcp"}),
        ("team", {"action": "spawn", "role": "recon", "task": "look"},
         {"type": "team", "action": "spawn", "role": "recon", "task": "look"}),
        ("ctf", {"on": True}, {"type": "ctf", "on": True}),
    ]
    for action, payload, _expected in cases:
        code, res = call(hub["base"], "POST", base + "/" + action, payload, token="t")
        assert code == 200 and res.get("ok") is True, (action, code, res)
    assert adapter.lines == [expected for _a, _p, expected in cases]

    code, res = call(hub["base"], "DELETE", base, token="t")
    assert code == 200 and res["state"] == "dead"
    assert {"type": "exit"} in adapter.lines
    assert hub["registry"].get(sid).state == "dead"
    code, _ = call(hub["base"], "POST", base + "/messages", {"text": "late"}, token="t")
    assert code == 409


def _read_sse_event(resp):
    data_lines = []
    while True:
        raw = resp.readline()
        if not raw:
            raise AssertionError("SSE 提前 EOF")
        line = raw.decode("utf-8", "replace").strip()
        if line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif not line and data_lines:
            return json.loads("\n".join(data_lines))


def test_sse_replays_buffer_then_streams_live(hub):
    code, body = call(hub["base"], "POST", "/api/sessions", {"kind": "ctf"}, token="t")
    sid = body["id"]
    sess = hub["registry"].get(sid)
    hub["registry"].publish(sess, {"kind": "assistant", "data": {"content": "old"}})
    url = f"{hub['base']}/api/sessions/{sid}/events?since=0&token=t"
    with urllib.request.urlopen(url, timeout=10) as resp:
        evt1 = _read_sse_event(resp)
        assert evt1["seq"] == 1 and evt1["data"]["content"] == "old"
        hub["registry"].publish(sess, {"kind": "assistant", "data": {"content": "new"}})
        evt2 = _read_sse_event(resp)
        assert evt2["seq"] == 2 and evt2["data"]["content"] == "new"
    # since=2 时不会重复补发旧事件（用短读超时验证只拿到新事件）
    hub["registry"].publish(sess, {"kind": "assistant", "data": {"content": "third"}})
    url2 = f"{hub['base']}/api/sessions/{sid}/events?since=2&token=t"
    with urllib.request.urlopen(url2, timeout=10) as resp:
        evt3 = _read_sse_event(resp)
        assert evt3["seq"] == 3 and evt3["data"]["content"] == "third"


def test_stats_endpoint(hub, tmp_path, monkeypatch):
    ctf = tmp_path / "ctf"
    d = ctf / "runs" / "r1"
    d.mkdir(parents=True)
    (d / "summary.json").write_text(json.dumps({
        "ok": True, "reason": "success", "steps": 2, "cost": 0.5,
        "model": "m1", "challenge": "c1",
    }), encoding="utf-8")
    monkeypatch.setattr(runs, "CTF_DIR", ctf)
    code, body = call(hub["base"], "GET", "/api/stats", token="t")
    assert code == 200
    assert body["runs"] == 1 and body["ok_rate"] == 1.0
    assert body["total_cost"] == 0.5
    assert body["by_model"]["m1"]["runs"] == 1
    assert body["by_challenge"]["c1"]["ok"] == 1
