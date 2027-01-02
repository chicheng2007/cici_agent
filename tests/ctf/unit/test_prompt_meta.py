"""Pi 化系统提示：分段标签、工具 snippet/guideline、长度与禁用词。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cici.drivers import system_prompt
from cici.tools import build, tool_meta
from cici.tools import disasm, evidence, files, http_tool, mcp_tool, pty_session, py_session, shell


class TestToolMetadata(unittest.TestCase):
    def test_modules_have_snippet_and_guidelines(self):
        for mod in (shell, files, py_session, disasm, http_tool, pty_session, evidence, mcp_tool):
            self.assertTrue(isinstance(getattr(mod, "SNIPPET", None), str) and mod.SNIPPET, mod.__name__)
            self.assertIsInstance(getattr(mod, "GUIDELINES", None), list, mod.__name__)

    def test_tool_meta_shape_and_order(self):
        names = ["exec", "read_file", "write_file", "edit_file", "list_dir", "py",
                 "elf_evidence", "disasm", "http", "session", "mcp__srv__tool"]
        meta = tool_meta(names)
        self.assertEqual([m["name"] for m in meta], names)
        for m in meta:
            self.assertTrue(m["snippet"], m["name"])
            self.assertIsInstance(m["guidelines"], list)
        by = {m["name"]: m for m in meta}
        self.assertIn("wsl=true", by["exec"]["snippet"])
        self.assertIn("artifacts", " ".join(by["exec"]["guidelines"]))
        self.assertIn("capstone", " ".join(by["disasm"]["guidelines"]))

    def test_tool_meta_unknown_is_safe(self):
        meta = tool_meta(["nope"])
        self.assertEqual(meta, [{"name": "nope", "snippet": "", "guidelines": []}])


class TestSystemPrompt(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def _prompt(self, tools_names, *, wsl=False):
        specs, _ = build(self._tmp.name, tools=tools_names)
        return system_prompt(Path("/tmp/ws"), tools=specs, model="deepseek-flash",
                             provider="deepseek", wsl=wsl)

    def test_sections_and_model(self):
        text = self._prompt([])
        for tag in ("<tools>", "</tools>", "<rules>", "</rules>",
                    "<model>", "</model>", "<cwd>", "</cwd>"):
            self.assertIn(tag, text)
        self.assertIn("You are powered by the model deepseek-flash.", text)  # [PI-ALIGN] 稳前缀去 provider 名
        self.assertIn("/tmp/ws", text)
        self.assertIn("- exec:", text)
        for banned in ("skills", "hint", "记账"):
            self.assertNotIn(banned, text)

    def test_length_under_600(self):
        base = self._prompt([])
        self.assertLess(len(base), 600)
        all_tools = self._prompt(["py", "elf_evidence", "disasm", "http", "pty"])
        self.assertLess(len(all_tools), 600)

    def test_tool_guidelines_reach_rules(self):
        text = self._prompt(["disasm"])
        self.assertIn("- disasm:", text)
        self.assertIn("反汇编优先用 disasm", text)
        self.assertNotIn("- py:", text)

    def test_no_strategy_rules(self):
        # 《全维度对齐 Pi》P0-3：提示里不放解题策略，只留工具自带的 guideline
        text = self._prompt(["py", "elf_evidence", "disasm", "http", "pty"])
        self.assertIn("目标", text)
        for banned in ("先观察", "两次没进展", "连续两次", "一次调用多个", "并行调用", "拿到真 flag"):
            self.assertNotIn(banned, text)

    def test_wsl_rule_only_when_windows(self):
        self.assertNotIn("这台机器有 WSL", self._prompt([]))
        text = self._prompt([], wsl=True)
        self.assertIn("这台机器有 WSL", text)
        self.assertIn("wsl=true", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
