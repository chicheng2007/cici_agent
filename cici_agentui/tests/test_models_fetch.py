"""models_fetch.fetch_models：GET /models 解析 / 过滤 / 错误（mock urlopen）。"""
from __future__ import annotations

import io
import json
import socket
import urllib.error

from agentui import models_fetch


class _Resp:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_models_parses_and_filters(monkeypatch):
    calls = []
    payload = {"data": [
        {"id": "m-chat"},
        {"id": "text-embedding-v3"},
        {"id": "m-chat"},          # 去重
        {"id": "tts-1"},
    ]}

    def fake_urlopen(req, timeout=None):
        calls.append((req, timeout))
        return _Resp(json.dumps(payload).encode())

    monkeypatch.setattr(models_fetch.urllib.request, "urlopen", fake_urlopen)
    ms = models_fetch.fetch_models("https://api.example.com/v1/", "sk-x")
    assert ms == ["m-chat"]
    req = calls[0][0]
    assert req.full_url == "https://api.example.com/v1/models"
    assert req.headers.get("Authorization") == "Bearer sk-x"
    all_ms = models_fetch.fetch_models("https://api.example.com/v1", "sk-x",
                                       chat_only=False)
    assert all_ms == ["m-chat", "text-embedding-v3", "tts-1"]


def test_fetch_models_401_raises_runtime_error(monkeypatch):
    err = urllib.error.HTTPError("https://x/v1/models", 401, "Unauthorized", {}, io.BytesIO(b""))
    monkeypatch.setattr(models_fetch.urllib.request, "urlopen",
                        lambda *a, **k: (_ for _ in ()).throw(err))
    try:
        models_fetch.fetch_models("https://x/v1", "bad")
        raise AssertionError("should raise")
    except RuntimeError as e:
        assert "key 无效" in str(e)


def test_fetch_models_timeout_raises_runtime_error(monkeypatch):
    monkeypatch.setattr(models_fetch.urllib.request, "urlopen",
                        lambda *a, **k: (_ for _ in ()).throw(socket.timeout("timed out")))
    try:
        models_fetch.fetch_models("https://x/v1", "k")
        raise AssertionError("should raise")
    except RuntimeError as e:
        assert "超时" in str(e)


def test_fetch_models_bad_json_or_shape_raises(monkeypatch):
    monkeypatch.setattr(models_fetch.urllib.request, "urlopen",
                        lambda *a, **k: _Resp(b"<html>nope</html>"))
    try:
        models_fetch.fetch_models("https://x/v1", "k")
        raise AssertionError("should raise")
    except RuntimeError as e:
        assert "JSON" in str(e)
    monkeypatch.setattr(models_fetch.urllib.request, "urlopen",
                        lambda *a, **k: _Resp(b'{"foo": 1}'))
    try:
        models_fetch.fetch_models("https://x/v1", "k")
        raise AssertionError("should raise")
    except RuntimeError as e:
        assert "data/models" in str(e)


def test_endpoint_url_policy(monkeypatch):
    assert models_fetch.check_endpoint_url("https://api.deepseek.com") is None
    assert models_fetch.check_endpoint_url("http://localhost:1234/v1") is None
    assert models_fetch.check_endpoint_url("http://127.0.0.1:8080/v1") is None
    bad = models_fetch.check_endpoint_url("http://relay.example.com/v1")
    assert bad and "拒绝明文 http" in bad
    assert "https://" in models_fetch.check_endpoint_url("ftp://x")
    # fetch_models 自己也会拒（不发请求）
    def boom(*a, **kw):
        raise AssertionError("不该发请求")
    monkeypatch.setattr(models_fetch.urllib.request, "urlopen", boom)
    try:
        models_fetch.fetch_models("http://relay.example.com/v1", "sk-abcdef123456")
        raise AssertionError("应该拒绝")
    except RuntimeError as exc:
        assert "拒绝明文 http" in str(exc) and "sk-abcdef123456" not in str(exc)


def test_redact_and_host_helpers():
    assert models_fetch.url_host("https://Relay.Example.com/v1") == "relay.example.com"
    assert models_fetch.url_host("not a url") == ""
    out = models_fetch.redact("Bearer sk-abcdef123456 " + "z" * 40)
    assert "sk-abcdef123456" not in out and "z" * 40 not in out
