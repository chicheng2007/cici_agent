from __future__ import annotations

import json
import os
import time

from cici_hub import discover, runs


def _mk_ctf(root, tag, *, summary=None, age=0):
    d = root / "ctf" / "runs" / tag
    d.mkdir(parents=True)
    (d / "transcript.jsonl").write_text(
        json.dumps({"v": 1, "model": "m-x", "kind": "message"}) + "\n", encoding="utf-8")
    if summary is not None:
        (d / "summary.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    ts = time.time() - age
    os.utime(d, (ts, ts))
    return d


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "CTF_DIR", tmp_path / "ctf")
    monkeypatch.setattr(runs, "LITE_DIR", tmp_path / "cici_lite")
    monkeypatch.setattr(runs, "SANDBOX_DIR", tmp_path / "cici_sandbox")
    return tmp_path


def test_discover_lists_external_ctf_and_lite(tmp_path, monkeypatch):
    root = _setup(tmp_path, monkeypatch)
    _mk_ctf(root, "chat-1", summary={"ok": True, "reason": "success", "steps": 5,
                                     "cost": 0.2, "model": "m1", "challenge": "misc1"}, age=60)
    _mk_ctf(root, "chat-live", summary=None, age=5)        # 最近还在写、没 summary → running
    lite = root / "cici_lite" / "runs"
    lite.mkdir(parents=True)
    lp = lite / "lite-1.jsonl"
    lp.write_text(json.dumps({"model": "m2"}) + "\n", encoding="utf-8")
    old = time.time() - 3600
    os.utime(lp, (old, old))

    rows = discover.discover()
    by_id = {r["id"]: r for r in rows}
    assert "ext:ctf:chat-1" in by_id and "ext:ctf:chat-live" in by_id
    assert "ext:lite:lite-1" in by_id
    done = by_id["ext:ctf:chat-1"]
    assert done["external"] is True and done["state"] == "done"
    assert done["ok"] is True and done["steps"] == 5 and done["cost"] == 0.2
    assert done["challenge"] == "misc1" and done["model"] == "m1"
    assert "transcript.jsonl" in done["files"]
    assert by_id["ext:ctf:chat-live"]["state"] == "running"
    assert by_id["ext:lite:lite-1"]["state"] == "idle"
    # 按更新时间倒序
    assert rows[0]["id"] == "ext:ctf:chat-live"


def test_discover_skips_known_tags_and_parses_ids(tmp_path, monkeypatch):
    root = _setup(tmp_path, monkeypatch)
    _mk_ctf(root, "hub-1", summary={"ok": False, "reason": "budget", "steps": 1, "cost": 0.0})
    _mk_ctf(root, "chat-2", summary={"ok": True, "reason": "success", "steps": 2, "cost": 0.1})
    rows = discover.discover(known_tags={"hub-1"})
    assert [r["tag"] for r in rows] == ["chat-2"]
    assert discover.find("ctf", "chat-2", known_tags={"hub-1"})["tag"] == "chat-2"
    assert discover.find("ctf", "hub-1", known_tags={"hub-1"}) is None
    assert discover.parse_external_id("ext:ctf:chat-2") == ("ctf", "chat-2")
    assert discover.parse_external_id("ext:lite:lite-1") == ("lite", "lite-1")
    for bad in ("s1234", "ext:", "ext:ctf", "ext:ctf:", "hello"):
        assert discover.parse_external_id(bad) is None
    assert discover.discover(limit=1, known_tags={"hub-1"})[0]["tag"] == "chat-2"
