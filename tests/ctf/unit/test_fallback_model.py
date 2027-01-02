"""#31 续修：CICI_MODEL 指向没配 key 的平台时回退到有 key 的平台（不再默认连到没 key 的模型）。"""
from __future__ import annotations

import json
import unittest

from cici import providers


class TestFallbackModel(unittest.TestCase):
    def test_only_deepseek_key_never_picks_minimax(self):
        env = {"DEEPSEEK_API_KEY": "sk-real-key-123456", "CICI_MODEL": "MiniMax-M4"}
        # exclude 掉当前（没 key 的）模型
        self.assertEqual(providers.fallback_model(env, exclude="MiniMax-M4"), "deepseek-flash")
        # 没 exclude 也只返回有 key 的平台的模型
        self.assertEqual(providers.fallback_model(env), "deepseek-flash")

    def test_minimax_key_present_then_minimax_is_valid(self):
        env = {"MINIMAX_API_KEY": "sk-mm-real-123456"}
        self.assertEqual(providers.key_for("minimax", env), "sk-mm-real-123456")
        self.assertEqual(providers.fallback_model(env), "MiniMax-M4")

    def test_no_key_at_all_returns_empty(self):
        self.assertEqual(providers.fallback_model({}, exclude="deepseek-flash"), "")

    def test_placeholder_key_not_counted(self):
        env = {"DEEPSEEK_API_KEY": "sk-xxxxxxxx", "QWEN_API_KEY": "sk-xxxxxxxx"}
        self.assertEqual(providers.fallback_model(env), "")

    def test_bailian_before_glm_order(self):
        env = {"GLM_API_KEY": "sk-glm-1234567890", "QWEN_API_KEY": "sk-q-1234567890"}
        self.assertEqual(providers.fallback_model(env), "qwen4-max")

    def test_endpoint_with_key_wins(self):
        eps = {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                           "api_key": "sk-aaaaaaaaaaaa",
                           "models": ["m9", "deepseek-v4-pro"], "last_model": "m9"}}
        env = {"DEEPSEEK_API_KEY": "sk-real-key-123456",
               "CICI_ENDPOINTS": json.dumps(eps)}
        self.assertEqual(providers.fallback_model(env), "relay-a/m9")
        # last_model 空 → 取 models[0]
        eps["relay-a"]["last_model"] = ""
        env["CICI_ENDPOINTS"] = json.dumps(eps)
        self.assertEqual(providers.fallback_model(env), "relay-a/m9")

    def test_endpoint_without_key_skipped(self):
        eps = {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                           "api_key": "", "models": ["m9"], "last_model": "m9"}}
        env = {"DEEPSEEK_API_KEY": "sk-real-key-123456",
               "CICI_ENDPOINTS": json.dumps(eps)}
        self.assertEqual(providers.fallback_model(env), "deepseek-flash")

    def test_probe_body_redact_uses_providers_redact(self):
        """#31 1.4：错误响应体落盘前脱敏（probe 里走 providers.redact）。"""
        txt = "401 Invalid key: Bearer sk-abcdefghijklmnopqrstuvwxyz012345"
        out = providers.redact(txt)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz012345", out)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz012345", out)


if __name__ == "__main__":
    unittest.main()
