"""适配器单测：demo 回显 + 通用子进程协议适配。"""
from __future__ import annotations

import io
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from agentui import protocol
from agentui.adapters import CiciBridgeBackend, DemoBackend, SubprocessJsonlBackend
from agentui.adapters.cici_bridge import translate_line

ECHO_SRC = """
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except Exception:
        continue
    t = msg.get("type")
    if t == "user":
        print(json.dumps({"kind": "assistant", "data": {"text": "pong:" + str(msg.get("text", ""))}}), flush=True)
        print(json.dumps({"kind": "done", "data": {"reason": "done"}}), flush=True)
    elif t == "cancel":
        print(json.dumps({"kind": "done", "data": {"reason": "cancelled"}}), flush=True)
    elif t == "shutdown":
        break
"""


def _wait(events, pred, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        for evt in events:
            if pred(evt):
                return evt
        time.sleep(0.02)
    raise AssertionError(f"timeout waiting for event, got: {events}")


def test_demo_backend_streams_and_completes():
    backend = DemoBackend(delay=0.001)
    events = []
    backend.start(events.append)
    backend.send("hello")
    done = _wait(events, lambda e: e["kind"] == protocol.DONE and e["data"].get("reason") == "done")
    chunks = "".join(e["data"]["text"] for e in events if e["kind"] == protocol.ASSISTANT)
    assert "回显" in chunks and "hello" in chunks
    assert any(e["kind"] == protocol.TOOL for e in events)
    backend.shutdown()


def test_subprocess_backend_roundtrip(tmp_path):
    script = tmp_path / "echo_backend.py"
    script.write_text(ECHO_SRC, encoding="utf-8")
    backend = SubprocessJsonlBackend([sys.executable, str(script)])
    events = []
    backend.start(events.append)
    backend.send("ping")
    _wait(events, lambda e: e["kind"] == protocol.DONE and e["data"].get("reason") == "done")
    assert any(e["kind"] == protocol.ASSISTANT and e["data"]["text"] == "pong:ping" for e in events)

    backend.cancel()
    _wait(events, lambda e: e["kind"] == protocol.DONE and e["data"].get("reason") == "cancelled")

    backend.shutdown()
    time.sleep(0.2)
    assert backend._proc is None or backend._proc.poll() is not None


def test_subprocess_backend_send_after_exit_is_error(tmp_path):
    script = tmp_path / "tiny.py"
    script.write_text("import sys; sys.exit(0)\n", encoding="utf-8")
    backend = SubprocessJsonlBackend([sys.executable, str(script)])
    events = []
    backend.start(events.append)
    _wait(events, lambda e: e["kind"] == protocol.DONE and e["data"].get("reason") == "process-exit")
    backend.send("late")
    assert any(e["kind"] == protocol.ERROR for e in events)
    backend.shutdown()  # 不应抛异常


# ---------- cici bridge 适配器 ----------

def test_cici_translate_assistant_content_to_text():
    evt = translate_line('{"kind":"assistant","step":1,"data":{"content":"hello","tool_calls":[]}}')
    assert evt == {"kind": "assistant", "data": {"text": "hello"}}
    assert translate_line('{"kind":"assistant","step":1,"data":{"content":null}}') is None


def test_cici_translate_tool_start_arguments_to_brief():
    evt = translate_line(
        '{"kind":"tool_start","step":1,"data":{"name":"exec","arguments":{"command":"ls -la"}}}'
    )
    assert evt["kind"] == "tool"
    assert evt["data"]["name"] == "exec"
    assert "ls -la" in evt["data"]["brief"]


def test_cici_translate_fatal_error_to_text():
    evt = translate_line('{"kind":"fatal","step":0,"data":{"error":"缺 key"}}')
    assert evt == {"kind": "error", "data": {"text": "缺 key"}}


def test_cici_translate_awaiting_input_is_ask_without_duplicate_text():
    evt = translate_line('{"kind":"awaiting_input","step":1,"data":{"text":"hello"}}')
    assert evt == {"kind": "ask", "data": {"text": ""}}
    evt = translate_line(json.dumps({"kind": "awaiting_input", "step": 1, "data": {
        "text": "hello", "usage": {"prompt_tokens": 1200, "completion_tokens": 350}}}))
    assert evt == {"kind": "ask", "data": {
        "text": "", "usage": {"prompt_tokens": 1200, "completion_tokens": 350}}}
    done = translate_line(json.dumps({"kind": "done", "step": 1, "data": {
        "reason": "answer", "usage": {"prompt_tokens": 10, "completion_tokens": 5}}}))
    assert done["data"]["usage"] == {"prompt_tokens": 10, "completion_tokens": 5}


def test_cici_translate_drops_summary_and_echo():
    assert translate_line('{"kind":"finished","data":{"reason":"answer"}}') is None
    assert translate_line('{"kind":"user_input","step":2,"data":{"text":"hi"}}') is None
    done = translate_line('{"kind":"done","step":1,"data":{"reason":"done"}}')
    assert done["kind"] == "done"

    ready = translate_line(
        '{"kind":"ready","run":"r","workspace":"/w","model":"deepseek-flash"}'
    )
    assert ready["data"]["label"] == "cici · deepseek-flash"


def test_cici_translate_keeps_speaker_for_team():
    out = translate_line(json.dumps({"kind": "assistant", "data": {
        "text": "结论", "speaker": "verify#0"}}))
    assert out == {"kind": "assistant", "data": {"text": "结论", "speaker": "verify#0"}}


def test_cici_translate_main_assistant_has_no_speaker():
    out = translate_line(json.dumps({"kind": "assistant", "step": 2, "data": {
        "content": "主 agent 回答", "tool_calls": [], "synthetic": False}}))
    assert out == {"kind": "assistant", "data": {"text": "主 agent 回答"}}


def test_cici_translate_tool_keeps_speaker():
    out = translate_line(json.dumps({"kind": "tool", "data": {
        "name": "exec", "brief": "", "speaker": "verify#0"}}))
    assert out == {"kind": "tool", "data": {"name": "exec", "brief": "", "speaker": "verify#0"}}


def test_cici_translate_drops_reasoning():
    assert translate_line(json.dumps({"kind": "reasoning", "step": 1, "data": {
        "text": "The user wants..."}})) is None


CICI_BRIDGE_SRC = """
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    t = msg.get("type")
    if t == "user":
        print(json.dumps({"kind": "tool_start", "step": 1,
                          "data": {"name": "exec", "arguments": {"command": "ls"}}}), flush=True)
        print(json.dumps({"kind": "assistant", "step": 1,
                          "data": {"content": "step1"}}), flush=True)
        print(json.dumps({"kind": "assistant", "step": 2,
                          "data": {"content": "answer"}}), flush=True)
        print(json.dumps({"kind": "awaiting_input", "step": 2,
                          "data": {"text": "answer"}}), flush=True)
    elif t == "exit":
        print(json.dumps({"kind": "done", "step": 2,
                          "data": {"reason": "answer"}}), flush=True)
        print(json.dumps({"kind": "finished", "data": {"reason": "answer"}}), flush=True)
        break
    else:
        print(json.dumps({"kind": "fatal", "step": 0,
                          "data": {"error": "unknown:" + str(t)}}), flush=True)
        break
"""


def test_cici_bridge_backend_roundtrip(tmp_path):
    script = tmp_path / "fake_bridge.py"
    script.write_text(CICI_BRIDGE_SRC, encoding="utf-8")
    backend = CiciBridgeBackend([sys.executable, str(script)])
    assert backend.label == "cici"
    events = []
    backend.start(events.append)
    backend.send("hi")
    _wait(events, lambda e: e["kind"] == protocol.ASK)

    assert any(e["kind"] == protocol.TOOL and "ls" in e["data"]["brief"] for e in events)
    # 同一回合的两条完整 assistant 用空行分隔（内核发的不是增量）
    assistant_text = "".join(e["data"]["text"] for e in events if e["kind"] == protocol.ASSISTANT)
    assert assistant_text == "step1\n\nanswer"
    assert not any(e["kind"] == protocol.ERROR for e in events)

    backend.shutdown()
    time.sleep(0.2)
    assert backend._proc is None or backend._proc.poll() is not None
    # shutdown 发的是 {"type":"exit"}（不是通用 shutdown），且 finished 汇总被丢弃
    assert not any(e["kind"] == protocol.ERROR for e in events)
    assert sum(1 for e in events
               if e["kind"] == protocol.DONE and e["data"].get("reason") == "answer") == 1


CICI_CANCEL_SRC = """
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    t = msg.get("type")
    if t == "user":
        print(json.dumps({"kind": "assistant", "step": 1,
                          "data": {"content": "working"}}), flush=True)
    elif t == "cancel":
        print(json.dumps({"kind": "done", "step": 1,
                          "data": {"reason": "interrupted", "cost": 0.0123}}), flush=True)
        print(json.dumps({"kind": "finished", "data": {"reason": "interrupted"}}), flush=True)
        break
"""


def test_cici_bridge_cancel_soft_stops_and_ends_session(tmp_path):
    script = tmp_path / "cancel_bridge.py"
    script.write_text(CICI_CANCEL_SRC, encoding="utf-8")
    backend = CiciBridgeBackend([sys.executable, str(script)])
    events = []
    backend.start(events.append)
    backend.send("go")
    _wait(events, lambda e: e["kind"] == protocol.ASSISTANT)

    backend.cancel()
    _wait(events, lambda e: e["kind"] == protocol.DONE
          and e["data"].get("reason") == "interrupted")
    _wait(events, lambda e: e["kind"] == protocol.STATUS
          and "已请求中断" in e["data"]["text"])
    time.sleep(0.2)
    assert backend._proc is None or backend._proc.poll() is not None


def test_query_mcp_writes_mcp_line():
    for cls in (SubprocessJsonlBackend, CiciBridgeBackend):
        backend = cls([sys.executable, "-c", "pass"])
        sin = io.StringIO()
        backend._proc = SimpleNamespace(poll=lambda: None, stdin=sin)
        backend.query_mcp()
        assert sin.getvalue() == '{"type": "mcp"}\n'
        assert protocol.encode_mcp() == '{"type": "mcp"}\n'


def test_team_commands_write_team_lines():
    backend = SubprocessJsonlBackend([sys.executable, "-c", "pass"])
    sin = io.StringIO()
    backend._proc = SimpleNamespace(poll=lambda: None, stdin=sin)
    backend.team_spawn("recon", "看看附件")
    backend.team_status()
    backend.team_off()
    lines = [json.loads(line) for line in sin.getvalue().splitlines()]
    assert lines[0] == {"type": "team", "action": "spawn",
                        "role": "recon", "task": "看看附件"}
    assert lines[1]["type"] == "team" and lines[1]["action"] == "status"
    assert lines[2]["type"] == "team" and lines[2]["action"] == "off"


def test_team_mode_and_cancel_write_lines():
    backend = SubprocessJsonlBackend([sys.executable, "-c", "pass"])
    sin = io.StringIO()
    backend._proc = SimpleNamespace(poll=lambda: None, stdin=sin)
    backend.team_mode(True)
    backend.team_mode(False)
    backend.team_cancel()
    lines = [json.loads(line) for line in sin.getvalue().splitlines()]
    assert [x["action"] for x in lines] == ["on", "off", "cancel"]
    assert all(x["type"] == "team" for x in lines)


def test_ctf_writes_line():
    backend = SubprocessJsonlBackend([sys.executable, "-c", "pass"])
    sin = io.StringIO()
    backend._proc = SimpleNamespace(poll=lambda: None, stdin=sin)
    backend.set_ctf(True)
    backend.set_ctf(False)
    lines = [json.loads(line) for line in sin.getvalue().splitlines()]
    assert lines == [{"type": "ctf", "on": True}, {"type": "ctf", "on": False}]


def test_default_cwd_points_to_ctf():
    from agentui.__main__ import _default_cwd
    cwd = _default_cwd()
    assert cwd is not None
    p = Path(cwd)
    assert p.is_dir()
    assert (p / "cici").is_dir()
    assert (p / "challenges").is_dir()
