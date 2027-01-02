"""#31 P0：凭证发出边界（https 策略 / envfile 0600 原子写 / clean_env 密钥过滤 / 脱敏）。"""
from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path

from cici import envfile, providers
from cici.cli.bridge.session import Session
from cici.tools import output, policy


class TestUrlPolicy(unittest.TestCase):
    def test_https_ok_http_only_localhost(self):
        self.assertIsNone(providers.check_endpoint_url("https://api.deepseek.com"))
        self.assertIsNone(providers.check_endpoint_url("https://relay.example.com/v1"))
        self.assertIsNone(providers.check_endpoint_url("http://localhost:1234/v1"))
        self.assertIsNone(providers.check_endpoint_url("http://127.0.0.1:8080/v1"))
        self.assertIsNone(providers.check_endpoint_url("http://[::1]:8080/v1"))
        bad = providers.check_endpoint_url("http://relay.example.com/v1")
        self.assertIsNotNone(bad)
        self.assertIn("拒绝明文 http", bad)
        self.assertIn("relay.example.com", bad)
        self.assertIn("https://", providers.check_endpoint_url("ftp://x"))
        self.assertIn("为空", providers.check_endpoint_url(""))

    def test_env_escape_hatch(self):
        os.environ["CICI_ALLOW_INSECURE_HTTP"] = "1"
        try:
            self.assertIsNone(providers.check_endpoint_url("http://relay.example.com/v1"))
        finally:
            os.environ.pop("CICI_ALLOW_INSECURE_HTTP", None)
        self.assertIsNotNone(providers.check_endpoint_url("http://relay.example.com/v1"))

    def test_list_models_refuses_http_remote_without_network(self):
        with self.assertRaises(providers.ProviderError) as cm:
            providers.list_models("http://evil.example.com/v1", "sk-abcdef123456")
        self.assertIn("拒绝明文 http", str(cm.exception))

    def test_redact(self):
        s = providers.redact("HTTP 401 Bearer sk-abcdef123456 " + "A" * 40)
        self.assertNotIn("sk-abcdef123456", s)
        self.assertNotIn("A" * 40, s)
        self.assertIn("***", s)
        # ≥32 位长串视为密钥片段 → 打码；超长再截断
        self.assertEqual(providers.redact("x" * 500), "***")
        self.assertEqual(providers.redact("hello world", limit=5), "hello")   # 短文本原样 + 截断
        self.assertEqual(providers.redact("ab" * 30 + " tail"), "*** tail")   # 长串打码


class TestEnvfile(unittest.TestCase):
    def test_atomic_0600_and_delete_var(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            envfile.write_var("DEEPSEEK_API_KEY", "sk-abc123456", p)
            self.assertEqual(envfile.read_configured(p), {"DEEPSEEK_API_KEY": "sk-abc123456"})
            if os.name != "nt":
                mode = stat.S_IMODE(p.stat().st_mode)
                self.assertEqual(mode, 0o600)
            # 旧文件 0644 → 写一次收紧
            if os.name != "nt":
                os.chmod(p, 0o644)
                envfile.write_var("CICI_MODEL", "m1", p)
                self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
            # 没有 .tmp 残留
            self.assertEqual([x.name for x in Path(d).iterdir()], [".env"])
            # delete_var 保注释保其他行
            text = "# 注释\nDEEPSEEK_API_KEY=sk-abc123456\nCICI_MODEL=m1\n"
            self.assertEqual(envfile.delete_var(text, "DEEPSEEK_API_KEY"),
                             "# 注释\nCICI_MODEL=m1\n")
            self.assertEqual(envfile.delete_var("A=1\n", "NOPE"), "A=1\n")
            # write_vars：一次写多键 + 删
            envfile.write_vars({"A": "1", "B": "2"}, deletes=("CICI_MODEL",), path=p)
            got = envfile.read_configured(p)
            self.assertEqual(got, {"DEEPSEEK_API_KEY": "sk-abc123456", "A": "1", "B": "2"})
            self.assertEqual([x.name for x in Path(d).iterdir()], [".env"])


class TestCleanEnvDev(unittest.TestCase):
    def setUp(self):
        policy.set_dev(False)
        self.addCleanup(policy.set_dev, False)

    def test_dev_strips_secret_names_and_extra_whitelists(self):
        env = {"PATH": "/bin", "CICI_MODEL": "m", "DEEPSEEK_API_KEY": "k",
               "CICI_API_KEY": "x", "MY_SSH_TOKEN": "t"}
        policy.set_dev(True)
        out = output.clean_env(env)
        self.assertEqual(out, {"PATH": "/bin", "CICI_MODEL": "m"})
        out2 = output.clean_env({**env, "CICI_ENV_EXTRA": "DEEPSEEK_API_KEY"})
        self.assertIn("DEEPSEEK_API_KEY", out2)
        policy.set_dev(False)
        self.assertEqual(output.clean_env(env), {"PATH": "/bin"})
        # passthrough：CICI_* 仍不传（沿用旧语义），密钥名剔除，EXTRA 可放行
        self.assertEqual(output.clean_env({**env, "CICI_ENV_PASSTHROUGH": "1"}),
                         {"PATH": "/bin"})
        self.assertEqual(
            sorted(output.clean_env({**env, "CICI_ENV_PASSTHROUGH": "1",
                                     "CICI_ENV_EXTRA": "MY_SSH_TOKEN"})),
            ["MY_SSH_TOKEN", "PATH"])


class TestProviderToolPolicy(unittest.TestCase):
    def _sess(self):
        return Session.__new__(Session)

    def test_provider_set_rejects_plain_http_remote(self):
        out = self._sess().on_provider({"action": "set", "base_url": "http://relay.example.com/v1"})
        self.assertIn("拒绝明文 http", out)
        out = self._sess().on_provider({"action": "set", "base_url": "ftp://x"})
        self.assertIn("https://", out)

    def test_provider_models_rejects_plain_http_remote(self):
        out = self._sess().on_provider({"action": "models", "base_url": "http://relay.example.com/v1",
                                        "api_key": "sk-abcdef123456"})
        self.assertIn("拒绝明文 http", out)
        self.assertNotIn("sk-abcdef123456", out)


if __name__ == "__main__":
    unittest.main()
