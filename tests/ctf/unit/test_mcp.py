"""MCP：协议握手、工具列表、调用、错误处理、注册表桥接。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from cici.mcp import McpHub, McpServer, McpServerConfig, load_config

SERVER = Path(__file__).parent / "fixtures" / "echo_mcp_server.py"


def cfg(name: str = "echo") -> McpServerConfig:
    return McpServerConfig(name=name, command=sys.executable, args=[str(SERVER)])


class TestServer(unittest.TestCase):
    def setUp(self):
        self.srv = McpServer(cfg())
        self.srv.start()

    def tearDown(self):
        self.srv.close()

    def test_handshake_and_tools(self):
        self.assertEqual(self.srv.server_info.get("name"), "echo-server")
        names = [t.name for t in self.srv.tools]
        self.assertEqual(names, ["echo", "add"])

    def test_tool_full_name(self):
        t = next(t for t in self.srv.tools if t.name == "echo")
        self.assertEqual(t.full_name, "mcp__echo__echo")

    def test_call_echo(self):
        self.assertEqual(self.srv.call("echo", {"text": "你好"}), "你好")

    def test_call_add(self):
        self.assertEqual(self.srv.call("add", {"a": 1, "b": 2}), "3")

    def test_call_error_flagged(self):
        out = self.srv.call("add", {"a": "x", "b": 1})
        self.assertIn("MCP 返回错误", out)

    def test_unknown_tool(self):
        out = self.srv.call("nope", {})
        self.assertIn("未知工具", out)

    def test_close_stops_process(self):
        self.srv.close()
        self.assertFalse(self.srv.alive())


class TestHub(unittest.TestCase):
    def test_tools_and_handler(self):
        hub = McpHub([cfg()])
        try:
            self.assertTrue(hub)
            names = [t.full_name for t in hub.tools()]
            self.assertIn("mcp__echo__echo", names)

            t = next(t for t in hub.tools() if t.name == "echo")
            handler = hub.handler_for(t)
            self.assertIn("hi", handler({"text": "hi"}))
        finally:
            hub.close_all()

    def test_bad_command_is_reported(self):
        bad = McpServerConfig(name="bad", command="definitely-not-a-command-xyz")
        hub = McpHub([bad])
        try:
            self.assertFalse(hub)
            self.assertTrue(hub.errors)
            self.assertIn("起不来", hub.errors[0])
        finally:
            hub.close_all()

    def test_disabled_server_skipped(self):
        c = cfg()
        c.enabled = False
        hub = McpHub([c])
        try:
            self.assertEqual(hub.servers, [])
            self.assertEqual(hub.tools(), [])
        finally:
            hub.close_all()


class TestRegistryBridge(unittest.TestCase):
    def test_tools_mounted(self):
        from cici.tools import build
        hub = McpHub([cfg()])
        try:
            with tempfile.TemporaryDirectory() as td:
                specs, dispatch = build(td, Path(td) / "art", mcp=hub)
                names = [s["function"]["name"] for s in specs]
                self.assertIn("mcp__echo__echo", names)
                self.assertIn("mcp__echo__add", names)
                out = dispatch("mcp__echo__add", {"a": 2, "b": 40})
                self.assertIn("42", out)
        finally:
            hub.close_all()

    def test_no_mcp_no_tools(self):
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            specs, _ = build(td, Path(td) / "art")
            names = [s["function"]["name"] for s in specs]
            self.assertFalse(any(n.startswith("mcp__") for n in names))


class TestConfig(unittest.TestCase):
    def test_missing_file_is_empty(self):
        self.assertEqual(load_config(None), [])
        self.assertEqual(load_config("/nope/mcp.yaml"), [])

    def test_reads_yaml(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mcp_servers.yaml"
            p.write_text(
                "servers:\n"
                "  - name: echo\n"
                f"    command: {sys.executable}\n"
                f"    args: ['{SERVER}']\n"
                "  - name: disabled-one\n"
                "    command: x\n"
                "    enabled: false\n"
                "  - name: ''\n"          # 缺名字，应被丢掉
                "    command: y\n",
                encoding="utf-8",
            )
            cfgs = load_config(p)
        # 注意：YAML 1.1 把裸 off 当布尔 false，所以这里用别的名字
        self.assertEqual([c.name for c in cfgs], ["echo", "disabled-one"])
        self.assertTrue(cfgs[0].enabled)
        self.assertFalse(cfgs[1].enabled)

    def test_load_config_json_and_yaml(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data = {"servers": [
                {"name": "echo", "command": sys.executable,
                 "args": [str(SERVER)], "enabled": True},
                {"name": "off", "command": "x", "enabled": False},
            ]}
            p_json = base / "mcp_servers.json"
            p_json.write_text(json.dumps(data), encoding="utf-8")
            p_yaml = base / "mcp_servers.yaml"
            p_yaml.write_text(
                "servers:\n"
                "  - name: echo\n"
                f"    command: {json.dumps(sys.executable)}\n"
                f"    args: [{json.dumps(str(SERVER))}]\n"
                "    enabled: true\n"
                "  - name: \"off\"\n"
                "    command: x\n"
                "    enabled: false\n",
                encoding="utf-8",
            )
            cj = load_config(p_json)
            cy = load_config(p_yaml)
            for cfgs in (cj, cy):
                self.assertEqual([c.name for c in cfgs], ["echo", "off"])
                self.assertTrue(cfgs[0].enabled)
                self.assertFalse(cfgs[1].enabled)
            hub = McpHub(cj)
            try:
                self.assertEqual([s.cfg.name for s in hub.servers], ["echo"])
            finally:
                hub.close_all()


if __name__ == "__main__":
    unittest.main()
