"""#31 P2/P3：厂家模型名归一（canonical/family/price/thinking）+ 防串 key（host↔key）。"""
from __future__ import annotations

import os
import unittest

from cici import providers


class TestCanonical(unittest.TestCase):
    def test_canonical_model(self):
        c = providers.canonical_model
        self.assertEqual(c("deepseek/deepseek-v4-pro"), "deepseek-v4-pro")
        self.assertEqual(c("Pro/deepseek-ai/DeepSeek-V4-Pro"), "deepseek-v4-pro")   # 命中表键（表里的小写原名）
        self.assertEqual(c("Qwen/Qwen4-Max"), "qwen4-max")
        self.assertEqual(c("moonshotai/kimi-k3.1-pro"), "kimi-k3.1-pro")
        self.assertEqual(c("MiniMax-M4"), "MiniMax-M4")
        self.assertEqual(c("DEEPSEEK-FLASH"), "deepseek-flash")
        self.assertEqual(c("some-unknown-model"), "some-unknown-model")
        self.assertEqual(c(""), "")

    def test_family_and_thinking_and_price(self):
        self.assertEqual(providers.family_of("deepseek/deepseek-v4-pro"), "deepseek")
        self.assertEqual(providers.family_of("glm-5.4"), "glm")
        self.assertEqual(providers.family_of("kimi-k3.1-pro"), "kimi")
        self.assertEqual(providers.family_of("MiniMax-M4"), "minimax")
        self.assertEqual(providers.family_of("Qwen/Qwen4-Max"), "qwen")
        self.assertEqual(providers.family_of("mystery-x"), "")
        # thinking：按家族（中转买 deepseek 也能开）
        self.assertTrue(providers.thinking_for("bailian", "deepseek/deepseek-v4-pro"))
        self.assertTrue(providers.thinking_for("bailian", "glm-5.4"))
        self.assertFalse(providers.thinking_for("bailian", "Qwen/Qwen4-Max"))
        self.assertFalse(providers.thinking_for("bailian", "kimi-k3.1-pro"))
        self.assertTrue(providers.thinking_for("deepseek", ""))       # 无模型退回 provider
        # 价格：带前缀/大小写也命中表
        for name in ("deepseek-v4-pro", "deepseek/deepseek-v4-pro", "Pro/deepseek-ai/DeepSeek-V4-Pro"):
            self.assertEqual(providers.price_for(name)["price_in"], 9.0, name)
        self.assertEqual(providers.price_for("Mystery-1"), providers.FALLBACK_PRICE)
        # 上下文窗口：归一后查表
        self.assertEqual(providers.context_window_for("kimi/kimi-k3.1-pro"), 256_000)
        self.assertEqual(providers.context_window_for("openrouter/deepseek-v4-pro"), 128_000)
        self.assertEqual(providers.context_window_for("x/MiniMax-M4"), 200_000)

    def test_provider_of_normalized(self):
        o = providers.provider_of
        self.assertEqual(o("deepseek/deepseek-v4-pro"), "deepseek")
        self.assertEqual(o("DEEPSEEK-FLASH"), "deepseek")
        self.assertEqual(o("Qwen/Qwen4-Max"), "bailian")
        self.assertEqual(o("glm/glm-5.4", {"GLM_API_KEY": "x"}), "glm")
        self.assertEqual(o("moonshotai/kimi-k3.1-pro", {"KIMI_API_KEY": "x"}), "kimi")
        self.assertEqual(o("MiniMax-M4", {"MINIMAX_API_KEY": "x"}), "minimax")


class TestKeyHost(unittest.TestCase):
    def setUp(self):
        os.environ.pop("CICI_ALLOW_CROSS", None)
        self.addCleanup(os.environ.pop, "CICI_ALLOW_CROSS", None)

    def test_official_key_to_relay_blocked(self):
        env = {"DEEPSEEK_API_KEY": "sk-official-123456"}
        # 官方 host：放行
        providers.check_key_host("https://api.deepseek.com", "sk-official-123456", env)
        # 中转 host：拒
        with self.assertRaises(providers.ProviderError) as cm:
            providers.check_key_host("https://relay.example/v1", "sk-official-123456", env)
        self.assertIn("拒绝跨站发送密钥", str(cm.exception))
        # 中转自己的 key：放行
        providers.check_key_host("https://relay.example/v1", "sk-relay-999999", env)
        # CICI_ALLOW_CROSS=1 放行
        os.environ["CICI_ALLOW_CROSS"] = "1"
        providers.check_key_host("https://relay.example/v1", "sk-official-123456", env)

    def test_resolve_model_blocks_cross_and_allows_endpoint_key(self):
        env = {"DEEPSEEK_API_KEY": "sk-official-123456", "CICI_BASE_URL": "https://relay.example/v1"}
        with self.assertRaises(providers.ProviderError) as cm:
            providers.resolve_model("deepseek-flash", env)
        self.assertIn("拒绝跨站", str(cm.exception))
        # 端点用自己的 key（哪怕中转卖 deepseek 模型）
        ep = {"CICI_ENDPOINTS": '{"relay-a": {"label": "A", "base_url": "https://a.example/v1", '
                                '"api_key": "sk-aaaaaaaaaaaa", "models": ["deepseek-v4-pro"]}}'}
        r = providers.resolve_model("relay-a/deepseek-v4-pro", {**env, **ep})
        self.assertEqual(r["api_key"], "sk-aaaaaaaaaaaa")
        # 端点上放了官方 key 而 base 不是官方 host → 也拒
        ep2 = {"CICI_ENDPOINTS": '{"bad": {"label": "B", "base_url": "https://b.example/v1", '
                                 '"api_key": "sk-official-123456"}}'}
        with self.assertRaises(providers.ProviderError):
            providers.resolve_model("bad/deepseek-v4-pro", {**env, **ep2})


if __name__ == "__main__":
    unittest.main()
