"""C：压缩后注入宿主状态（v0.32.0）。"""
from __future__ import annotations

import json
import unittest

from cici import Kernel, MockLLM


def _history() -> list[dict]:
    return [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "c1", "type": "function",
                         "function": {"name": "exec", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "exec", "content": "r1"},
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "c2", "type": "function",
                         "function": {"name": "exec", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c2", "name": "exec", "content": "r2"},
        {"role": "assistant", "content": "end"},
    ]


class TestStateFacts(unittest.TestCase):
    def test_injected_after_compaction(self):
        facts = {"step": 2, "cwd": "/x", "solved": False,
                 "failed_routes": [{"tool": "exec", "args": "{}", "fails": 3}]}
        k = Kernel(MockLLM([]), lambda n, a: "ok", state_facts=lambda: facts)
        k.before_call = lambda m: m[:2] + m[4:]
        out = k._apply_before_call(_history(), step=2)
        self.assertTrue(str(out[-1].get("content")).startswith("【宿主状态】"))
        body = out[-1]["content"][len("【宿主状态】"):]
        self.assertEqual(json.loads(body), facts)
        self.assertIn("failed_routes", out[-1]["content"])

    def test_only_latest_host_state_kept(self):
        holder = {"facts": {"step": 2, "failed_routes": [{"tool": "a", "fails": 1}]}}

        def before(m):
            return m[:2] + m[4:]

        k = Kernel(MockLLM([]), lambda n, a: "ok",
                   state_facts=lambda step: holder["facts"])
        k.before_call = before
        out1 = k._apply_before_call(_history(), step=2)
        self.assertEqual(sum(str(m.get("content")).startswith("【宿主状态】") for m in out1), 1)

        holder["facts"] = {"step": 3, "failed_routes": [{"tool": "b", "fails": 2}]}
        out2 = k._apply_before_call(out1, step=3)
        hosts = [m for m in out2 if str(m.get("content")).startswith("【宿主状态】")]
        self.assertEqual(len(hosts), 1)
        self.assertIn('"tool": "b"', hosts[0]["content"])
        self.assertIn('"step": 3', hosts[0]["content"])

    def test_not_injected_without_compaction(self):
        k = Kernel(MockLLM([]), lambda n, a: "ok",
                   state_facts=lambda: {"step": 1})
        k.before_call = lambda m: m
        out = k._apply_before_call(_history(), step=1)
        self.assertEqual(_history(), out)
        self.assertFalse(any(str(m.get("content")).startswith("【宿主状态】") for m in out))


if __name__ == "__main__":
    unittest.main(verbosity=2)
