"""MCP 接入口：bridge / chat 的 --mcp-config、mcp 工具开关与 hub 生命周期。"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cici.cli import bridge as bridge_mod
from cici.cli import chat as chat_mod

sess = bridge_mod.session
SERVER = Path(__file__).parent.parent / "fixtures" / "echo_mcp_server.py"


class _FakeLLM:
    def __init__(self, **kw):
        self.kw = kw
        self.model = kw.get("model")
        self.base_url = kw.get("base_url")
        self.api_key = kw.get("api_key")


class _FakeKernel:
    def __init__(self, **kw):
        self.kw = kw
        self.rec = kw.get("recorder")
        self.llm = kw.get("llm")
        self._fail_counts = {}
        self._solved = False

    def report_external_usage(self, source, usage):
        pass

    def run(self, task):
        return SimpleNamespace(reason="answer", steps=1, cost=0.0,
                               answer="ok", usage={})

    def request_stop(self):
        pass

    def close(self):
        if self.rec is not None:
            self.rec.close()


class _FakeHub:
    instances: list["_FakeHub"] = []

    def __init__(self, cfgs, cwd=None):
        self.cfgs = list(cfgs)
        self.cwd = cwd
        self.errors = []
        self.closed = 0
        _FakeHub.instances.append(self)

    def tools(self):
        return []

    def close_all(self):
        self.closed += 1


def _write_cfg(directory: Path, suffix: str = ".yaml") -> Path:
    data = {"servers": [
        {"name": "echo", "command": sys.executable,
         "args": [str(SERVER)], "enabled": True},
        {"name": "off", "command": "x", "enabled": False},
    ]}
    p = directory / f"mcp_servers{suffix}"
    if suffix == ".json":
        p.write_text(json.dumps(data), encoding="utf-8")
    else:
        p.write_text(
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
    return p


class TestMcpEntry(unittest.TestCase):
    def _run_bridge(self, extra_args=()):
        main_mod = importlib.import_module("cici.cli.main")
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root = base / "root"
        root.mkdir()
        template = base / "template"
        template.mkdir()
        args = main_mod.build_parser().parse_args(
            ["bridge", "--workdir", str(template), "--tag", "t-mcp",
             "--model", "deepseek-flash", *extra_args])
        _FakeHub.instances.clear()
        build_calls = []

        def fake_build(ws, artifacts=None, **kw):
            build_calls.append({"ws": ws, "artifacts": artifacts, **kw})
            return [], (lambda n, a: "")

        out = io.StringIO()
        with mock.patch.object(bridge_mod.runner, "ROOT", root), \
             mock.patch.object(bridge_mod.providers, "load_env",
                               lambda: {"DEEPSEEK_API_KEY": "fake"}), \
             mock.patch.object(sess, "OpenAILLM", _FakeLLM), \
             mock.patch.object(bridge_mod.assemble, "Kernel", _FakeKernel), \
             mock.patch.object(sess, "load_skills", lambda *a: []), \
             mock.patch.object(sess, "system_prompt", lambda *a, **k: "SYS"), \
             mock.patch.object(sess, "McpHub", _FakeHub), \
             mock.patch.object(sess, "build", fake_build), \
             mock.patch.object(sys, "stdin", io.StringIO('{"type":"exit"}\n')), \
             mock.patch.object(sys, "stdout", out):
            with contextlib.redirect_stdout(out):
                rc = bridge_mod.bridge(args)
        events = [json.loads(line) for line in out.getvalue().splitlines()
                  if line.strip()]
        return rc, events, build_calls

    def test_bridge_yaml_config_gating_and_close(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _write_cfg(Path(td), ".yaml")
            rc, events, calls = self._run_bridge(["--mcp-config", str(cfg)])
            self.assertEqual(rc, 0)
            ready = next(e for e in events if e.get("kind") == "ready")
            self.assertEqual(ready["tools"], ["py", "elf_evidence", "skills"])
            hub = _FakeHub.instances[-1]
            self.assertIs(calls[0]["mcp"], hub)
            self.assertEqual([c.name for c in hub.cfgs], ["echo", "off"])
            self.assertEqual(hub.closed, 1)

            rc2, events2, calls2 = self._run_bridge(
                ["--mcp-config", str(cfg), "--tools", "py,mcp"])
            self.assertEqual(rc2, 0)
            ready2 = next(e for e in events2 if e.get("kind") == "ready")
            self.assertEqual(ready2["tools"], ["py", "mcp"])
            hub2 = _FakeHub.instances[-1]
            self.assertIs(calls2[0]["mcp"], hub2)
            self.assertEqual(hub2.closed, 1)

    def test_bridge_without_mcp_config_keeps_none(self):
        rc, events, calls = self._run_bridge()
        self.assertEqual(rc, 0)
        ready = next(e for e in events if e.get("kind") == "ready")
        self.assertEqual(ready["tools"], ["py", "elf_evidence", "skills"])
        self.assertIsNone(calls[0]["mcp"])
        self.assertEqual(_FakeHub.instances, [])

    def test_bridge_json_config(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _write_cfg(Path(td), ".json")
            rc, events, calls = self._run_bridge(
                ["--mcp-config", str(cfg), "--tools", "py,mcp"])
            self.assertEqual(rc, 0)
            ready = next(e for e in events if e.get("kind") == "ready")
            self.assertEqual(ready["tools"], ["py", "mcp"])
            hub = _FakeHub.instances[-1]
            self.assertIs(calls[0]["mcp"], hub)
            self.assertEqual([c.name for c in hub.cfgs], ["echo", "off"])
            self.assertEqual(hub.closed, 1)

    def test_chat_once_passes_mcp_hub_or_none(self):
        main_mod = importlib.import_module("cici.cli.main")
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root = base / "root"
        root.mkdir()
        ws = base / "work"
        ws.mkdir()
        cfg = _write_cfg(base, ".yaml")

        hubs = []

        class FakeChatHub:
            def __init__(self, cfgs, cwd=None):
                self.cfgs = list(cfgs)
                self.cwd = cwd
                self.errors = []
                self.closed = 0
                hubs.append(self)

            def tools(self):
                return []

            def close_all(self):
                self.closed += 1

        calls = []

        def fake_build(*a, **kw):
            calls.append(kw)
            return [], (lambda n, d: "")

        args1 = main_mod.build_parser().parse_args(
            ["chat", "--workdir", str(ws), "--tag", "t-chat1",
             "--force", "--quiet", "--mcp-config", str(cfg)])
        with mock.patch.object(chat_mod.runner, "ROOT", root), \
             mock.patch.object(chat_mod.providers, "load_env",
                               lambda: {"DEEPSEEK_API_KEY": "fake"}), \
             mock.patch.object(chat_mod, "OpenAILLM", _FakeLLM), \
             mock.patch.object(chat_mod, "McpHub", FakeChatHub), \
             mock.patch.object(chat_mod, "build", fake_build), \
             mock.patch("builtins.input", return_value=""):
            with contextlib.redirect_stdout(io.StringIO()):
                rc1 = chat_mod.chat_once(args1)
        self.assertEqual(rc1, 0)
        self.assertTrue(calls and calls[0]["mcp"] is hubs[-1])
        self.assertEqual(hubs[-1].closed, 1)

        calls.clear()
        hubs.clear()
        args2 = main_mod.build_parser().parse_args(
            ["chat", "--workdir", str(ws), "--tag", "t-chat2",
             "--force", "--quiet"])
        with mock.patch.object(chat_mod.runner, "ROOT", root), \
             mock.patch.object(chat_mod.providers, "load_env",
                               lambda: {"DEEPSEEK_API_KEY": "fake"}), \
             mock.patch.object(chat_mod, "OpenAILLM", _FakeLLM), \
             mock.patch.object(chat_mod, "McpHub", FakeChatHub), \
             mock.patch.object(chat_mod, "build", fake_build), \
             mock.patch("builtins.input", return_value=""):
            with contextlib.redirect_stdout(io.StringIO()):
                rc2 = chat_mod.chat_once(args2)
        self.assertEqual(rc2, 0)
        self.assertTrue(calls and calls[0]["mcp"] is None)
        self.assertEqual(hubs, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
