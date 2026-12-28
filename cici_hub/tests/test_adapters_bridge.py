from __future__ import annotations

import json
import time

from cici_hub.adapters.bridge import BridgeAdapter
from cici_hub.registry import Registry

FAKE_CICI_MAIN = r'''
import json, sys

def emit(obj):
    print(json.dumps(obj, ensure_ascii=False), flush=True)

emit({"kind": "ready", "run": "fake", "model": "fake-m"})
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    t = msg.get("type")
    if t == "user":
        emit({"kind": "assistant", "step": 1, "data": {"content": "echo:" + msg.get("text", "")}})
        emit({"kind": "awaiting_input", "step": 1, "data": {"text": "echo"}})
    elif t == "exit":
        emit({"kind": "done", "step": 1, "data": {"reason": "answer"}})
        emit({"kind": "finished", "data": {"reason": "answer", "steps": 1, "cost": 0.001}})
        break
    elif t == "cancel":
        emit({"kind": "done", "data": {"reason": "interrupted"}})
        break
'''


def _wait(pred, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    raise AssertionError("timeout")


def test_bridge_adapter_reads_publishes_and_writes(tmp_path):
    pkg = tmp_path / "cici"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__main__.py").write_text(FAKE_CICI_MAIN, encoding="utf-8")

    reg = Registry(state_path=None)
    sess = reg.create(kind="ctf", tag="t1", workspace=".", model="fake-m")
    adapter = BridgeAdapter(sess, registry=reg, model="fake-m",
                            workspace=str(tmp_path), ctf_dir=tmp_path)
    assert "--tag" in adapter.argv and "t1" in adapter.argv

    _wait(lambda: any(obj.get("kind") == "ready" for _seq, obj in sess.events))
    adapter.user("hi")
    _wait(lambda: any(obj.get("kind") == "awaiting_input" for _seq, obj in sess.events))
    assert any(obj.get("kind") == "assistant"
               and obj.get("data", {}).get("content") == "echo:hi"
               for _seq, obj in sess.events)
    assert sess.state == "idle"

    adapter.exit()
    _wait(lambda: sess.state == "dead")
    objs = [obj for _seq, obj in sess.events]
    assert any(o.get("kind") == "done"
               and o.get("data", {}).get("reason") == "process-exit" for o in objs)
    assert any(o.get("kind") == "finished"
               and o.get("data", {}).get("steps") == 1 for o in objs)
    assert sess.steps == 1 and sess.cost == 0.001
