from __future__ import annotations

import time

from cici_hub.adapters.lite import LiteAdapter
from cici_hub.registry import Registry

FAKE_LITE_MAIN = r'''
import json, sys

def emit(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)

emit({"kind": "ready", "data": {"engine": "cici_lite", "engine_version": "test",
                                 "model": "fake-lite", "workspace": ".", "transcript": None}})
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    t = msg.get("type")
    if t == "user":
        emit({"kind": "assistant", "data": {"content": "echo:" + msg.get("text", ""), "step": 1}})
        emit({"kind": "finished", "data": {"reason": "answer", "answer": "echo",
                                            "steps": 1, "cost": 0.001, "usage": {}}})
    elif t == "exit":
        break
'''


def _wait(pred, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    raise AssertionError("timeout")


def test_lite_adapter_drives_jsonl_subprocess(tmp_path):
    pkg = tmp_path / "cici_lite"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__main__.py").write_text(FAKE_LITE_MAIN, encoding="utf-8")

    reg = Registry(state_path=None)
    sess = reg.create(kind="lite", tag="lite-t1", workspace=".", model="fake-lite")
    adapter = LiteAdapter(sess, registry=reg, model="fake-lite", workspace=str(tmp_path),
                          tag="lite-t1", root=tmp_path)
    assert "--jsonl" in adapter.argv
    assert adapter.transcript == str(tmp_path / "cici_lite" / "runs" / "lite-t1.jsonl")

    _wait(lambda: any(obj.get("kind") == "ready" for _s, obj in sess.events))
    adapter.user("你好")
    _wait(lambda: any(obj.get("kind") == "finished" for _s, obj in sess.events))
    assert any(obj.get("kind") == "assistant"
               and obj.get("data", {}).get("content") == "echo:你好"
               for _s, obj in sess.events)
    assert sess.state == "idle"
    assert sess.steps == 1 and sess.cost == 0.001

    adapter.exit()
    _wait(lambda: sess.state == "dead")
    assert any(obj.get("kind") == "done"
               and obj.get("data", {}).get("reason") == "process-exit"
               for _s, obj in sess.events)


def test_lite_adapter_budget_line(tmp_path):
    pkg = tmp_path / "cici_lite"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__main__.py").write_text(FAKE_LITE_MAIN, encoding="utf-8")
    reg = Registry(state_path=None)
    sess = reg.create(kind="lite", tag="lite-t2", workspace=".", model="fake-lite")
    adapter = LiteAdapter(sess, registry=reg, model="fake-lite", workspace=str(tmp_path),
                          tag="lite-t2", root=tmp_path)
    adapter.budget(steps=7, cost=1.5)
    adapter.cancel()
    adapter.exit()
    _wait(lambda: sess.state == "dead")
