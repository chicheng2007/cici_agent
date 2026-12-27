"""providers.list_models：GET /models 解析 / 过滤 / 错误映射（mock urlopen）。"""
from __future__ import annotations

import io
import json
import socket
import unittest
import urllib.error
from unittest import mock

from cici import providers


class _Resp:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestListModels(unittest.TestCase):
    def test_filters_non_chat_and_accepts_variants(self):
        payload = {"data": [
            {"id": "deepseek-chat"},
            {"id": "text-embedding-v3"},
            {"id": "cosyvoice-v1"},
            {"id": "deepseek-reasoner"},
        ]}
        with mock.patch.object(providers.urllib.request, "urlopen",
                               return_value=_Resp(json.dumps(payload).encode())) as m:
            ms = providers.list_models("https://api.example.com/v1/", "sk-x")
        self.assertEqual(ms, ["deepseek-chat", "deepseek-reasoner"])
        req = m.call_args[0][0]
        self.assertEqual(req.full_url, "https://api.example.com/v1/models")
        self.assertEqual(req.headers.get("Authorization"), "Bearer sk-x")
        with mock.patch.object(providers.urllib.request, "urlopen",
                               return_value=_Resp(json.dumps(payload).encode())):
            all_ms = providers.list_models("https://api.example.com/v1", "sk-x",
                                           chat_only=False)
        self.assertEqual(all_ms, ["deepseek-chat", "text-embedding-v3",
                                  "cosyvoice-v1", "deepseek-reasoner"])
        alt = {"models": [{"name": "m-a"}, {"id": "m-b"}, "m-c"]}
        with mock.patch.object(providers.urllib.request, "urlopen",
                               return_value=_Resp(json.dumps(alt).encode())):
            self.assertEqual(providers.list_models("https://x/v1", "k"),
                             ["m-a", "m-b", "m-c"])

    def test_401_maps_to_key_error(self):
        err = urllib.error.HTTPError("https://x/v1/models", 401, "Unauthorized", {}, io.BytesIO(b""))
        with mock.patch.object(providers.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(providers.ProviderError) as cm:
                providers.list_models("https://x/v1", "bad")
        self.assertIn("key 无效", str(cm.exception))

    def test_timeout_maps_to_error(self):
        with mock.patch.object(providers.urllib.request, "urlopen",
                               side_effect=socket.timeout("timed out")):
            with self.assertRaises(providers.ProviderError) as cm:
                providers.list_models("https://x/v1", "k")
        self.assertIn("超时", str(cm.exception))

    def test_bad_json_maps_to_error(self):
        with mock.patch.object(providers.urllib.request, "urlopen",
                               return_value=_Resp(b"<html>oops</html>")):
            with self.assertRaises(providers.ProviderError) as cm:
                providers.list_models("https://x/v1", "k")
        self.assertIn("JSON", str(cm.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
