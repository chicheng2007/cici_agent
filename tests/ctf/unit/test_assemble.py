"""Kernel 唯一装配点：build_kernel / swap_llm / Assemble 开关。"""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from cici.core import MockLLM
from cici.drivers import assemble, compact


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


class TestAssemble(unittest.TestCase):
    def test_build_kernel_attaches_compactor_and_facts(self):
        llm = MockLLM([])
        k, hooks = assemble.build_kernel(
            llm=llm, dispatch=lambda n, a: "", system="SYS",
            opts=assemble.Assemble(model="deepseek-flash", ws="/tmp/ws"))
        self.assertIsInstance(k.before_call, compact.Compactor)
        self.assertIsNotNone(k.state_facts)
        self.assertIs(hooks["compactor"], k.before_call)
        self.assertEqual(hooks["compactor"].on_usage, k.report_external_usage)
        self.assertEqual(hooks["opts"].model, "deepseek-flash")

    def test_compact_false_has_no_compactor_or_facts(self):
        k, hooks = assemble.build_kernel(
            llm=MockLLM([]), dispatch=lambda n, a: "", system="SYS",
            opts=assemble.Assemble(model="deepseek-flash", ws="/tmp/ws",
                                   compact=False))
        self.assertIsNone(k.before_call)
        self.assertIsNone(k.state_facts)
        self.assertIsNone(hooks["compactor"])

    def test_replay_reasoning_env_default_and_explicit(self):
        kw = dict(llm=MockLLM([]), dispatch=lambda n, a: "", system="SYS")
        with mock.patch.dict(os.environ, {"CICI_REPLAY_REASONING": "0"}, clear=True):
            k, _ = assemble.build_kernel(
                **kw, opts=assemble.Assemble(compact=False))
            self.assertIs(k.replay_reasoning, False)
        with mock.patch.dict(os.environ, {"CICI_REPLAY_REASONING": "1"}, clear=True):
            k, _ = assemble.build_kernel(
                **kw, opts=assemble.Assemble(compact=False))
            self.assertIs(k.replay_reasoning, True)
            k2, _ = assemble.build_kernel(
                **kw, opts=assemble.Assemble(compact=False, replay_reasoning=False))
            self.assertIs(k2.replay_reasoning, False)

    def test_swap_llm_syncs_kernel_compactor_and_context(self):
        llm1, llm2 = MockLLM([]), MockLLM([])
        k, hooks = assemble.build_kernel(
            llm=llm1, dispatch=lambda n, a: "", system="SYS",
            opts=assemble.Assemble(model="deepseek-flash", ws="/tmp/ws"))
        assemble.swap_llm(k, hooks, llm2, "kimi-k3.1-pro")
        self.assertIs(k.llm, llm2)
        self.assertIs(hooks["compactor"].llm, llm2)
        self.assertEqual(hooks["compactor"].context_tokens, 256_000)
        self.assertEqual(hooks["opts"].model, "kimi-k3.1-pro")
        # hooks=None 不炸（只换 kernel.llm）
        k2, _ = assemble.build_kernel(
            llm=llm1, dispatch=lambda n, a: "", system="SYS",
            opts=assemble.Assemble(compact=False))
        assemble.swap_llm(k2, None, llm2, "qwen4-max")
        self.assertIs(k2.llm, llm2)

    def test_state_facts_direct_and_injected_after_compaction(self):
        k, hooks = assemble.build_kernel(
            llm=MockLLM([]), dispatch=lambda n, a: "", system="SYS",
            opts=assemble.Assemble(model="deepseek-flash", ws="/tmp/real",
                                   facts_cwd="/tmp/alias"))
        self.assertEqual(k.state_facts(3)["step"], 3)
        self.assertEqual(k.state_facts(3)["cwd"], "/tmp/alias")
        self.assertEqual(k.state_facts(3)["failed_routes"], [])

        k._fail_counts = {("exec", "x" * 100): 2}
        k._solved = True
        k.before_call = lambda m: m[:2] + m[4:]
        out = k._apply_before_call(_history(), step=4)
        self.assertTrue(str(out[-1].get("content")).startswith("【宿主状态】"))
        body = out[-1]["content"][len("【宿主状态】"):]
        facts = json.loads(body)
        self.assertEqual(facts["step"], 4)
        self.assertEqual(facts["cwd"], "/tmp/alias")
        self.assertTrue(facts["solved"])
        self.assertEqual(len(facts["failed_routes"][0]["args"]), 80)


if __name__ == "__main__":
    unittest.main(verbosity=2)
