"""#31 复核意见（评审评论 2027-01-02T12:25）：准备阶段 / 就绪事件 / 切换事件 / 目录标签。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cici import envfile, providers
from cici.cli import bridge as bridge_mod

from cli.test_bridge import TestBridgeModelSwitch as _Harness


def _eps():
    return {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                        "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"], "last_model": ""}}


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
        cat = {c["ref"]: c for c in providers.model_catalog(env)}
        self.assertEqual(cat["MiniMax-M4"]["label"], "MiniMax 官方")
        self.assertTrue(cat["MiniMax-M4"]["has_key"])
        self.assertEqual(cat["MiniMax-M4"]["context"], 200000)
        self.assertEqual(cat["MiniMax-M4"]["family"], "minimax")
        # 未配 key 的端点模型：has_key False
        env2 = {"CICI_ENDPOINTS": json.dumps({"r2": {"label": "r2", "base_url": "https://x/v1",
                                                     "api_key": "", "models": ["m1"],
                                                     "last_model": ""}})}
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
