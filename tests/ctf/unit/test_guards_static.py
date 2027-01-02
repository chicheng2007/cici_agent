"""守卫测试（#20/#25）：静态守住 policy / clean_env / 输出上限 / 工具注册 / 内核默认开关。

这些是「别被后来的改动悄悄改坏」的不变量测试：改坏了要显式改这里。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from cici import providers
import importlib

cli_main = importlib.import_module("cici.cli.main")
from cici.core import Kernel, MockLLM, Task
from cici.tools import files, output, policy


class TestPolicyGuards(unittest.TestCase):
    def setUp(self):
        policy.set_dev(False)
        self.addCleanup(policy.set_dev, False)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name) / "ws"
        self.ws.mkdir()
        (self.ws / "a.txt").write_text("x", encoding="utf-8")
        (self.ws / ".env").write_text("KEY=v", encoding="utf-8")

    def test_default_denies_escape_and_secrets(self):
        for bad in ("../x", "/etc/passwd", ".env", "sub/../../x"):
            with self.assertRaises(files.PathError, msg=bad):
                files.resolve(self.ws, bad)
        self.assertEqual(files.resolve(self.ws, "a.txt"), (self.ws / "a.txt").resolve())

    def test_dev_opens_and_restores(self):
        policy.set_dev(True)
        self.assertEqual(files.resolve(self.ws, ".env"), (self.ws / ".env").resolve())
        policy.set_dev(False)
        with self.assertRaises(files.PathError):
            files.resolve(self.ws, ".env")


class TestCleanEnvGuards(unittest.TestCase):
    def setUp(self):
        policy.set_dev(False)
        self.addCleanup(policy.set_dev, False)

    def test_whitelist_and_secret_markers(self):
        env = {"PATH": "/bin", "HOME": "/home/x", "LANG": "C.UTF-8",
               "DEEPSEEK_API_KEY": "sk-1", "QWEN_API_KEY": "sk-2",
               "MY_SECRET_THING": "s", "SSH_PASSWORD": "p", "CICI_FLAG": "flag{x}",
               "CICI_API_KEY": "sk-3", "RANDOM_VAR": "r"}
        out = output.clean_env(env)
        for k in ("DEEPSEEK_API_KEY", "QWEN_API_KEY", "MY_SECRET_THING", "SSH_PASSWORD",
                  "CICI_FLAG", "CICI_API_KEY", "RANDOM_VAR"):
            self.assertNotIn(k, out, k)
        for k in ("PATH", "HOME", "LANG"):
            self.assertIn(k, out, k)

    def test_dev_and_passthrough_never_leak_secret_names(self):
        env = {"PATH": "/bin", "DEEPSEEK_API_KEY": "sk-1", "MY_TOKEN": "t",
               "CICI_MODEL": "m", "PLAIN": "p"}
        policy.set_dev(True)
        dev = output.clean_env(env)
        self.assertNotIn("DEEPSEEK_API_KEY", dev)
        self.assertNotIn("MY_TOKEN", dev)
        self.assertIn("PLAIN", dev)
        policy.set_dev(False)
        pt = output.clean_env({**env, "CICI_ENV_PASSTHROUGH": "1"})
        self.assertNotIn("DEEPSEEK_API_KEY", pt)
        self.assertIn("PLAIN", pt)
        # CICI_ENV_EXTRA 是唯一放行口，且自身不外传
        ex = output.clean_env({**env, "CICI_ENV_PASSTHROUGH": "1",
                               "CICI_ENV_EXTRA": "MY_TOKEN"})
        self.assertIn("MY_TOKEN", ex)
        self.assertNotIn("CICI_ENV_EXTRA", ex)


class TestOutputCapGuards(unittest.TestCase):
    def test_default_head_tail_and_env_override(self):
        self.assertEqual(output.HEAD_CHARS, 50 * 1024)
        self.assertEqual(output.TAIL_CHARS, 10 * 1024)
        big = ("A" * 1000 + "\n") * 200            # 200KB
        out = output.render(tool="exec", call="cat big", data=big.encode())
        self.assertLess(len(out), 50 * 1024 + 10 * 1024 + 4096)
        self.assertIn("截断", out)
        os.environ["CICI_TOOL_HEAD_CHARS"] = "500"
        os.environ["CICI_TOOL_TAIL_CHARS"] = "300"
        try:
            out2 = output.render(tool="exec", call="cat big", data=big.encode())
        finally:
            os.environ.pop("CICI_TOOL_HEAD_CHARS", None)
            os.environ.pop("CICI_TOOL_TAIL_CHARS", None)
        self.assertLess(len(out2), 50 * 1024)
        self.assertLess(len(out2), len(out))

    def test_binary_hexdump_bounded(self):
        blob = bytes(range(256)) * 200
        out = output.render(tool="exec", call="cat bin", data=blob)
        self.assertIn("二进制", out)
        self.assertLess(len(out), output.HEXDUMP_BYTES * 6 + 2048)


class TestToolRegistryGuards(unittest.TestCase):
    def test_all_tools_have_valid_specs_and_dispatch_returns_str(self):
        with tempfile.TemporaryDirectory() as d:
            specs, dispatch = __import__("cici.tools", fromlist=["build"]).build(
                d, Path(d) / "art", tools=["files", "py", "elf_evidence", "disasm",
                                           "http", "pty", "skills", "hint", "mcp"])
            names = []
            for s in specs:
                fn = s.get("function") or {}
                self.assertTrue(fn.get("name"), s)
                self.assertTrue(fn.get("description"), fn.get("name"))
                json.dumps(fn.get("parameters") or {}, ensure_ascii=False)   # 可序列化
                names.append(fn["name"])
            self.assertIn("exec", names)
            for n in ("read_file", "write_file", "edit_file", "list_dir"):
                self.assertIn(n, names)
            self.assertIn("py", names)
            self.assertIn("elf_evidence", names)
            # dispatch 永不抛异常，总是返回 str
            for name, args in (("nope_tool", {}), ("read_file", {"path": "../../etc/passwd"}),
                               ("exec", {"command": ""})):
                r = dispatch(name, args)
                self.assertIsInstance(r, str)

    def test_bridge_all_tools_list_matches_known_names(self):
        from cici.cli.bridge.tools import ALL_TOOLS
        self.assertEqual(ALL_TOOLS, ["files", "py", "elf_evidence", "disasm", "http",
                                     "pty", "skills", "mcp"])


class TestKernelDefaultsGuards(unittest.TestCase):
    def test_replay_reasoning_default_on_and_env_off(self):
        self.assertTrue(providers.env_bool("CICI_REPLAY_REASONING", True))
        os.environ["CICI_REPLAY_REASONING"] = "0"
        try:
            self.assertFalse(providers.env_bool("CICI_REPLAY_REASONING", True))
        finally:
            os.environ.pop("CICI_REPLAY_REASONING", None)

    def test_no_profile_switch_in_cli(self):
        p = cli_main.build_parser()
        opts = [a for act in p._actions for a in (act.option_strings or [])]
        self.assertFalse([o for o in opts if o == "--profile"], opts)

    def test_budget_wrapup_default_true(self):
        k = Kernel(llm=MockLLM([{"content": "done"}]), dispatch=lambda n, a: "")
        self.assertTrue(k.budget_wrapup)
        # replay_reasoning 的默认在处理装配层（Assemble）：默认 True
        from cici.drivers.assemble import Assemble, build_kernel
        self.assertIsNone(Assemble().replay_reasoning)
        k2, _hooks = build_kernel(llm=MockLLM([{"content": "ok"}]), dispatch=lambda n, a: "",
                                  system="s", opts=Assemble(ws="/tmp"))
        self.assertTrue(k2.replay_reasoning)

    def test_length_nudge_bounded(self):
        """守卫：finish_reason=length 无调用不会无限空转（最多 2 次追加继续）。"""
        script = [{"content": "a", "_finish_reason": "length"},
                  {"content": "b", "_finish_reason": "length"},
                  {"content": "c", "_finish_reason": "length"}]
        k = Kernel(llm=MockLLM(script), dispatch=lambda n, a: "")
        res = k.run(Task(instruction="x", workspace="/tmp"))
        self.assertEqual(res.reason, "answer")
        self.assertEqual(res.steps, 3)


if __name__ == "__main__":
    unittest.main()
