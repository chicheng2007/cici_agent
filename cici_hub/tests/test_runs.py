from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from cici_hub import runs
from cici_hub.registry import Registry
from cici_hub.server import make_server


def _setup_fake(tmp_path, monkeypatch):
    ctf = tmp_path / "ctf"
    lite = tmp_path / "cici_lite"
    sandbox = tmp_path / "cici_sandbox"
    (ctf / "runs" / "tag1").mkdir(parents=True)
    (ctf / "runs" / "tag1" / "summary.json").write_text(json.dumps({
        "run": "tag1", "model": "deepseek-flash", "challenge": "crypto1",
        "ok": True, "reason": "success", "steps": 3, "cost": 0.0123,
    }), encoding="utf-8")
    (ctf / "runs" / "tag1" / "transcript.jsonl").write_text(
        '{"model":"deepseek-flash"}\n', encoding="utf-8")
    (ctf / "runs" / "tag1" / "multi-x.json").write_text('{"winner":null}', encoding="utf-8")
    (ctf / "runs" / "tag1" / "team-x.json").write_text('{"members":[]}', encoding="utf-8")
    (ctf / "runs" / "tag1" / "secret.txt").write_text("nope", encoding="utf-8")

    (ctf / "runs" / "tag2").mkdir(parents=True)
    (ctf / "runs" / "tag2" / "transcript.jsonl").write_text(
        '{"model":"qwen4-max","seq":1}\n', encoding="utf-8")

    (lite / "runs").mkdir(parents=True)
    (lite / "runs" / "a.jsonl").write_text(
        '{"v":1,"run_id":"r1","model":"lite-m","seq":1,"kind":"message","data":{}}\n',
        encoding="utf-8")

    (sandbox / "output" / "abc").mkdir(parents=True)
    (sandbox / "output" / "abc" / "x.txt").write_text("hello", encoding="utf-8")
    (sandbox / "output" / "abc" / "sub").mkdir()
    (sandbox / "output" / "abc" / "sub" / "y.txt").write_text("world", encoding="utf-8")

    monkeypatch.setattr(runs, "CTF_DIR", ctf)
    monkeypatch.setattr(runs, "LITE_DIR", lite)
    monkeypatch.setattr(runs, "SANDBOX_DIR", sandbox)
    return ctf, lite, sandbox


def test_list_runs_fields_and_files(tmp_path, monkeypatch):
    _setup_fake(tmp_path, monkeypatch)
    all_rows = runs.list_runs()
    kinds = {r["kind"] for r in all_rows}
    assert kinds == {"ctf", "lite", "sandbox"}

    ctf_rows = {r["tag"]: r for r in runs.list_runs("ctf")}
    r1 = ctf_rows["tag1"]
    assert r1["ok"] is True and r1["reason"] == "success"
    assert r1["steps"] == 3 and r1["cost"] == 0.0123
    assert r1["model"] == "deepseek-flash" and r1["challenge"] == "crypto1"
    assert set(r1["files"]) == {"summary.json", "transcript.jsonl",
                                "multi-x.json", "team-x.json"}
    r2 = ctf_rows["tag2"]
    assert r2["model"] == "qwen4-max" and r2["ok"] is None

    lite_rows = runs.list_runs("lite")
    assert lite_rows[0]["tag"] == "a" and lite_rows[0]["model"] == "lite-m"
    assert lite_rows[0]["files"] == ["a.jsonl"]

    sb = runs.list_runs("sandbox")
    assert sb[0]["tag"] == "abc"
    assert set(sb[0]["files"]) == {"x.txt", "sub/y.txt"}

    assert runs.read_file("ctf", "tag1", "summary.json").strip().startswith("{")
    assert runs.read_file("lite", "a", "a.jsonl").strip().startswith("{")
    assert runs.read_file("sandbox", "abc", "sub/y.txt") == "world"


def test_read_file_whitelist_and_traversal(tmp_path, monkeypatch):
    _setup_fake(tmp_path, monkeypatch)
    with pytest.raises(FileNotFoundError):
        runs.read_file("ctf", "tag1", "secret.txt")
    with pytest.raises((FileNotFoundError, ValueError)):
        runs.read_file("ctf", "tag1", "../tag2/transcript.jsonl")
    with pytest.raises(ValueError):
        runs.read_file("ctf", "..", "summary.json")
    with pytest.raises(FileNotFoundError):
        runs.read_file("sandbox", "abc", "../abc/x.txt")
    assert runs.stats()["runs"] >= 1


def _get(url, token=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def test_api_runs_endpoints_and_traversal_404(tmp_path, monkeypatch):
    _setup_fake(tmp_path, monkeypatch)
    reg = Registry(state_path=None)
    srv = make_server("127.0.0.1", 0, token="t", registry=reg,
                      adapter_factory=lambda *a, **k: None)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        code, body = _get(base + "/api/runs?kind=ctf", "t")
        assert code == 200 and "tag1" in body
        code, body = _get(base + "/api/runs/ctf/tag1/files", "t")
        assert code == 200 and "summary.json" in json.loads(body)
        assert "secret.txt" not in json.loads(body)
        code, body = _get(base + "/api/runs/ctf/tag1/file?name=summary.json", "t")
        assert code == 200 and "crypto1" in body
        code, _ = _get(base + "/api/runs/ctf/tag1/file?name=../tag2/transcript.jsonl", "t")
        assert code == 404
        code, _ = _get(base + "/api/runs/ctf/tag1/file?name=/etc/passwd", "t")
        assert code == 404
        code, body = _get(base + "/api/stats", "t")
        assert code == 200 and '"runs": 1' in body
    finally:
        srv.shutdown()
        srv.server_close()
