"""#31 复核意见（评审评论 2027-01-02T12:25）：准备阶段 / 就绪事件 / 切换事件 / 目录标签。"""
from __future__ import annotations

import json
import os
from unittest import mock
import tempfile
import unittest
from pathlib import Path

from cici import envfile, providers
from cici.cli import bridge as bridge_mod

from cli.test_bridge import TestBridgeModelSwitch as _Harness


def _eps():
    return {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                        "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"], "last_model": ""}}



class TestEndpointCaps(unittest.TestCase):
    """#31 追评：端点级 / 逐模型窗口与价格声明 + 本地回环空 key 放行。"""

    def setUp(self):
        self._old_ctx = os.environ.get("CICI_CONTEXT_WINDOW")
        os.environ.pop("CICI_CONTEXT_WINDOW", None)
        providers.clear_context_cache()
        self._det = mock.patch.object(providers, "detect_context", return_value=None)
        self._det.start()

    def tearDown(self):
        self._det.stop()
        if self._old_ctx is None:
            os.environ.pop("CICI_CONTEXT_WINDOW", None)
        else:
            os.environ["CICI_CONTEXT_WINDOW"] = self._old_ctx
        providers.clear_context_cache()

    def _env(self, eps: dict) -> dict:
        return {"CICI_ENDPOINTS": json.dumps(eps)}

    def test_endpoint_declared_window_and_price(self):
        env = self._env({"basalt": {"label": "basalt", "base_url": "http://localhost:8000/v1",
                                    "api_key": "sk-local-000000", "context_window": 228000,
                                    "price_in": 0, "price_out": 0, "models": ["qwen4"],
                                    "last_model": ""}})
        win, src = providers.context_window_for_ref("basalt/qwen4", env)
        self.assertEqual((win, src), (228000, "declared"))
        price = providers.price_for_ref("basalt/qwen4", env)
        self.assertEqual((price["price_in"], price["price_out"]), (0.0, 0.0))
        cat = {c["ref"]: c for c in providers.model_catalog(env)}
        self.assertEqual(cat["basalt/qwen4"]["context"], 228000)
        self.assertEqual(cat["basalt/qwen4"]["context_source"], "declared")
        self.assertEqual(cat["basalt/qwen4"]["price_in"], 0.0)
        self.assertEqual(cat["basalt/qwen4"]["price_source"], "declared")
        self.assertTrue(cat["basalt/qwen4"]["has_key"])

    def test_per_model_spec_over_endpoint(self):
        env = self._env({"r1": {"label": "r1", "base_url": "https://x/v1", "api_key": "sk-x-123456",
                                "context_window": 100000, "price_in": 5.0, "price_out": 15.0,
                                "models": [{"name": "big", "context_window": 500000,
                                            "price_in": 1.0, "price_out": 2.0},
                                           "small"], "last_model": ""}})
        eps = providers.load_endpoints(env)
        self.assertEqual(eps["r1"]["models"], ["big", "small"])     # 旧字符串写法兼容
        self.assertEqual(eps["r1"]["model_specs"]["big"]["context_window"], 500000)
        win, _src = providers.context_window_for_ref("r1/big", env)
        self.assertEqual(win, 500000)                                # 逐模型 > 端点
        win, _src = providers.context_window_for_ref("r1/small", env)
        self.assertEqual(win, 100000)                                # 端点级
        self.assertEqual(providers.price_for_ref("r1/big", env)["price_in"], 1.0)
        self.assertEqual(providers.price_for_ref("r1/small", env)["price_in"], 5.0)
        # save_endpoints 不抹掉声明字段
        providers.save_endpoints(eps, path=_tmp_env_file())

    def test_bare_model_fallback_marks_source(self):
        env = {"DEEPSEEK_API_KEY": "sk-main-123456"}
        win, src = providers.context_window_for_ref("deepseek-flash", env, detect=False)
        self.assertEqual((win, src), (128000, "table"))
        win, src = providers.context_window_for_ref("some-local-model", env, detect=False)
        self.assertEqual((win, src), (providers.CONTEXT_WINDOW_FALLBACK, "fallback"))
        cat = {c["ref"]: c for c in providers.model_catalog(env)}
        # 目录里的内置模型：窗口来自表、价格来自表
        self.assertEqual(cat["deepseek-flash"]["context_source"], "table")
        self.assertEqual(cat["deepseek-flash"]["price_source"], "table")
        # CICI_ENDPOINTS 里没声明价格的端点模型：price_source = fallback
        env3 = self._env({"r": {"label": "r", "base_url": "https://x/v1",
                                "api_key": "sk-x-1234567890", "models": ["zzz-unknown"],
                                "last_model": ""}})
        cat3 = {c["ref"]: c for c in providers.model_catalog(env3)}
        self.assertEqual(cat3["r/zzz-unknown"]["price_source"], "fallback")
        self.assertEqual(providers.price_for_ref("deepseek-flash", env)["price_in"], 2.0)
        self.assertEqual(providers.price_for_ref("nope-model", env)["price_in"],
                         providers.FALLBACK_PRICE["price_in"])

    def test_local_endpoint_empty_key_ok(self):
        env = self._env({"loc": {"label": "本地", "base_url": "http://127.0.0.1:8000/v1",
                                 "api_key": "", "models": ["qwen4"], "last_model": ""}})
        cat = {c["ref"]: c for c in providers.model_catalog(env)}
        self.assertTrue(cat["loc/qwen4"]["has_key"])                 # 本地回环放行空 key
        r = providers.resolve_model("loc/qwen4", env)
        self.assertEqual(r["api_key"], "")
        # 非本地端点空 key 仍然不行
        env2 = self._env({"r": {"label": "r", "base_url": "https://x/v1",
                                "api_key": "", "models": ["m1"], "last_model": ""}})
        cat2 = {c["ref"]: c for c in providers.model_catalog(env2)}
        self.assertFalse(cat2["r/m1"]["has_key"])
        self.assertFalse(providers.endpoint_key_ok(providers.load_endpoints(env2)["r"]))


