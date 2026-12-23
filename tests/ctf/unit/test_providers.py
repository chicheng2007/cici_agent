"""provider 知识搬到 cici/providers.py 后，runner 的 re-export 仍兼容旧引用。"""
from __future__ import annotations

import unittest

from cici import providers
from cici.cli import runner


class TestProviders(unittest.TestCase):
    def test_routing_key_context_and_base(self):
        self.assertEqual(providers.provider_of("deepseek-flash"), "deepseek")
        self.assertEqual(providers.provider_of("qwen4-max"), "bailian")
        self.assertEqual(
            providers.key_for("deepseek", {"DEEPSEEK_API_KEY": "sk-xxxxxxxx"}), "")
        self.assertEqual(providers.CONTEXT_TOKENS["kimi-k3.1-pro"], 256_000)
        self.assertEqual(providers.base_url_for("bailian", {}),
                         "https://dashscope.aliyuncs.com/compatible-mode/v1")
        self.assertEqual(providers.base_url_for("bailian", {"CICI_BASE_URL": "https://x/v1/"}),
                         "https://x/v1")
        self.assertTrue((providers.ROOT / "cici").is_dir())

    def test_runner_reexports_identity(self):
        self.assertIs(runner.provider_of, providers.provider_of)
        self.assertIs(runner.key_for, providers.key_for)
        self.assertIs(runner.CONTEXT_TOKENS, providers.CONTEXT_TOKENS)
        self.assertIs(runner.is_placeholder_key, providers.is_placeholder_key)
        self.assertIs(runner.BASES, providers.BASES)
        self.assertIs(runner.MODEL_PRICES, providers.MODEL_PRICES)
        self.assertIs(runner.FALLBACK_PRICE, providers.FALLBACK_PRICE)
        self.assertIs(runner.ROOT, providers.ROOT)
        self.assertIs(runner._env_bool, providers.env_bool)


if __name__ == "__main__":
    unittest.main(verbosity=2)
