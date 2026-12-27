"""GET {base_url}/models → 模型 id 列表（/login 自动拉取用；失败抛 RuntimeError）。"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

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
        raise RuntimeError(f"连接失败：{reason}") from e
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
