"""v0.29.0：--steps 0/负数=不限、reasoning_effort 一等参数、summary 思考长度、thinking_hint。"""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cici import Budget, Kernel, MockLLM, Task, answer, call
from cici.cli import config, runner
from cici.core.llm import resolve_reasoning_effort
from cici.drivers import system_prompt
from cici.tools import build

YAML_BASE = """\
name: t1
expect: flag{abcd}
budget:
  steps: 40
hints:
  A: null
models: [deepseek-flash]
"""


def _tool_spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


class TestStepsZeroUnlimited(unittest.TestCase):
    def _run_cli(self, extra: list[str], yaml_text: str = YAML_BASE):
        from cici.cli import main as cli_main

        seen = []
        orig = runner.run_once

        def fake(spec, on_event=None):
            seen.append(spec)
            return {"run": "r", "model": spec.model, "hint_name": spec.hint_name,
                    "reason": "success", "steps": 1, "elapsed_s": 0.0, "cost": 0.0,
                    "cache_hit_rate": 0.0, "ok": True}

        runner.run_once = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "t1"
                p.mkdir()
                (p / "challenge.yaml").write_text(yaml_text, encoding="utf-8")
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = cli_main(["run", str(p), "--hint", "A", "--tag", "_unittest_r2"]
                                  + extra)
            return rc, seen, buf.getvalue()
        finally:
            runner.run_once = orig

    def test_steps_zero_and_negative_mean_unlimited(self):
        for val in ("0", "-1"):
            rc, seen, _ = self._run_cli(["--steps", val])
            self.assertEqual(rc, 0)
            self.assertEqual(len(seen), 1)
            self.assertIsNone(seen[0].steps, f"--steps {val} 应为不限")

    def test_steps_positive_kept(self):
        rc, seen, _ = self._run_cli(["--steps", "5"])
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0].steps, 5)

    def test_dry_steps_zero_prints_unlimited(self):
        rc, _, out = self._run_cli(["--steps", "0", "--dry"])
        self.assertEqual(rc, 0)
        self.assertIn("budget=steps 不限", out)

    def test_config_budget_steps_nonpositive_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t"
            p.mkdir()
            for val in ("0", "-3"):
                (p / "challenge.yaml").write_text(
                    f"name: t\nexpect: flag{{abcd}}\nbudget:\n  steps: {val}\n",
                    encoding="utf-8")
                self.assertIsNone(config.load(p).budget.steps)

    def test_kernel_budget_steps_none_runs_three_steps(self):
        llm = MockLLM([call("exec", {"command": "a"}), call("exec", {"command": "b"}),
                       answer("done")])
        k = Kernel(llm, lambda n, a: "ok", tools=[_tool_spec("exec")], retry_base=0)
        r = k.run(Task(instruction="x", budget=Budget(steps=None)))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(r.steps, 3)

    def test_cli_passes_reasoning_effort_and_thinking_hint(self):
        rc, seen, _ = self._run_cli(
            ["--reasoning-effort", "low"],
            yaml_text=YAML_BASE + "thinking_hint: 思考控制在 500 字内\n")
        self.assertEqual(rc, 0)
        self.assertEqual(seen[0].reasoning_effort, "low")
        self.assertEqual(seen[0].thinking_hint, "思考控制在 500 字内")


