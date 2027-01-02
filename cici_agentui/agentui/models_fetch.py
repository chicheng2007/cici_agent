"""GET {base_url}/models → 模型 id 列表（/login 自动拉取用；失败抛 RuntimeError）。"""
from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

LOCAL_HTTP_HOSTS = ("localhost", "127.0.0.1", "::1")


def url_host(url: str) -> str:
    """取 URL 的 host（小写；解析失败返回空串）。"""
    try:
        return (urllib.parse.urlparse(str(url or "").strip()).hostname or "").lower()
    except Exception:
        return ""


def check_endpoint_url(url: str) -> str | None:
    """端点 URL 策略（凭证发出边界）：允许返回 None，否则返回中文原因。
    只允许 https://；http:// 仅限 localhost / 127.0.0.1 / ::1（或环境 CICI_ALLOW_INSECURE_HTTP=1）。"""
    import os
    u = str(url or "").strip()
    if not u:
        return "base_url 为空"
    low = u.lower()
    if not low.startswith(("http://", "https://")):
        return "Base URL 须以 https:// 开头（本地端点可用 http://localhost / http://127.0.0.1）"
    if low.startswith("https://"):
        return None
    if str(os.environ.get("CICI_ALLOW_INSECURE_HTTP") or "").strip().lower() in ("1", "true", "yes", "on"):
        return None
    host = url_host(u)
    if host in LOCAL_HTTP_HOSTS:
        return None
    return (f"拒绝明文 http 端点（host={host or '?'}）：API key 会以明文发出。"
            "请改 https://；本地调试用 localhost / 127.0.0.1")


def redact(text: str, *, limit: int = 300) -> str:
    """错误文本脱敏：Bearer … / sk-… / ≥32 位长串 → ***。"""
    s = str(text or "")
    s = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}", r"\1***", s)
    s = re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "sk-***", s)
    s = re.sub(r"\b[A-Za-z0-9_\-]{32,}\b", "***", s)
    return s[:limit]

_NON_CHAT_HINTS = (
    "embed", "embedding", "tts", "asr", "rerank", "whisper", "wanx",
    "paraformer", "cosyvoice", "stable-diffusion", "dall-e", "dalle",
    "moderation", "transcribe", "sensevoice",
)


def _is_chat_model(model_id: str) -> bool:
    low = str(model_id or "").lower()
    return not any(h in low for h in _NON_CHAT_HINTS)


def fetch_models(base_url: str, api_key: str, *, timeout: float = 8.0,
                 chat_only: bool = True) -> list[str]:
    """GET {base_url}/models → id 列表；失败抛 RuntimeError（带一句原因）。"""
    base = str(base_url or "").strip().rstrip("/")
    if not base:
        raise RuntimeError("缺少 base_url")
    bad = check_endpoint_url(base)
    if bad:
        raise RuntimeError(bad)
    url = base + "/models"
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {str(api_key or '').strip()}",
                      "Accept": "application/json",
                      "User-Agent": "agentui-models"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        code = int(getattr(e, "code", 0) or 0)
        if code in (401, 403):
            raise RuntimeError(f"key 无效或无权限（HTTP {code}）") from e
        if code == 404:
            raise RuntimeError("该端点不支持 /models（HTTP 404）") from e
        raise RuntimeError(f"HTTP {code}：{getattr(e, 'reason', '')}") from e
    except (socket.timeout, TimeoutError) as e:
        raise RuntimeError(f"请求超时（{timeout:g}s）") from e
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise RuntimeError(f"请求超时（{timeout:g}s）") from e
        raise RuntimeError(f"连接失败：{redact(str(reason))}") from e
    except OSError as e:
        raise RuntimeError(f"连接失败：{e}") from e
    try:
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        obj = json.loads(text)
    except (ValueError, TypeError) as e:
        raise RuntimeError(f"响应不是合法 JSON：{e}") from e
    items = None
    if isinstance(obj, dict):
        items = obj.get("data")
        if not isinstance(items, list):
            items = obj.get("models")
    elif isinstance(obj, list):
        items = obj
    if not isinstance(items, list):
        raise RuntimeError("响应里没有 data/models 列表")
    out: list[str] = []
    for it in items:
        mid = ""
        if isinstance(it, str):
            mid = it.strip()
        elif isinstance(it, dict):
            mid = str(it.get("id") or it.get("name") or "").strip()
        if not mid or mid in out:
            continue
        if chat_only and not _is_chat_model(mid):
            continue
        out.append(mid)
    return out
