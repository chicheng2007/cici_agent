"""protocol 规范化与编解码单测（纯函数，无 UI 依赖）。"""
from __future__ import annotations

import json

from agentui import protocol


def test_normalize_basic():
    evt = protocol.normalize_line('{"kind": "assistant", "data": {"text": "hi"}}')
    assert evt == {"kind": "assistant", "data": {"text": "hi"}}


def test_alias_kind_keys():
    assert protocol.normalize_line('{"type": "message", "text": "hi"}')["kind"] == "assistant"
    assert protocol.normalize_line('{"event": "delta", "text": "x"}')["kind"] == "assistant"
    assert protocol.normalize_line('{"type": "tool_call", "name": "ls"}')["kind"] == "tool"
    assert protocol.normalize_line('{"type": "finished"}')["kind"] == "done"
    assert protocol.normalize_line('{"type": "fatal", "text": "boom"}')["kind"] == "error"


def test_sibling_payload():
    evt = protocol.normalize_line('{"kind": "tool", "name": "ls", "brief": "-la"}')
    assert evt["kind"] == "tool"
    assert evt["data"]["name"] == "ls"


def test_unknown_kind_downgrades_to_log():
    evt = protocol.normalize_line('{"kind": "warp_speed", "data": {}}')
    assert evt["kind"] == "log"


def test_bad_json_downgrades_to_log():
    evt = protocol.normalize_line("not json at all")
    assert evt["kind"] == "log"
    assert "not json" in evt["data"]["text"]


def test_non_dict_downgrades_to_log():
    assert protocol.normalize_line("[1, 2, 3]")["kind"] == "log"


def test_blank_line_is_none():
    assert protocol.normalize_line("   ") is None
    assert protocol.normalize_line("") is None


def test_encode_roundtrip():
    assert json.loads(protocol.encode_user("你好")) == {"type": "user", "text": "你好"}
    assert json.loads(protocol.encode_cancel()) == {"type": "cancel"}
    assert json.loads(protocol.encode_shutdown()) == {"type": "shutdown"}


def test_encode_budget():
    assert json.loads(protocol.encode_budget(steps=60)) == {"type": "budget", "steps": 60}
    assert json.loads(protocol.encode_budget(steps=0)) == {"type": "budget", "steps": 0}
    assert json.loads(protocol.encode_budget(steps=10, cost=0.5, seconds=120)) == {
        "type": "budget", "steps": 10, "cost": 0.5, "seconds": 120}
    assert json.loads(protocol.encode_budget()) == {"type": "budget"}


def test_encode_multi():
    assert json.loads(protocol.encode_multi(3)) == {"type": "multi", "n": 3}
    assert protocol.encode_multi(3) == '{"type": "multi", "n": 3}\n'


def test_ready_passes_engine_fields():
    evt = protocol.normalize_line(
        '{"kind":"ready","data":{"label":"x","engine":"cici","engine_version":"0.39.0"}}')
    assert evt["kind"] == "ready"
    assert evt["data"]["engine"] == "cici"
    assert evt["data"]["engine_version"] == "0.39.0"
    evt2 = protocol.normalize_line('{"type":"ready","engine":"cici","engine_version":"1"}')
    assert evt2["data"]["engine"] == "cici"
    assert evt2["data"]["engine_version"] == "1"


def test_encode_setting_tools_and_tools_kind():
    assert protocol.encode_setting("self_tools", True) == '{"type": "setting", "key": "self_tools", "on": true}\n'
    assert json.loads(protocol.encode_setting("self_tools", False)) == {
        "type": "setting", "key": "self_tools", "on": False}
    assert protocol.encode_tools(["py", "disasm"]) == '{"type": "tools", "list": ["py", "disasm"]}\n'
    assert json.loads(protocol.encode_tools(["py", "disasm"])) == {
        "type": "tools", "list": ["py", "disasm"]}
    assert protocol.TOOLS in protocol.KINDS
    evt = protocol.normalize_line('{"kind":"tools","data":{"tools":["py","disasm"]}}')
    assert evt == {"kind": "tools", "data": {"tools": ["py", "disasm"]}}


def test_encode_model():
    assert protocol.encode_model("qwen4-max") == '{"type": "model", "name": "qwen4-max"}\n'
    assert json.loads(protocol.encode_model("deepseek-flash")) == {
        "type": "model", "name": "deepseek-flash"}


def test_encode_mcp():
    assert protocol.encode_mcp() == '{"type": "mcp"}\n'
    assert json.loads(protocol.encode_mcp()) == {"type": "mcp"}


def test_encode_ctf():
    assert protocol.encode_ctf(True) == '{"type": "ctf", "on": true}\n'
    assert protocol.encode_ctf(False) == '{"type": "ctf", "on": false}\n'
    assert json.loads(protocol.encode_ctf(True)) == {"type": "ctf", "on": True}


def test_encode_team():
    assert protocol.encode_team("recon", "x") == (
        '{"type": "team", "action": "spawn", "role": "recon", "task": "x"}\n')
    assert json.loads(protocol.encode_team("recon", "x")) == {
        "type": "team", "action": "spawn", "role": "recon", "task": "x"}
    assert json.loads(protocol.encode_team(action="status"))["action"] == "status"
    assert json.loads(protocol.encode_team(action="off"))["action"] == "off"


def test_encode_team_mode_actions():
    for action in ("on", "off", "cancel"):
        data = json.loads(protocol.encode_team(action=action))
        assert data["type"] == "team" and data["action"] == action


def test_encode_resume():
    assert json.loads(protocol.encode_resume("t1")) == {"type": "resume", "tag": "t1"}
    assert protocol.encode_resume("t1") == '{"type": "resume", "tag": "t1"}\n'


def test_user_input_kind():
    assert protocol.USER_INPUT == "user_input"
    assert protocol.USER_INPUT in protocol.KINDS
    evt = protocol.normalize_line('{"kind":"user_input","data":{"text":"x"}}')
    assert evt["kind"] == "user_input"
    assert evt["data"]["text"] == "x"
    assert "user_input" in protocol.protocol_document()


def test_protocol_document():
    doc = protocol.protocol_document()
    assert "ready" in doc and "assistant" in doc and "cancel" in doc