class TestReasoningEffortSummary(unittest.TestCase):
    def test_resolve_priority(self):
        old = os.environ.get("CICI_REASONING_EFFORT")
        try:
            os.environ.pop("CICI_REASONING_EFFORT", None)
            self.assertEqual(resolve_reasoning_effort(None), "high")
            os.environ["CICI_REASONING_EFFORT"] = "low"
            self.assertEqual(resolve_reasoning_effort(None), "low")
            self.assertEqual(resolve_reasoning_effort("max"), "max")
        finally:
            if old is None:
                os.environ.pop("CICI_REASONING_EFFORT", None)
            else:
                os.environ["CICI_REASONING_EFFORT"] = old

    def test_summary_has_effort_and_reasoning_chars(self):
        captures = []

        class FakeLLM:
            def __init__(self, **kw):
                captures.append(kw)
                self.n = 0

            def chat(self, messages, tools):
                self.n += 1
                if self.n == 1:
                    return {
                        "role": "assistant", "content": None,
                        "reasoning_content": "abcd",
                        "tool_calls": [{
                            "id": "c1", "type": "function",
                            "function": {"name": "list_dir", "arguments": "{}"},
                        }],
                        "_usage": {"prompt_tokens": 10, "completion_tokens": 5},
                    }
                return {
                    "role": "assistant", "content": "flag{abcd}",
                    "reasoning_content": "ef",
                    "_usage": {"prompt_tokens": 10, "completion_tokens": 5},
                }

        orig_root, orig_llm, orig_env = runner.ROOT, runner.OpenAILLM, runner.load_env
        old_effort = os.environ.get("CICI_REASONING_EFFORT")
        try:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d) / "root"
                root.mkdir()
                ch = Path(d) / "ch"
                ch.mkdir()
                (ch / "README.md").write_text("题目", encoding="utf-8")
                runner.ROOT = root
                runner.OpenAILLM = FakeLLM
                runner.load_env = lambda: {"DEEPSEEK_API_KEY": "fake"}
                os.environ.pop("CICI_REASONING_EFFORT", None)
                s = runner.run_once(runner.RunSpec(
                    challenge_dir=ch, expect="flag{abcd}", model="deepseek-flash",
                    hint_name="A", tag="t1", reasoning_effort="low"))
        finally:
            runner.ROOT, runner.OpenAILLM, runner.load_env = orig_root, orig_llm, orig_env
            if old_effort is None:
                os.environ.pop("CICI_REASONING_EFFORT", None)
            else:
                os.environ["CICI_REASONING_EFFORT"] = old_effort

        self.assertEqual(s["reason"], "success")
        self.assertEqual(s["reasoning_effort"], "low")
        self.assertEqual(s["reasoning_chars_total"], 6)   # "abcd" + "ef"
        self.assertEqual(s["reasoning_chars_avg"], 3.0)
        self.assertEqual(captures[0].get("reasoning_effort"), "low")

    def test_steps_help_mentions_zero_negative_unlimited(self):
        from cici.cli.main import build_parser
        parser = build_parser()
        sub = next(a for a in parser._actions
                   if isinstance(getattr(a, "choices", None), dict) and "chat" in a.choices)
        for cmd in ("chat", "bridge", "resume"):
            act = next(a for a in sub.choices[cmd]._actions
                       if "--steps" in a.option_strings)
            self.assertIn("0 或负数 = 不限", act.help or "", cmd)

    def test_summary_reasoning_effort_none_when_thinking_unsupported(self):
        class FakeLLM:
            def __init__(self, **kw):
                pass

            def chat(self, messages, tools):
                return {
                    "role": "assistant", "content": "flag{abcd}",
                    "reasoning_content": "ab",
                    "_usage": {"prompt_tokens": 10, "completion_tokens": 5},
                }

        orig_root, orig_llm, orig_env = runner.ROOT, runner.OpenAILLM, runner.load_env
        try:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d) / "root"
                root.mkdir()
                ch = Path(d) / "ch"
                ch.mkdir()
                (ch / "README.md").write_text("题目", encoding="utf-8")
                runner.ROOT = root
                runner.OpenAILLM = FakeLLM
                runner.load_env = lambda: {"QWEN_API_KEY": "fake"}
                s = runner.run_once(runner.RunSpec(
                    challenge_dir=ch, expect="flag{abcd}", model="qwen4-max",
                    hint_name="A", tag="t1", reasoning_effort="low"))
        finally:
            runner.ROOT, runner.OpenAILLM, runner.load_env = orig_root, orig_llm, orig_env
        self.assertEqual(s["provider"], "bailian")
        self.assertIsNone(s["reasoning_effort"])


class TestThinkingHint(unittest.TestCase):
    def test_config_parse_and_default(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t"
            p.mkdir()
            (p / "challenge.yaml").write_text(
                "name: t\nexpect: flag{abcd}\nthinking_hint: 思考控制在 500 字内\n",
                encoding="utf-8")
            self.assertEqual(config.load(p).thinking_hint, "思考控制在 500 字内")
            (p / "challenge.yaml").write_text(
                "name: t\nexpect: flag{abcd}\n", encoding="utf-8")
            self.assertEqual(config.load(p).thinking_hint, "")

    def test_system_prompt_appends_last_rule_only_when_given(self):
        with tempfile.TemporaryDirectory() as d:
            specs, _ = build(d, tools=[])
            base = system_prompt(Path("/tmp/ws"), tools=specs, model="deepseek-flash",
                                 provider="deepseek")
            self.assertNotIn("500 字内", base)
            text = system_prompt(Path("/tmp/ws"), tools=specs, model="deepseek-flash",
                                 provider="deepseek", thinking_hint="思考控制在 500 字内")
        self.assertIn("<rules>", text)
        block = text.split("<rules>", 1)[1].split("</rules>", 1)[0]
        last = [ln for ln in block.splitlines() if ln.strip()][-1]
        self.assertEqual(last, "- 思考控制在 500 字内")


if __name__ == "__main__":
    unittest.main(verbosity=2)
