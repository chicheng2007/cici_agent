from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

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
        return 7373

    def user(self, text):
        self.lines.append({"type": "user", "text": text})

    def cancel(self):
        self.lines.append({"type": "cancel"})

    def exit(self):
        self.lines.append({"type": "exit"})
        self._exited.set()

    def poll(self):
        return 0 if self._exited.is_set() else None

    def kill(self):
        self._exited.set()


def _hub(tmp_path):
    reg = Registry(state_path=None)

    def factory(kind, sess, *, registry, options):
        return FakeAdapter(sess, registry, options)

    srv = make_server("127.0.0.1", 0, token="t", registry=reg, adapter_factory=factory,
                      jobs_dir=tmp_path / "jobs", start_background=True)
    srv.jobs.poll_interval = 0.05
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    return srv, reg, f"http://127.0.0.1:{srv.server_address[1]}"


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


def _wait(fn, timeout=6.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = fn()
        if val:
            return val
        time.sleep(0.03)
    raise AssertionError("timeout")


def _close(srv):
    srv.stop_background()
    srv.shutdown()
    srv.server_close()


def test_jobs_api_end_to_end(tmp_path):
    srv, reg, base = _hub(tmp_path)
    try:
        code, job = _call(base, "POST", "/api/jobs", {
            "parallel": 1, "model": "m1",
            "items": [{"challenge": "misc1"}, {"challenge": "misc2"}]})
        assert code == 201 and job["id"].startswith("j") and job["state"] == "queued"
        jid = job["id"]
        # 起第一个会话
        sess = _wait(lambda: next((s for s in reg.list() if s.tag == f"{jid}-misc1"), None))
        # 它收到 --task（options 里）
        assert sess.proc.options["task"].startswith("解这道题：misc1")
        reg.publish(sess, {"kind": "finished", "data": {
            "reason": "answer", "answer": "flag{one}", "steps": 2, "cost": 0.01}})
        # 第二项接着起
        sess2 = _wait(lambda: next((s for s in reg.list() if s.tag == f"{jid}-misc2"), None))
        reg.publish(sess2, {"kind": "finished", "data": {
            "reason": "answer", "answer": "flag{two}", "steps": 3, "cost": 0.02}})
        done = _wait(lambda: (lambda j: j if j.get("state") == "done" else None)(
            _call(base, "GET", f"/api/jobs/{jid}")[1]))
        assert done["counts"]["done"] == 2
        assert [it["result"]["answer"] for it in done["items"]] == ["flag{one}", "flag{two}"]
        code, lst = _call(base, "GET", "/api/jobs")
        assert code == 200 and lst[0]["id"] == jid and lst[0]["state"] == "done"

        # 已结束 → 可删
        code, res = _call(base, "DELETE", f"/api/jobs/{jid}")
        assert code == 200 and res["ok"] is True
        code, _ = _call(base, "GET", f"/api/jobs/{jid}")
        assert code == 404
    finally:
        _close(srv)


def test_jobs_api_cancel_and_validation(tmp_path):
    srv, reg, base = _hub(tmp_path)
    try:
        code, err = _call(base, "POST", "/api/jobs", {"items": []})
        assert code == 400
        code, job = _call(base, "POST", "/api/jobs", {
            "parallel": 1, "items": [{"challenge": "a"}, {"challenge": "b"}]})
        jid = job["id"]
        _wait(lambda: any(s.tag == f"{jid}-a" for s in reg.list()))
        code, res = _call(base, "POST", f"/api/jobs/{jid}/cancel", {})
        assert code == 200 and res["state"] == "cancelled"
        assert [it["status"] for it in res["items"]] == ["cancelled", "cancelled"]
        code, _ = _call(base, "DELETE", f"/api/jobs/{jid}")
        assert code == 200
        code, _ = _call(base, "POST", "/api/jobs/nope/cancel", {})
        assert code == 404
        # 会话 SSE 帧是桥 JSON 行 + seq（v0.2 不变），jobs 事件流也能读
        code, job2 = _call(base, "POST", "/api/jobs", {
            "parallel": 1, "items": [{"challenge": "c"}]})
        assert code == 201
        with urllib.request.urlopen(
                f"{base}/api/jobs/{job2['id']}/events?since=0&token=t", timeout=5) as resp:
            line = resp.readline().decode("utf-8", "replace").strip()
            while line and not line.startswith("data:"):
                line = resp.readline().decode("utf-8", "replace").strip()
            evt = json.loads(line[5:].strip())
            assert evt["event"] == "job" and evt["id"] == job2["id"]
    finally:
        _close(srv)


def test_stats_v2_across_kinds(tmp_path, monkeypatch):
    ctf = tmp_path / "ctf"
    lite = tmp_path / "cici_lite"
    sandbox = tmp_path / "cici_sandbox"
    d = ctf / "runs" / "r1"
    d.mkdir(parents=True)
    (d / "summary.json").write_text(json.dumps({
        "ok": True, "reason": "success", "steps": 4, "cost": 0.25,
        "model": "m1", "challenge": "misc1"}), encoding="utf-8")
    (lite / "runs").mkdir(parents=True)
    (lite / "runs" / "lite-1.jsonl").write_text(
        json.dumps({"model": "m2"}) + "\n", encoding="utf-8")
    (sandbox / "output" / "run-1").mkdir(parents=True)
    (sandbox / "output" / "run-1" / "out.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(runs, "CTF_DIR", ctf)
    monkeypatch.setattr(runs, "LITE_DIR", lite)
    monkeypatch.setattr(runs, "SANDBOX_DIR", sandbox)

    st = runs.stats()
    assert st["runs"] == 1 and st["ok"] == 1 and st["ok_rate"] == 1.0
    assert st["total_cost"] == 0.25 and st["steps_total"] == 4
    assert st["runs_total"] == 3
    assert set(st["by_kind"]) == {"ctf", "lite", "sandbox"}
    assert st["by_kind"]["ctf"]["ok"] == 1 and st["by_kind"]["lite"]["runs"] == 1
    assert st["by_model"]["m1"]["runs"] == 1 and st["by_model"]["m2"]["runs"] == 1
    assert st["by_challenge"]["misc1"]["cost"] == 0.25
    assert len(st["by_day"]) == 1
    st_lite = runs.stats(kind="lite", by="model")
    assert st_lite["runs_total"] == 1 and st_lite["runs"] == 0 and st_lite["by"] == "model"
    try:
        runs.stats(kind="nope")
        raise AssertionError("应该拒绝未知 kind")
    except ValueError:
        pass


def test_external_sessions_in_api(tmp_path, monkeypatch):
    import os
    ctf = tmp_path / "ctf"
    d = ctf / "runs" / "chat-9"
    d.mkdir(parents=True)
    (d / "transcript.jsonl").write_text(
        json.dumps({"model": "m-ext", "kind": "message"}) + "\n", encoding="utf-8")
    (d / "summary.json").write_text(json.dumps({
        "ok": True, "reason": "success", "steps": 4, "cost": 0.1,
        "model": "m-ext", "challenge": "misc1"}), encoding="utf-8")
    old = os.path.getmtime(d) - 300
    os.utime(d, (old, old))
    lite = tmp_path / "cici_lite"
    (lite / "runs").mkdir(parents=True)
    (lite / "runs" / "lite-9.jsonl").write_text(json.dumps({"model": "m-l"}) + "\n",
                                               encoding="utf-8")
    monkeypatch.setattr(runs, "CTF_DIR", ctf)
    monkeypatch.setattr(runs, "LITE_DIR", lite)
    monkeypatch.setattr(runs, "SANDBOX_DIR", tmp_path / "cici_sandbox")

    srv, reg, base = _hub(tmp_path)
    try:
        reg.create(kind="ctf", tag="hub-x", workspace=".", model="m")   # hub 自己起的，不算外部
        code, items = _call(base, "GET", "/api/sessions?external=1")
        assert code == 200
        ids = [i["id"] for i in items]
        assert ids and any(i.startswith("ext:ctf:") for i in ids)
        assert any(i == "ext:lite:lite-9" for i in ids)
        assert not any(":hub-x" in i for i in ids)
        ext = next(i for i in items if i["id"].startswith("ext:ctf:"))
        assert ext["external"] is True and ext["ok"] is True and ext["steps"] == 4
        code, row = _call(base, "GET", f"/api/external/ctf/{ext['tag']}")
        assert code == 200 and row["tag"] == ext["tag"] and row["external"] is True
        code, _ = _call(base, "GET", "/api/external/ctf/nope")
        assert code == 404
        code, _ = _call(base, "GET", "/api/external/bogus/x")
        assert code == 400
        # 默认不带 external（旧客户端兼容）
        code, plain = _call(base, "GET", "/api/sessions")
        assert code == 200 and all(not i.get("external") for i in plain)
    finally:
        _close(srv)


def test_shutdown_endpoint_stops_daemon(tmp_path):
    srv, reg, base = _hub(tmp_path)
    stopped = threading.Event()
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    try:
        code, res = _call(base, "POST", "/api/shutdown", {})
        assert code == 200 and res.get("stopping") is True
        deadline = time.time() + 5
        while time.time() < deadline and t.is_alive():
            time.sleep(0.05)
        assert not t.is_alive(), "serve_forever 应该已退出"
        stopped.set()
    finally:
        srv.stop_background()
        try:
            srv.server_close()
        except OSError:
            pass
    assert stopped.is_set()
