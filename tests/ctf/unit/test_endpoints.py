"""#31 P1：多端点（CICI_ENDPOINTS）+ 解析 + /model(ref) 落盘 + provider 端点 CRUD。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cici import envfile, providers
from cici.cli import bridge as bridge_mod


def _args(**kw):
    base = {"workdir": ".", "model": "deepseek-flash", "multi": 0, "tag": None, "task": "",
            "steps": None, "cost": None, "seconds": None, "check": None, "tools": None,
            "in_place": False, "reasoning_effort": None}
    base.update(kw)
    return SimpleNamespace(**base)


def _env_json():
    return {
        "relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                    "api_key": "sk-aaaaaaaaaaaa", "models": ["deepseek-v4-pro", "qwen4-max"],
                    "last_model": "qwen4-max"},
        "relay-b": {"label": "relay-B", "base_url": "https://b.example/v1",
                    "api_key": "sk-bbbbbbbbbbbb", "models": ["deepseek-v4-pro"],
                    "last_model": ""},
    }


class TestEndpointsModel(unittest.TestCase):
    def test_roundtrip_and_tolerate_garbage(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            envfile.write_var("CICI_MODEL", "deepseek-flash", p)
            providers.save_endpoints(_env_json(), path=p)
            env = envfile.read_configured(p)
            eps = providers.load_endpoints(env)
            self.assertEqual(sorted(eps), ["relay-a", "relay-b"])
            self.assertEqual(eps["relay-a"]["label"], "relay-A")
            self.assertEqual(eps["relay-a"]["models"], ["deepseek-v4-pro", "qwen4-max"])
            self.assertEqual(eps["relay-a"]["last_model"], "qwen4-max")
            self.assertEqual(eps["relay-b"]["last_model"], "")
        self.assertEqual(providers.load_endpoints({"CICI_ENDPOINTS": "not json"}), {})
        self.assertEqual(providers.load_endpoints({"CICI_ENDPOINTS": "[]"}), {})
        self.assertEqual(providers.load_endpoints({"CICI_ENDPOINTS": '{"x": 1}'}), {})

    def test_parse_model_ref(self):
        self.assertEqual(providers.parse_model_ref("relay-a/deepseek-v4-pro"),
                         ("relay-a", "deepseek-v4-pro"))
        self.assertEqual(providers.parse_model_ref("deepseek-flash"), (None, "deepseek-flash"))
        self.assertEqual(providers.parse_model_ref(""), (None, ""))
        self.assertEqual(providers.parse_model_ref("a/b/c"), ("a", "b/c"))

    def test_resolve_endpoint_default_and_legacy(self):
        env = {"CICI_ENDPOINTS": __import__("json").dumps(_env_json()),
               "DEEPSEEK_API_KEY": "sk-main-123456"}
        r = providers.resolve_model("relay-b/deepseek-v4-pro", env)
        self.assertEqual((r["endpoint"], r["base_url"], r["api_key"], r["model"]),
                         ("relay-b", "https://b.example/v1", "sk-bbbbbbbbbbbb", "deepseek-v4-pro"))
        self.assertEqual(r["label"], "relay-B")
        # 默认端点：裸模型名走 CICI_DEFAULT_ENDPOINT
        env2 = dict(env, CICI_DEFAULT_ENDPOINT="relay-a")
        r2 = providers.resolve_model("qwen4-max", env2)
        self.assertEqual((r2["endpoint"], r2["ref"], r2["base_url"]), ("relay-a", "relay-a/qwen4-max", "https://a.example/v1"))
        # 没有默认端点 → 旧写法（provider/base_url_for/key_for）
        r3 = providers.resolve_model("deepseek-flash", env)
        self.assertIsNone(r3["endpoint"])
        self.assertIn("api.deepseek.com", r3["base_url"])
        self.assertEqual(r3["api_key"], "sk-main-123456")
        # 未知端点报错并列出已配端点
        with self.assertRaises(providers.ProviderError) as cm:
            providers.resolve_model("relay-z/deepseek-v4-pro", env)
        self.assertIn("未知端点 relay-z", str(cm.exception))
        self.assertIn("relay-a", str(cm.exception))

    def test_model_choices_lists_endpoints(self):
        env = {"CICI_ENDPOINTS": __import__("json").dumps(_env_json())}
        refs = [c["ref"] for c in providers.model_choices(env)]
        self.assertIn("relay-a/deepseek-v4-pro", refs)
        self.assertIn("relay-a/qwen4-max", refs)
        self.assertIn("relay-b/deepseek-v4-pro", refs)
        self.assertEqual(len(refs), len(set(refs)))


class TestBridgeEndpoints(unittest.TestCase):
    def _s(self, env, tmpdir):
        s = bridge_mod.Session(_args())
        s.env = env
        p = Path(tmpdir) / ".env"
        return s, p

    def test_on_model_endpoint_ref_uses_endpoint_key_and_base(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"CICI_ENDPOINTS": __import__("json").dumps(_env_json()),
                   "CICI_API_KEY": "sk-should-not-be-used"}
            s, p = self._s(env, d)
            with mock.patch.object(envfile, "env_path", lambda: p):
                s.on_model("relay-a/deepseek-v4-pro")
            self.assertEqual(s.state["model"], "relay-a/deepseek-v4-pro")
            self.assertEqual(s.llm.base_url, "https://a.example/v1")
            self.assertEqual(s.llm.api_key, "sk-aaaaaaaaaaaa")
            self.assertEqual(s.llm.model, "deepseek-v4-pro")      # body 里只填模型 id
            # 没有 ctf/.env → 不落盘
            self.assertFalse(p.exists())

    def test_on_model_persists_default_when_env_exists(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"CICI_ENDPOINTS": __import__("json").dumps(_env_json())}
            s, p = self._s(env, d)
            p.write_text("CICI_MODEL=old\n", encoding="utf-8")
            with mock.patch.object(envfile, "env_path", lambda: p):
                s.on_model("relay-b/deepseek-v4-pro")
            self.assertEqual(envfile.read_configured(p)["CICI_MODEL"], "relay-b/deepseek-v4-pro")

    def test_persist_default_model_skips_when_no_key(self):
        """没 key 的模型不写成默认（否则下次启动默认就连到没 key 的平台）。"""
        with tempfile.TemporaryDirectory() as d:
            env = {"DEEPSEEK_API_KEY": "sk-main-123456",
                   "CICI_ENDPOINTS": __import__("json").dumps(_env_json())}
            s, p = self._s(env, d)
            p.write_text("CICI_MODEL=deepseek-flash\n", encoding="utf-8")
            with mock.patch.object(envfile, "env_path", lambda: p):
                s.on_model("glm-5.4")            # 没有 GLM_API_KEY
            self.assertEqual(envfile.read_configured(p)["CICI_MODEL"], "deepseek-flash")

    def test_persist_default_model_writes_when_key_present(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"DEEPSEEK_API_KEY": "sk-main-123456",
                   "CICI_ENDPOINTS": __import__("json").dumps(_env_json())}
            s, p = self._s(env, d)
            p.write_text("CICI_MODEL=deepseek-flash\n", encoding="utf-8")
            with mock.patch.object(envfile, "env_path", lambda: p):
                s.on_model("deepseek-v4-pro")    # 同 provider 有 key
            self.assertEqual(envfile.read_configured(p)["CICI_MODEL"], "deepseek-v4-pro")

    def test_on_model_unknown_endpoint_reports_error(self):
        with tempfile.TemporaryDirectory() as d:
            s, p = self._s({"CICI_ENDPOINTS": __import__("json").dumps(_env_json())}, d)
            with mock.patch.object(envfile, "env_path", lambda: p):
                s.on_model("nope/model-x")
            self.assertEqual(s.model, "deepseek-flash")          # 没切成
            self.assertEqual(s.state["model"], "deepseek-flash")

    def test_provider_tool_endpoint_crud(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            env = {"CICI_ENDPOINTS": __import__("json").dumps(_env_json()),
                   "CICI_MODEL": "relay-a/qwen4-max"}
            envfile.write_var("CICI_ENDPOINTS", env["CICI_ENDPOINTS"], p)
            envfile.write_var("CICI_MODEL", "relay-a/qwen4-max", p)
            s = bridge_mod.Session(_args())
            s.env = env
            s.model = "relay-a/qwen4-max"
            s.state["model"] = "relay-a/qwen4-max"
            with mock.patch.object(envfile, "env_path", lambda: p), \
                 mock.patch.object(bridge_mod.session.providers, "load_env",
                                   side_effect=lambda: envfile.read_configured(p)), \
                 mock.patch.object(bridge_mod.session.providers, "list_models",
                                   return_value=["m1", "m2"]):
                # 列表
                out = s.on_provider({"action": "endpoints"})
                self.assertIn("relay-a（relay-A）", out)
                self.assertIn("relay-b（relay-B）", out)
                # 新增端点（不带 model，拉列表失败也算保存）
                with mock.patch.object(bridge_mod.session.providers, "list_models",
                                       return_value=["m1", "m2"]):
                    out = s.on_provider({"action": "set", "endpoint": "relay-c",
                                         "base_url": "https://c.example/v1", "api_key": "sk-cccccccccccc"})
                self.assertIn("已保存端点 relay-c", out)
                eps = providers.load_endpoints(envfile.read_configured(p))
                self.assertEqual(eps["relay-c"]["models"], ["m1", "m2"])
                # 约定（#31）：保存端点不改默认（不写 CICI_DEFAULT_ENDPOINT / CICI_MODEL）
                cfg0 = envfile.read_configured(p)
                self.assertNotIn("CICI_DEFAULT_ENDPOINT", cfg0)
                self.assertEqual(cfg0["CICI_MODEL"], "relay-a/qwen4-max")
                # 再给同一个端点带 model：记进该端点模型清单，仍不改默认
                out = s.on_provider({"action": "set", "endpoint": "relay-c", "model": "m1"})
                self.assertIn("已保存端点 relay-c", out)
                self.assertIn("/model", out)
                self.assertEqual(envfile.read_configured(p)["CICI_MODEL"], "relay-a/qwen4-max")
                self.assertIn("m1", providers.load_endpoints(envfile.read_configured(p))["relay-c"]["models"])
                # 明文 http 端点被拒
                out = s.on_provider({"action": "set", "endpoint": "bad",
                                     "base_url": "http://evil.example/v1", "api_key": "sk-xxxxxxxxxxxx"})
                self.assertIn("拒绝明文 http", out)
                self.assertNotIn("bad", providers.load_endpoints(envfile.read_configured(p)))
                # 删除当前模型所在端点：清 CICI_MODEL + 不自动挑默认端点；会话切到有 key 的模型
                envfile.write_var("CICI_DEFAULT_ENDPOINT", "relay-a", p)
                envfile.write_var("CICI_MODEL", "relay-a/deepseek-v4-pro", p)
                s.state["model"] = "relay-a/deepseek-v4-pro"
                s.model = "relay-a/deepseek-v4-pro"
                out = s.on_provider({"action": "delete", "endpoint": "relay-a"})
                self.assertIn("已删除端点 relay-a", out)
                self.assertIn("已清 CICI_DEFAULT_ENDPOINT", out)
                self.assertNotIn("默认端点切到", out)
                cfg = envfile.read_configured(p)
                self.assertNotIn("CICI_DEFAULT_ENDPOINT", cfg)
                self.assertNotIn("CICI_MODEL", cfg)
                # 会话里已不再用被删端点的 key/base
                self.assertNotIn("a.example", str(getattr(s.llm, "base_url", "")))
                # 未知端点 delete
                self.assertIn("未知端点", s.on_provider({"action": "delete", "endpoint": "nope"}))
                self.assertIn("需要 endpoint", s.on_provider({"action": "delete"}))

    def test_provider_models_action_uses_endpoint(self):
        """provider(action=models, endpoint=<id>)：取 CICI_ENDPOINTS 里该端点的 base/key（#31 尾巴 #3）。"""
        with tempfile.TemporaryDirectory() as d:
            pth = Path(d) / ".env"
            env = {"CICI_ENDPOINTS": __import__("json").dumps({
                       "relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                                   "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"],
                                   "last_model": ""},
                       "loc": {"label": "本地", "base_url": "http://127.0.0.1:9/v1",
                               "api_key": "", "models": ["qwen4"], "last_model": ""}})}
            envfile.write_var("CICI_ENDPOINTS", env["CICI_ENDPOINTS"], pth)
            s = bridge_mod.Session(_args())
            s.env = env
            with mock.patch.object(envfile, "env_path", lambda: pth), \
                 mock.patch.object(bridge_mod.session.providers, "load_env",
                                   side_effect=lambda: envfile.read_configured(pth)), \
                 mock.patch.object(bridge_mod.session.providers, "list_models",
                                   return_value=["m9", "mm"]) as lm:
                out = s.on_provider({"action": "models", "endpoint": "relay-a"})
                self.assertIn("m9", out)
                lm.assert_called_once_with("https://a.example/v1", "sk-aaaaaaaaaaaa")
                # 本地回环空 key：放行（不发 key，探测失败也行）
                out = s.on_provider({"action": "models", "endpoint": "loc"})
                self.assertIn("127.0.0.1", out)
                # 未知端点
                self.assertIn("未知端点", s.on_provider({"action": "models", "endpoint": "nope"}))


if __name__ == "__main__":
    unittest.main()
