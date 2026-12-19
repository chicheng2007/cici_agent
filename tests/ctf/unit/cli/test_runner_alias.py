"""确定性（v0.31.0）：固定别名 cwd + 可选 temperature。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cici.cli import runner
from cici.core.llm import OpenAILLM
from cici.drivers import system_prompt


class TestLinkAlias(unittest.TestCase):
    def test_link_alias_creates_and_unlinks(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            target = base / "t"
            target.mkdir()
            alias = base / "a"
            self.assertTrue(runner._link_alias(alias, target))
            self.assertEqual(alias.resolve(), target.resolve())
            self.assertTrue((alias / "x").parent.is_dir())
            runner._unlink_alias(alias)
            self.assertFalse(os.path.lexists(alias))
            runner._unlink_alias(alias)          # 不存在也不报错

    def test_link_alias_failure_paths(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            target = base / "t"
            target.mkdir()
            alias = base / "a"
            self.assertFalse(runner._link_alias(alias, base / "missing"))
            self.assertFalse(os.path.lexists(alias))
            with mock.patch.object(runner.os, "symlink", side_effect=OSError("no")), \
                 mock.patch.object(runner.subprocess, "run",
                                   side_effect=FileNotFoundError("cmd")):
                self.assertFalse(runner._link_alias(alias, target))
            self.assertFalse(os.path.lexists(alias))


class TestDeterministicPrompt(unittest.TestCase):
    def test_same_alias_different_workspaces_byte_equal(self):
        alias = "/x/ctf_work"
        p1 = system_prompt(Path("/real/ws-1"), cwd_alias=alias)
        p2 = system_prompt(Path("/real/ws-2"), cwd_alias=alias)
        self.assertEqual(p1, p2)
        self.assertIn("<cwd>\n/x/ctf_work\n</cwd>", p1)


class TestTemperaturePayload(unittest.TestCase):
    def _payload(self, temperature):
        captured = {}

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps({
                    "choices": [{
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                }).encode()

        def fake_urlopen(req, timeout=None):
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return FakeResp()

        llm = OpenAILLM(base_url="http://example.test/v1", api_key="k",
                        model="deepseek-flash", thinking=None,
                        temperature=temperature)
        with mock.patch("cici.core.llm.urllib.request.urlopen", fake_urlopen):
            llm._chat_once([{"role": "user", "content": "hi"}], [])
        return captured["payload"]

    def test_temperature_payload_included(self):
        payload = self._payload(0.0)
        self.assertIn("temperature", payload)
        self.assertEqual(payload["temperature"], 0.0)

    def test_temperature_payload_omitted_by_default(self):
        payload = self._payload(None)
        self.assertNotIn("temperature", payload)


class TestRunOnceAlias(unittest.TestCase):
    def test_run_once_uses_alias_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = base / "root"
            root.mkdir()
            ch = base / "ch"
            ch.mkdir()
            (ch / "README.md").write_text("题目", encoding="utf-8")
            alias = root / ".cici-work"
            seen = {}
            captured = []

            class FakeLLM:
                def __init__(self, **kw):
                    captured.append(kw)

                def chat(self, messages, tools):
                    return {
                        "role": "assistant", "content": "flag{abcd}",
                        "_usage": {"prompt_tokens": 10, "completion_tokens": 5},
                    }

            orig_root, orig_alias = runner.ROOT, runner.WORKSPACE_ALIAS
            orig_llm, orig_env = runner.OpenAILLM, runner.load_env
            orig_sp = runner.system_prompt

            def spy_sp(ws, *a, **kw):
                seen["cwd_alias"] = kw.get("cwd_alias")
                return orig_sp(ws, *a, **kw)

            runner.ROOT, runner.WORKSPACE_ALIAS = root, alias
            runner.OpenAILLM, runner.load_env = FakeLLM, lambda: {"DEEPSEEK_API_KEY": "fake"}
            runner.system_prompt = spy_sp
            try:
                with mock.patch.dict(os.environ, {"CICI_CWD_ALIAS": "1"}):
                    s = runner.run_once(runner.RunSpec(
                        challenge_dir=ch, expect="flag{abcd}",
                        model="deepseek-flash", hint_name="A", tag="t1",
                        temperature=0.0))
            finally:
                runner.ROOT, runner.WORKSPACE_ALIAS = orig_root, orig_alias
                runner.OpenAILLM, runner.load_env = orig_llm, orig_env
                runner.system_prompt = orig_sp

            self.assertFalse(os.path.lexists(alias))
            self.assertEqual(seen.get("cwd_alias"), str(alias))
            self.assertEqual(captured[0].get("temperature"), 0.0)
            self.assertEqual(s.get("temperature"), 0.0)
            self.assertTrue(str(s.get("workdir", "")).endswith("workspace"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
