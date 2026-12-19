"""L1：重复失败硬拦截（v0.32.0）。"""
from __future__ import annotations

import unittest

from cici import Kernel, MockLLM, Task, answer, call


def _spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


def _kernel(script, dispatch, **kw):
    events = []
    k = Kernel(MockLLM(script), dispatch, tools=[_spec("boom"), _spec("echo"), _spec("cmd")],
               on_event=events.append, retry_base=0, **kw)
    return k, events


class TestRepeatBlock(unittest.TestCase):
    def test_blocks_after_three_failures(self):
        seen = []

        def boom(name, args):
            seen.append((name, args))
            raise RuntimeError("炸了")

        script = [call("boom", {"x": 1}, id=f"c{i}") for i in range(4)] + [answer("done")]
        k, events = _kernel(script, boom)
        r = k.run(Task(instruction="x"))
        self.assertEqual(len(seen), 3)
        tools = [m for m in r.messages if m.get("role") == "tool"]
        self.assertEqual(len(tools), 4)
        self.assertIn("未执行", tools[3]["content"])
        self.assertTrue(any(e.kind == "tool_blocked" for e in events))

    def test_different_args_not_blocked(self):
        seen = []

        def boom(name, args):
            seen.append(args)
            raise RuntimeError("炸了")

        script = [call("boom", {"x": 1}, id=f"c{i}") for i in range(3)]
        script += [call("boom", {"x": 2}, id="c3"), answer("done")]
        k, _ = _kernel(script, boom)
        r = k.run(Task(instruction="x"))
        self.assertEqual(len(seen), 4)
        self.assertIn({"x": 2}, seen)
        tools = [m for m in r.messages if m.get("role") == "tool"]
        self.assertNotIn("未执行", tools[3]["content"])

    def test_success_resets_failure_counter(self):
        seq = ["exit=1 bad", "exit=1 bad", "exit=0 ok", "exit=1 bad", "exit=1 bad"]

        def cmd(name, args):
            return seq.pop(0)

        script = [call("cmd", {"c": "same"}, id=f"c{i}") for i in range(5)] + [answer("done")]
        k, events = _kernel(script, cmd)
        r = k.run(Task(instruction="x"))
        tools = [m for m in r.messages if m.get("role") == "tool"]
        self.assertEqual(len(tools), 5)
        self.assertFalse(any("未执行" in m.get("content", "") for m in tools))
        self.assertFalse(any(e.kind == "tool_blocked" for e in events))

    def test_disabled_with_zero(self):
        seen = []

        def boom(name, args):
            seen.append(1)
            raise RuntimeError("炸了")

        script = [call("boom", {"x": 1}, id=f"c{i}") for i in range(4)] + [answer("done")]
        k, events = _kernel(script, boom, repeat_block_after=0)
        r = k.run(Task(instruction="x"))
        self.assertEqual(len(seen), 4)
        self.assertFalse(any(e.kind == "tool_blocked" for e in events))
        tools = [m for m in r.messages if m.get("role") == "tool"]
        self.assertFalse(any("未执行" in m.get("content", "") for m in tools))

    def test_looks_failed_table(self):
        cases = [
            ({"name": "x"}, "exit=0 ok", False),
            ({"name": "x"}, "exit=1 bad", True),
            ({"name": "x"}, "工具执行失败: ValueError: bad", True),
            ({"name": "x", "parse_error": "bad json"}, "whatever", True),
            ({"name": "x"}, "$ x\nok", False),
        ]
        for c, result, expected in cases:
            self.assertEqual(Kernel._looks_failed(c, result), expected, (c, result))


class TestConfigRepeatBlock(unittest.TestCase):
    def test_default_and_zero(self):
        import tempfile
        from pathlib import Path
        from cici.cli import config
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t"
            p.mkdir()
            (p / "challenge.yaml").write_text("name: t\nexpect: flag{abcd}\n", encoding="utf-8")
            self.assertEqual(config.load(p).repeat_block_after, 3)
            (p / "challenge.yaml").write_text(
                "name: t\nexpect: flag{abcd}\nrepeat_block_after: 0\n", encoding="utf-8")
            self.assertEqual(config.load(p).repeat_block_after, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