def _tmp_env_file():
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".env")
    os.close(fd)
    return path

class TestCritique31(unittest.TestCase):
    _run = _Harness._run

    def setUp(self):
        # 别去网络上探上下文窗口（假端点会等 DNS 超时）
        import os
        self._old_ctx = os.environ.get("CICI_CONTEXT_WINDOW")
        os.environ["CICI_CONTEXT_WINDOW"] = "128000"
        self.addCleanup(self._restore_ctx)

    def _restore_ctx(self):
        import os
        if self._old_ctx is None:
            os.environ.pop("CICI_CONTEXT_WINDOW", None)
        else:
            os.environ["CICI_CONTEXT_WINDOW"] = self._old_ctx

    def test_prepare_ok_for_endpoint_only_user(self):
        """只有 CICI_ENDPOINTS + CICI_MODEL=relay-a/…（没有任何官方 key）也能 prepare 成功。"""
        env = {"CICI_ENDPOINTS": json.dumps(_eps()), "CICI_MODEL": "relay-a/m9"}
        rc, events, llms, _k = self._run('{"type":"exit"}\n', env)
        self.assertEqual(rc, 0)
        fatal = [e for e in events if e.get("kind") == "fatal"]
        self.assertEqual(fatal, [])
        ready = next(e for e in events if e.get("kind") == "ready")
        self.assertEqual(ready["model"], "relay-a/m9")
        self.assertEqual(ready["endpoint"], "relay-a")
        self.assertEqual(ready["endpoint_label"], "relay-A")
        # 目录随 ready 下发
        cat = {c["ref"]: c for c in ready["models"]}
        self.assertIn("relay-a/m9", cat)
        self.assertEqual(cat["relay-a/m9"]["label"], "relay-A")
        self.assertTrue(cat["relay-a/m9"]["has_key"])
        self.assertEqual(cat["deepseek-flash"]["label"], "DeepSeek 官方")
        self.assertFalse(cat["deepseek-flash"]["has_key"])      # 没有 DEEPSEEK_API_KEY
        self.assertEqual(cat["deepseek-flash"]["family"], "deepseek")
        self.assertEqual(cat["deepseek-flash"]["price_in"], 2.0)
        self.assertEqual(cat["deepseek-flash"]["context"], 128000)

    def test_model_changed_event_carries_endpoint_label(self):
        eps = {"relay-a": {"label": "minimax 中转", "base_url": "https://a.example/v1",
                           "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"], "last_model": ""}}
        env = {"CICI_ENDPOINTS": json.dumps(eps), "DEEPSEEK_API_KEY": "sk-main-123456"}
        rc, events, _llms, _k = self._run(
            '{"type":"model","name":"relay-a/m9"}\n{"type":"exit"}\n', env)
        self.assertEqual(rc, 0)
        mc = [e for e in events if e.get("kind") == "model_changed"]
        self.assertEqual(len(mc), 1)
        self.assertEqual(mc[0]["data"]["model"], "relay-a/m9")
        self.assertEqual(mc[0]["data"]["endpoint"], "relay-a")
        self.assertEqual(mc[0]["data"]["endpoint_label"], "minimax 中转")
        status = [e["data"]["text"] for e in events if e.get("kind") == "status"]
        self.assertIn("模型已切换：（minimax 中转）m9", status)

    def test_model_rejected_emits_no_model_changed(self):
        env = {"DEEPSEEK_API_KEY": "sk-main-123456",
               "CICI_ENDPOINTS": json.dumps(_eps())}
        rc, events, _llms, _k = self._run(
            '{"type":"model","name":"glm-5.4"}\n{"type":"exit"}\n', env)
        self.assertEqual(rc, 0)
        self.assertFalse([e for e in events if e.get("kind") == "model_changed"])
        status = [e["data"]["text"] for e in events if e.get("kind") == "status"]
        self.assertTrue(any("切换失败" in t for t in status))

    def test_label_for_ref_and_platform_labels(self):
        env = {"CICI_ENDPOINTS": json.dumps(_eps()), "DEEPSEEK_API_KEY": "sk-main-123456",
               "GLM_API_KEY": "sk-glm-123456789"}
        self.assertEqual(providers.label_for_ref("relay-a/m9", env), ("relay-a", "relay-A"))
        self.assertEqual(providers.label_for_ref("deepseek-flash", env), (None, "DeepSeek 官方"))
        # 有 GLM 官方 key → 走智谱官方
        self.assertEqual(providers.label_for_ref("glm-5.4", env), (None, "智谱 GLM 官方"))
        # 没有 KIMI key → 走百炼聚合
        self.assertEqual(providers.label_for_ref("kimi-k3.1-pro", env), (None, "阿里云百炼"))
        self.assertEqual(providers.PLATFORM_LABELS["minimax"], "MiniMax 官方")

    def test_catalog_uses_canonical_model_and_has_key(self):
        env = {"CICI_ENDPOINTS": json.dumps(_eps()), "MINIMAX_API_KEY": "sk-mm-12345678"}
        os.environ.pop("CICI_CONTEXT_WINDOW", None)   # 目录尊重 CICI_CONTEXT_WINDOW 优先级：这里去掉再看表值
        with mock.patch.object(providers, "detect_context", return_value=None):
            cat = {c["ref"]: c for c in providers.model_catalog(env)}
        self.assertEqual(cat["MiniMax-M4"]["label"], "MiniMax 官方")
        self.assertTrue(cat["MiniMax-M4"]["has_key"])
        self.assertEqual(cat["MiniMax-M4"]["context"], 200000)
        self.assertEqual(cat["MiniMax-M4"]["family"], "minimax")
        os.environ["CICI_CONTEXT_WINDOW"] = "128000"
        # 未配 key 的端点模型：has_key False
        env2 = {"CICI_ENDPOINTS": json.dumps({"r2": {"label": "r2", "base_url": "https://x/v1",
                                                     "api_key": "", "models": ["m1"],
                                                     "last_model": ""}})}
        with mock.patch.object(providers, "detect_context", return_value=None):
            cat2 = {c["ref"]: c for c in providers.model_catalog(env2)}
        self.assertFalse(cat2["r2/m1"]["has_key"])

    def test_spec_provider_schema_has_endpoint_and_label(self):
        spec = bridge_mod.tools.SPEC_PROVIDER["function"]
        props = spec["parameters"]["properties"]
        for k in ("action", "endpoint", "label", "base_url", "api_key", "model"):
            self.assertIn(k, props)
        self.assertIn("action=delete", spec["description"])

    def test_provider_set_endpoint_keeps_default(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / ".env"
            envfile.write_var("CICI_MODEL", "deepseek-flash", p)
            env = {"DEEPSEEK_API_KEY": "sk-main-123456",
                   "CICI_MODEL": "deepseek-flash",
                   "CICI_ENDPOINTS": json.dumps(_eps())}
            s = bridge_mod.Session(_Harness._mk_args() if hasattr(_Harness, "_mk_args") else None) \
                if False else None
            # 直接用 Session + on_provider（避免 prepare 的 IO）
            from types import SimpleNamespace
            s = bridge_mod.Session(SimpleNamespace(
                workdir=".", model="deepseek-flash", multi=0, tag=None, task="",
                steps=None, cost=None, seconds=None, check=None, tools=None,
                in_place=False, reasoning_effort=None))
            s.env = env
            from unittest import mock
            with mock.patch.object(envfile, "env_path", lambda: p), \
                 mock.patch.object(bridge_mod.session.providers, "load_env",
                                   side_effect=lambda: envfile.read_configured(p)):
                with mock.patch.object(bridge_mod.session.providers, "list_models",
                                       return_value=["x1"]):
                    out = s.on_provider({"action": "set", "endpoint": "relay-new",
                                         "label": "我的中转", "base_url": "https://new.example/v1",
                                         "api_key": "sk-nnnnnnnnnnnn"})
            self.assertIn("已保存端点 relay-new", out)
            cfg = envfile.read_configured(p)
            self.assertEqual(cfg["CICI_MODEL"], "deepseek-flash")     # 默认没被抢走
            self.assertNotIn("CICI_DEFAULT_ENDPOINT", cfg)
            ep = providers.load_endpoints(cfg)["relay-new"]
            self.assertEqual(ep["label"], "我的中转")                  # label 可自定义


if __name__ == "__main__":
    unittest.main()
