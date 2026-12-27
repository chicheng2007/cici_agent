"""模型供应商 / 密钥 / 上下文窗口 / 价格知识；无 CLI 依赖，cli 与 drivers 都可 import。"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from pathlib import Path

#: 项目根（ctf/）。打包成单 exe 后  在临时解压目录里，算不出真正的根，
#: 所以优先读环境变量（桌面端会把它指到用户数据目录）。
ROOT = Path(os.environ.get("CICI_ROOT") or Path(__file__).resolve().parent.parent)


class ProviderError(RuntimeError):
    """供应商端点调用失败（拉模型列表 / 鉴权 / 网络）。"""


def env_bool(name: str, default: bool) -> bool:
    """环境变量优先解析 bool；没设 / 非法就用 default。

    这样把 replay_reasoning 默认改成 True 后，仍可用 CICI_REPLAY_REASONING=0 关掉。
    """
    raw = str(os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    return default


#: 元 / 百万 token。官方价目（2026-12-08 查）。隐式缓存命中按输入单价 20% 计。
MODEL_PRICES = {
    "deepseek-flash": dict(price_in=2.0, price_in_cached=0.04, price_out=8.0),
    "deepseek-v4-pro": dict(price_in=9.0, price_in_cached=0.30, price_out=27.0),
    "qwen4-max": dict(price_in=10.0, price_in_cached=2.0, price_out=30.0),
    "kimi-k3.1-pro": dict(price_in=10.0, price_in_cached=2.0, price_out=30.0),
    # glm-5.4 在百炼公开文档里查不到单价（只控制台可见），按 qwen4-max 保守折算
    "glm-5.4": dict(price_in=10.0, price_in_cached=2.0, price_out=30.0),
}
FALLBACK_PRICE = dict(price_in=10.0, price_in_cached=2.0, price_out=30.0)

#: 各模型上下文窗口（估 token 触发压缩用）；没列出的按 128k
CONTEXT_TOKENS = {
    "deepseek-flash": 128_000,
    "deepseek-v4-pro": 128_000,
    "qwen4-max": 128_000,
    "glm-5.4": 128_000,
    "kimi-k3.1-pro": 256_000,
    "MiniMax-M4": 200_000,
}

#: 每个 provider 需要的环境变量名（报错时直接告诉用户填哪个）
NEEDED_VARS = {
    "deepseek": ["DEEPSEEK_API_KEY", "CICI_API_KEY"],
    "bailian": ["QWEN_API_KEY"],
}

BASES = {
    "deepseek": "https://api.deepseek.com",
    "bailian": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "glm": "https://open.bigmodel.cn/api/paas/v4",
    "kimi": "https://api.moonshot.cn/v1",
    "minimax": "https://api.minimaxi.com/v1",
}


def load_env() -> dict[str, str]:
    """合并环境变量与 .env 文件。

    优先级：**真实环境变量 > .env 文件**（12-factor）。
    这样 CI/CD 注入的 secret 能直接生效，本地开发用 .env 兜底。
    """
    env: dict[str, str] = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items()
                if k in env or k.endswith("_API_KEY") or k.startswith("CICI_")})
    return env


def is_placeholder_key(value: str | None) -> bool:
    """看起来是示例占位符而不是真 key：空 / 全是 x / 含 <…> / your- / sk-xxx… / 重复字符。"""
    v = str(value or "").strip()
    if not v:
        return True
    low = v.lower()
    if low in ("sk-xxxxxxxx", "sk-xxx", "xxx", "changeme") or set(low) <= {"x", "-", "0", "1"}:
        return True
    if "<" in v or ">" in v or low.startswith(("your", "sk-xxx", "replace")):
        return True
    return False


def key_for(provider: str, env: dict[str, str]) -> str:
    """按 provider 取 key。

    优先级：**前端填的 CICI_API_KEY** > .env 里的具体 provider key。
    桌面端把 key 通过环境变量传进来，不落盘、不改用户的 .env。
    占位符（`sk-xxxxxxxx` / `<...>` / `your-...` 等）视为未填，返回空串。
    """
    override = (env.get("CICI_API_KEY") or "").strip()
    if override and not is_placeholder_key(override):
        return override
    k = _provider_key(provider, env)
    return "" if is_placeholder_key(k) else k


def _provider_key(provider: str, env: dict[str, str]) -> str:
    if provider == "deepseek":
        for k in (env.get("DEEPSEEK_API_KEY"), env.get("CICI_API_KEY")):
            if k and not is_placeholder_key(k):
                return k
        return ""
    if provider == "bailian":
        k = env.get("QWEN_API_KEY", "")
    else:
        k = env.get(f"{provider.upper()}_API_KEY", "")
    return "" if is_placeholder_key(k) else k


def provider_of(model: str, env: dict | None = None) -> str:
    """前缀路由：有对应官方 key 才直连，没有就回退百炼（老行为不变）。"""
    m = str(model).lower()
    e = env or {}
    if m.startswith("deepseek-"):
        return "deepseek"
    if m.startswith("glm-") and e.get("GLM_API_KEY"):
        return "glm"
    if (m.startswith("kimi-") or m.startswith("moonshot")) and e.get("KIMI_API_KEY"):
        return "kimi"
    if m.startswith("minimax") and e.get("MINIMAX_API_KEY"):
        return "minimax"
    return "bailian"


def base_url_for(provider: str, env: dict) -> str:
    """CICI_BASE_URL（自定义端点）优先，否则 BASES[provider]。"""
    return (env.get("CICI_BASE_URL") or "").strip().rstrip("/") or BASES[provider]


def thinking_supported(provider: str) -> bool:
    """只有 DeepSeek / 智谱 GLM 认 `thinking: {type: enabled}`（其余兼容端点会 400）。"""
    return provider in ("deepseek", "glm")


_NON_CHAT_HINTS = (
    "embed", "embedding", "tts", "asr", "rerank", "whisper", "wanx",
    "paraformer", "cosyvoice", "stable-diffusion", "dall-e", "dalle",
    "moderation", "transcribe", "sensevoice",
)


def _is_chat_model(model_id: str) -> bool:
    low = str(model_id or "").lower()
    return not any(h in low for h in _NON_CHAT_HINTS)


def list_models(base_url: str, api_key: str, *, timeout: float = 10.0,
                chat_only: bool = True) -> list[str]:
    """GET {base_url}/models（Bearer）→ data[].id（也容忍 {"models":[{"id"|"name": …}]}）。

    chat_only：过滤明显的非聊天模型（embed/embedding/tts/asr/rerank/whisper/
    wanx/paraformer/cosyvoice/stable-diffusion/dall-e…），百炼一个 key 会返回上百个。
    失败抛 ProviderError（带状态码 / 提示检查 key 与 base_url）。
    """
    base = str(base_url or "").strip().rstrip("/")
    if not base:
        raise ProviderError("缺少 base_url（检查 .env 的 CICI_BASE_URL 或传入 base_url）")
    url = base + "/models"
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {str(api_key or '').strip()}",
                      "Accept": "application/json",
                      "User-Agent": "cici-providers"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        code = int(getattr(e, "code", 0) or 0)
        if code in (401, 403):
            raise ProviderError(f"key 无效或无权限（HTTP {code}）；检查 api_key 与 base_url") from e
        if code == 404:
            raise ProviderError("该端点不支持 /models（HTTP 404）；检查 base_url（是否漏了 /v1）") from e
        raise ProviderError(f"HTTP {code}：{getattr(e, 'reason', '')}；检查 key 与 base_url") from e
    except (socket.timeout, TimeoutError) as e:
        raise ProviderError(f"请求超时（{timeout:g}s）；检查网络与 base_url") from e
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise ProviderError(f"请求超时（{timeout:g}s）；检查网络与 base_url") from e
        raise ProviderError(f"连接失败：{reason}；检查 base_url") from e
    except OSError as e:
        raise ProviderError(f"连接失败：{e}") from e
    try:
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        obj = json.loads(text)
    except (ValueError, TypeError) as e:
        raise ProviderError(f"响应不是合法 JSON：{e}") from e
    items = None
    if isinstance(obj, dict):
        items = obj.get("data")
        if not isinstance(items, list):
            items = obj.get("models")
    elif isinstance(obj, list):
        items = obj
    if not isinstance(items, list):
        raise ProviderError("响应里没有 data/models 列表（检查 base_url 是否为 OpenAI 兼容端点）")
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
