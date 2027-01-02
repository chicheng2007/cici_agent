"""模型供应商 / 密钥 / 上下文窗口 / 价格知识；无 CLI 依赖，cli 与 drivers 都可 import。"""
from __future__ import annotations

import json
import os
import re
import socket
import threading
import urllib.parse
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

#: 上下文窗口兜底（没配环境变量、不在表里、端点也探不到时）
CONTEXT_WINDOW_FALLBACK = 128_000
#: 探测值打折：压缩器的 chars/3.2 估算对中文 / hex 偏低，留余量
CONTEXT_DETECT_MARGIN = 0.8
_CTX_CACHE: dict[tuple[str, str], int | None] = {}
_CTX_CACHE_LOCK = threading.Lock()


def _ctx_json(url: str, api_key: str, timeout: float = 3.0) -> dict | None:
    try:
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {str(api_key or '').strip()}",
            "Accept": "application/json",
            "User-Agent": "cici-providers"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            obj = json.loads(resp.read().decode("utf-8", "replace"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _pos_int(v) -> int:
    try:
        n = int(v or 0)
    except (TypeError, ValueError):
        return 0
    return n if n > 0 else 0


def detect_context(base_url: str, api_key: str, model: str, *,
                   timeout: float = 3.0) -> int | None:
    """向端点探测模型上下文窗口（失败静默返回 None）：

    - `GET {base}/models`：`data[].context_length` / `max_model_len` / `context_window` / `meta.n_ctx`
    - `GET {root}/props`：`default_generation_settings.n_ctx`（llama.cpp；root = base 去掉 /v1）
    - `GET {root}/health`：`max_context`（Basalt）
    """
    base = str(base_url or "").strip().rstrip("/")
    model = str(model or "")
    if not base or not model:
        return None
    obj = _ctx_json(base + "/models", api_key, timeout)
    for it in (obj or {}).get("data") or []:
        if not isinstance(it, dict) or it.get("id") != model:
            continue
        meta = it.get("meta") if isinstance(it.get("meta"), dict) else {}
        n = _pos_int(it.get("context_length") or it.get("max_model_len")
                     or it.get("context_window") or meta.get("n_ctx"))
        if n:
            return n
    root = base[:-3] if base.endswith("/v1") else base
    if root != base:
        props = _ctx_json(root + "/props", api_key, timeout)
        gen = (props or {}).get("default_generation_settings") if isinstance(props, dict) else None
        n = _pos_int(gen.get("n_ctx") if isinstance(gen, dict) else None)
        if n:
            return n
        health = _ctx_json(root + "/health", api_key, timeout)
        n = _pos_int(health.get("max_context") if isinstance(health, dict) else None)
        if n:
            return n
    return None


def clear_context_cache() -> None:
    with _CTX_CACHE_LOCK:
        _CTX_CACHE.clear()


def context_window_for(model: str, base_url: str = "", api_key: str = "", *,
                       detect: bool = True, timeout: float = 3.0) -> int:
    """上下文窗口（估 token 触发压缩用）：显式 env → 查表 → 端点探测(×0.8) → 兜底 128K。

    优先级：`CICI_CONTEXT_WINDOW`（手工兜底，最高）> `CONTEXT_TOKENS` 表（已知云模型）>
    探测端点（按 (base_url, model) 缓存，失败也缓存，静默）> `CONTEXT_WINDOW_FALLBACK`。
    """
    raw = str(os.environ.get("CICI_CONTEXT_WINDOW") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    model = str(model or "")
    canon = canonical_model(model)
    if canon in CONTEXT_TOKENS:
        return int(CONTEXT_TOKENS[canon])
    base = str(base_url or "").strip().rstrip("/")
    if not detect or not base or not model:
        return CONTEXT_WINDOW_FALLBACK
    key = (base, model)
    with _CTX_CACHE_LOCK:
        if key in _CTX_CACHE:
            cached = _CTX_CACHE[key]
            hit = True
        else:
            cached, hit = None, False
    if not hit:
        cached = detect_context(base, api_key, model, timeout=timeout)
        with _CTX_CACHE_LOCK:
            _CTX_CACHE[key] = cached
    if cached:
        return max(1, int(cached * CONTEXT_DETECT_MARGIN))
    return CONTEXT_WINDOW_FALLBACK


# ---------- 厂家模型名归一 + 能力查表（#31 P2） ----------
#: 中转常见 `vendor/model`、大小写差异 → 归一到 CONTEXT_TOKENS / MODEL_PRICES 的键
def canonical_model(model: str) -> str:
    """模型名归一：去 `vendor/` 前缀、去空格、转小写；能对上表键就返回表键原名。"""
    raw = str(model or "").strip()
    if "/" in raw and not raw.startswith(("http://", "https://")):
        raw = raw.rsplit("/", 1)[-1]
    raw = raw.strip()
    low = raw.lower()
    table = {k.lower(): k for k in list(MODEL_PRICES) + list(CONTEXT_TOKENS)}
    if low in table:
        return table[low]
    return low


def family_of(model: str) -> str:
    """厂家家族：deepseek / glm / kimi / minimax / qwen / ''。"""
    m = canonical_model(model).lower()
    for fam, prefixes in (
        ("deepseek", ("deepseek",)),
        ("glm", ("glm", "chatglm")),
        ("kimi", ("kimi", "moonshot")),
        ("minimax", ("minimax",)),
        ("qwen", ("qwen", "qwq")),
    ):
        if any(m.startswith(p) for p in prefixes):
            return fam
    return ""


def price_for(model: str) -> dict:
    """按归一后的模型名查价（MODEL_PRICES）；查不到 FALLBACK_PRICE。"""
    return MODEL_PRICES.get(canonical_model(model), FALLBACK_PRICE)


# ---------- 端点级 / 逐模型能力声明（#31 追评：本地/中转模型窗口与价格） ----------
def _pos_num(v) -> int | None:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _num_or_none(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f >= 0 else None


def is_local_endpoint(base_url: str) -> bool:
    """base_url 是否指向本机回环（本地服务通常不需要 key）。"""
    return url_host(base_url) in LOCAL_HTTP_HOSTS


def endpoint_model_spec(ep: dict, model: str) -> dict:
    """端点 `models` 里该模型的逐模型能力声明（{"name": …, "context_window": …, …}）。"""
    return (ep.get("model_specs") or {}).get(str(model or "").strip()) or {}


def endpoint_key_ok(ep: dict) -> bool:
    """端点可用判据：有真 key；或 base_url 是本机回环（本地服务放行空 key）。"""
    key = str(ep.get("api_key") or "")
    if key and not is_placeholder_key(key):
        return True
    return is_local_endpoint(ep.get("base_url") or "")


def context_window_for_ref(ref: str, env: dict | None = None, *, base_url: str = "",
                           api_key: str = "", detect: bool = True,
                           timeout: float = 3.0) -> tuple[int, str]:
    """模型引用 → (上下文窗口, 来源)。

    优先级：逐模型声明 > 端点声明 > `CICI_CONTEXT_WINDOW` > `CONTEXT_TOKENS` 表 >
    端点探测(×0.8) > 128K 兜底。来源 ∈ declared / env / table / detect / fallback。
    """
    env = env if env is not None else load_env()
    eid, model = parse_model_ref(ref)
    eps = load_endpoints(env)
    if eid and eid in eps:
        ep = eps[eid]
        for src in (endpoint_model_spec(ep, model), ep):
            n = _pos_num(src.get("context_window"))
            if n:
                return n, "declared"
        win = context_window_for(model, ep.get("base_url") or base_url,
                                 ep.get("api_key") or api_key, detect=detect, timeout=timeout)
        return win, _context_source(model, win, env)
    win = context_window_for(model, base_url, api_key, detect=detect, timeout=timeout)
    return win, _context_source(model, win, env)


def _context_source(model: str, win: int, env: dict) -> str:
    raw = str(env.get("CICI_CONTEXT_WINDOW") or os.environ.get("CICI_CONTEXT_WINDOW") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return "env"
    if canonical_model(model) in CONTEXT_TOKENS:
        return "table"
    return "detect" if win != CONTEXT_WINDOW_FALLBACK else "fallback"


def _price_source(ref: str, env: dict, model: str) -> str:
    """价格来源：declared（逐模型/端点声明）/ table / fallback。"""
    eid, _m = parse_model_ref(ref)
    if eid:
        ep = load_endpoints(env).get(eid)
        if ep is not None:
            for src in (endpoint_model_spec(ep, model), ep):
                if _num_or_none(src.get("price_in")) is not None \
                        and _num_or_none(src.get("price_out")) is not None:
                    return "declared"
    return "table" if canonical_model(model) in MODEL_PRICES else "fallback"


def price_for_ref(ref: str, env: dict | None = None) -> dict:
    """模型引用 → 价格表（price_in / price_in_cached / price_out）。

    优先级：逐模型声明 > 端点声明 > `MODEL_PRICES` 表 > FALLBACK_PRICE。
    """
    env = env if env is not None else load_env()
    eid, model = parse_model_ref(ref)
    if eid:
        ep = load_endpoints(env).get(eid)
        if ep is not None:
            for src in (endpoint_model_spec(ep, model), ep):
                pi = _num_or_none(src.get("price_in"))
                po = _num_or_none(src.get("price_out"))
                if pi is not None and po is not None:
                    pc = _num_or_none(src.get("price_in_cached"))
                    return dict(price_in=pi, price_in_cached=(pi if pc is None else pc), price_out=po)
    return price_for(model)


def thinking_for(provider: str, model: str = "") -> bool:
    """是否发 DeepSeek 风格 thinking 字段：能认出模型家族就按家族（unknown 退回 provider 判断）。"""
    fam = family_of(model) if model else ""
    if fam:
        return fam in ("deepseek", "glm")
    return thinking_supported(provider)


# ---------- 防串 key（#31 P3）：host ↔ key ----------
#: 各家官方 key 变量 → 官方 host（官方 key 只该发到官方 host；中转请用它自己的 key）
VENDOR_KEY_HOSTS = (
    ("DEEPSEEK_API_KEY", "api.deepseek.com"),
    ("QWEN_API_KEY", "dashscope.aliyuncs.com"),
    ("GLM_API_KEY", "open.bigmodel.cn"),
    ("KIMI_API_KEY", "api.moonshot.cn"),
    ("MINIMAX_API_KEY", "api.minimaxi.com"),
)


def check_key_host(base_url: str, api_key: str, env: dict | None = None) -> None:
    """请求前断言：官方 key 不许发到非官方 host（除非 CICI_ALLOW_CROSS=1）。违规抛 ProviderError。"""
    env = env if env is not None else load_env()
    if env_bool("CICI_ALLOW_CROSS", False):
        return
    key = str(api_key or "").strip()
    if not key or is_placeholder_key(key):
        return
    host = url_host(base_url)
    if not host:
        return
    for var, official in VENDOR_KEY_HOSTS:
        v = str(env.get(var) or "").strip()
        if not v or is_placeholder_key(v) or v != key:
            continue
        if host == official or host.endswith("." + official):
            return
        raise ProviderError(
            f"拒绝跨站发送密钥：这个 api_key 是 {var} 的官方 key，但 base_url 指向 {host}"
            f"（官方 host 是 {official}）。中转站请用它自己的 key；确认要发请设 CICI_ALLOW_CROSS=1")


#: 允许明文 http 的主机（仅本机调试用；其余一律 https）
LOCAL_HTTP_HOSTS = ("localhost", "127.0.0.1", "::1")


def url_host(url: str) -> str:
    """取 URL 的 host（小写；解析失败返回空串）。"""
    try:
        return (urllib.parse.urlparse(str(url or "").strip()).hostname or "").lower()
    except Exception:
        return ""


def check_endpoint_url(url: str) -> str | None:
    """端点 URL 策略（凭证发出边界）：允许返回 None，否则返回中文原因。

    - 只允许 `https://`；
    - `http://` 仅限 localhost / 127.0.0.1 / ::1（本地自签 / 本地端口）；
    - 显式 `CICI_ALLOW_INSECURE_HTTP=1` 才放开任意 http（文档里写明风险）。
    """
    u = str(url or "").strip()
    if not u:
        return "base_url 为空"
    low = u.lower()
    if not low.startswith(("http://", "https://")):
        return "base_url 须以 https:// 开头（本地端点可用 http://localhost / http://127.0.0.1）"
    if low.startswith("https://"):
        return None
    if env_bool("CICI_ALLOW_INSECURE_HTTP", False):
        return None
    host = url_host(u)
    if host in LOCAL_HTTP_HOSTS:
        return None
    return (f"拒绝明文 http 端点（host={host or '?'}）：API key 会以明文发出。"
            "请改 https://；本地调试用 localhost / 127.0.0.1，或显式设 CICI_ALLOW_INSECURE_HTTP=1")


_SECRET_PATTERNS = (
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"), r"\1***"),
    (re.compile(r"sk-[A-Za-z0-9_\-]{6,}"), "sk-***"),
    (re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"), "***"),
)


def redact(text: str, *, limit: int = 400) -> str:
    """把错误文本里像密钥的片段（Bearer … / sk-… / ≥32 位长串）替换成 *** 并截断。"""
    s = str(text or "")
    for pat, rep in _SECRET_PATTERNS:
        s = pat.sub(rep, s)
    return s[:limit]


# ---------- 多端点（CICI_ENDPOINTS）：站点升为一等公民（#31 P1） ----------
ENDPOINTS_VAR = "CICI_ENDPOINTS"


def load_endpoints(env: dict | None = None) -> dict[str, dict]:
    """读 `CICI_ENDPOINTS`（JSON）：`{id: {label, base_url, api_key, models: [...], last_model}}`。

    解析失败 / 非对象一律当空（不抛），字段缺失给默认值。
    """
    env = env if env is not None else load_env()
    raw = str(env.get(ENDPOINTS_VAR) or "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(obj, dict):
        return {}
    out: dict[str, dict] = {}
    for k, v in obj.items():
        if not isinstance(v, dict):
            continue
        eid = str(k).strip()
        if not eid:
            continue
        raw_models = v.get("models") if isinstance(v.get("models"), list) else []
        models: list[str] = []
        specs: dict[str, dict] = {}
        for x in raw_models:
            if isinstance(x, dict):                      # {"name": "qwen4", "context_window": …}
                name = str(x.get("name") or "").strip()
                if not name:
                    continue
                models.append(name)
                spec = {kk: x[kk] for kk in ("context_window", "price_in", "price_out")
                        if x.get(kk) is not None}
                if spec:
                    specs[name] = spec
            else:
                name = str(x).strip()
                if name:
                    models.append(name)
        out[eid] = {
            "label": (str(v.get("label") or eid).strip() or eid),
            "base_url": str(v.get("base_url") or "").strip(),
            "api_key": str(v.get("api_key") or "").strip(),
            "models": models,
            "model_specs": specs,
            "last_model": str(v.get("last_model") or "").strip(),
            "context_window": _pos_num(v.get("context_window")),
            "price_in": _num_or_none(v.get("price_in")),
            "price_out": _num_or_none(v.get("price_out")),
        }
    return out


def save_endpoints(endpoints: dict, path=None):
    """把端点表写回 `.env` 的 `CICI_ENDPOINTS`（原子 0600，走 envfile）。"""
    from . import envfile          # 延迟导入：envfile 反过来 import providers.ROOT
    data = {}
    for k, v in (endpoints or {}).items():
        eid = str(k).strip()
        if not eid:
            continue
        data[eid] = {
            "label": str(v.get("label") or eid),
            "base_url": str(v.get("base_url") or "").strip(),
            "api_key": str(v.get("api_key") or "").strip(),
            "models": [str(x) for x in (v.get("models") or []) if str(x).strip()],
            "last_model": str(v.get("last_model") or "").strip(),
        }
        # 能力声明字段（端点级窗口/价格）原样保留，别让 CRUD 把它们抹掉
        for kk in ("context_window", "price_in", "price_out"):
            n = v.get(kk)
            if n is not None:
                data[eid][kk] = n
        specs = v.get("model_specs")
        if specs:
            data[eid]["models"] = [
                dict({"name": m}, **(specs.get(m) or {})) if specs.get(m) else m
                for m in data[eid]["models"]]
    text = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return envfile.write_var(ENDPOINTS_VAR, text, path)


def parse_model_ref(ref: str) -> tuple[str | None, str]:
    """`endpoint/model` → (endpoint, model)；没有端点前缀 → (None, model)。"""
    r = str(ref or "").strip()
    if "/" in r and not r.startswith(("http://", "https://")):
        head, _, tail = r.partition("/")
        head, tail = head.strip(), tail.strip()
        if head and tail:
            return head, tail
    return None, r


def resolve_model(ref: str, env: dict | None = None) -> dict:
    """解析模型引用，返回 `{ref, endpoint, label, base_url, api_key, model, provider}`。

    优先级：`endpoint/model`（CICI_ENDPOINTS 里的端点）→ 默认端点（`CICI_DEFAULT_ENDPOINT`）→
    旧写法（provider_of + base_url_for + key_for）。未知端点抛 ProviderError（列出已配端点）。
    """
    env = env if env is not None else load_env()
    ref = str(ref or "").strip()
    eid, model = parse_model_ref(ref)
    eps = load_endpoints(env)
    if eid is not None:
        if eid not in eps:
            known = "、".join(sorted(eps)) or "（无）"
            raise ProviderError(f"未知端点 {eid}（CICI_ENDPOINTS 里只有：{known}）")
        ep = eps[eid]
        check_key_host(ep["base_url"], ep["api_key"], env)
        return {"ref": ref, "endpoint": eid, "label": ep["label"], "base_url": ep["base_url"],
                "api_key": ep["api_key"], "model": model, "provider": provider_of(model, env)}
    def_eid = str(env.get("CICI_DEFAULT_ENDPOINT") or "").strip()
    if def_eid and def_eid in eps:
        ep = eps[def_eid]
        check_key_host(ep["base_url"], ep["api_key"], env)
        return {"ref": f"{def_eid}/{model}", "endpoint": def_eid, "label": ep["label"],
                "base_url": ep["base_url"], "api_key": ep["api_key"], "model": model,
                "provider": provider_of(model, env)}
    prov = provider_of(model, env)
    base, key = base_url_for(prov, env), key_for(prov, env)
    check_key_host(base, key, env)
    return {"ref": model, "endpoint": None, "label": prov,
            "base_url": base, "api_key": key,
            "model": model, "provider": prov}


def model_choices(env: dict | None = None) -> list[dict]:
    """所有可选模型：内置平台默认模型 + CICI_ENDPOINTS 各端点的 models / last_model。

    每项 `{ref, endpoint, label, model, provider}`（ref 可直接写进 CICI_MODEL / `/model`）。
    """
    env = env if env is not None else load_env()
    out: list[dict] = []
    seen: set[str] = set()

    def add(ref: str, endpoint, label: str, model: str) -> None:
        if not model or ref in seen:
            return
        seen.add(ref)
        out.append({"ref": ref, "endpoint": endpoint, "label": label, "model": model,
                    "provider": provider_of(model, env)})

    for eid, ep in load_endpoints(env).items():
        label = ep["label"] or eid
        for m in ep["models"]:
            add(f"{eid}/{m}", eid, label, m)
        if ep["last_model"]:
            add(f"{eid}/{ep['last_model']}", eid, label, ep["last_model"])
    return out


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
    """前缀路由：先归一（去 `vendor/` 前缀/大小写），有对应官方 key 才直连，没有就回退百炼。"""
    m = canonical_model(model).lower()
    e = env or {}
    if m.startswith("deepseek"):
        return "deepseek"
    if m.startswith(("glm", "chatglm")) and e.get("GLM_API_KEY"):
        return "glm"
    if (m.startswith("kimi") or m.startswith("moonshot")) and e.get("KIMI_API_KEY"):
        return "kimi"
    if m.startswith("minimax") and e.get("MINIMAX_API_KEY"):
        return "minimax"
    return "bailian"


#: 平台显示名（前后端共用；TUI 不再用自己的平台表反推）
PLATFORM_LABELS = {
    "deepseek": "DeepSeek 官方",
    "bailian": "阿里云百炼",
    "glm": "智谱 GLM 官方",
    "kimi": "Moonshot Kimi 官方",
    "minimax": "MiniMax 官方",
    "custom": "自定义端点",
}

#: 内置平台的模型清单（/model 菜单的数据源；TUI 从这里拿，不自己写死）
BUILTIN_MODELS = {
    "deepseek": ["deepseek-flash", "deepseek-v4-pro"],
    "bailian": ["qwen4-max", "kimi-k3.1-pro", "glm-5.4"],
    "minimax": ["MiniMax-M4"],
}


def label_for_ref(ref: str, env: dict | None = None) -> tuple[str | None, str]:
    """模型引用 → (endpoint_id, 展示标签)。

    端点 ref（`relay-a/model`）→ (relay-a, 端点 label)；裸模型 → (None, 会走的内置平台中文名)。
    """
    env = env if env is not None else load_env()
    eid, model = parse_model_ref(ref)
    eps = load_endpoints(env)
    if eid is not None:
        ep = eps.get(eid)
        if ep is not None:
            return eid, (ep.get("label") or eid)
        return eid, eid
    prov = provider_of(model, env) if model else ""
    return None, PLATFORM_LABELS.get(prov, prov)


def model_catalog(env: dict | None = None) -> list[dict]:
    """`/model` 菜单的完整数据：`{ref, endpoint, label, model, provider, family, context, price_in, price_out, has_key}`。

    - 内置平台模型：ref 就是裸模型名，label 是该模型实际会走的平台中文名（有官方 key 走官方，否则聚合）；
    - `CICI_ENDPOINTS` 端点：ref = `endpoint/model`，label = 端点 label（可自定义）。
    """
    env = env if env is not None else load_env()
    out: list[dict] = []
    seen: set[str] = set()

    eps = load_endpoints(env)

    def add(ref: str, endpoint, label: str, model: str) -> None:
        if not model or ref in seen:
            return
        seen.add(ref)
        prov = provider_of(model, env)
        if endpoint:
            ep = eps.get(endpoint) or {}
            has_key = endpoint_key_ok(ep)
        else:
            has_key = bool(key_for(prov, env))
        # 窗口与压缩同口径（assemble._llm_window → context_window_for）：
        # 逐模型/端点声明（手工覆盖）> env > 表 > 探测 > 128K 兜底；探测有缓存，列表不慢。
        ctx, ctx_src = context_window_for_ref(ref, env, timeout=1.0)
        price = price_for_ref(ref, env)
        fam = family_of(model)
        out.append({
            "ref": ref, "endpoint": endpoint, "label": label, "model": model,
            "provider": prov, "family": fam,
            "context": ctx, "context_source": ctx_src,
            "price_in": price.get("price_in"), "price_out": price.get("price_out"),
            "price_source": _price_source(ref, env, model),
            "has_key": has_key,
        })

    for eid, ep in load_endpoints(env).items():
        label = ep["label"] or eid
        models = list(ep["models"])
        if ep["last_model"] and ep["last_model"] not in models:
            models.append(ep["last_model"])
        for m in models:
            add(f"{eid}/{m}", eid, label, m)
    for _prov, models in BUILTIN_MODELS.items():
        for m in models:
            prov = provider_of(m, env)
            add(m, None, PLATFORM_LABELS.get(prov, prov), m)
    return out


#: 各 provider 的首选默认模型（回退时按这个顺序找「有 key 的平台」）
FALLBACK_MODELS = (
    ("deepseek", "deepseek-flash"),
    ("bailian", "qwen4-max"),
    ("glm", "glm-5.4"),
    ("kimi", "kimi-k3.1-pro"),
    ("minimax", "MiniMax-M4"),
)


def fallback_model(env: dict | None = None, exclude: str = "") -> str:
    """找一个「配了 key」的平台的默认模型（排除 exclude）；都没有 key 返回空串。

    优先级：CICI_ENDPOINTS 里有 key 的端点 last_model/models → FALLBACK_MODELS 顺序。
    """
    env = env if env is not None else load_env()
    ex = str(exclude or "").strip()
    for eid, ep in load_endpoints(env).items():
        if not ep["api_key"] or is_placeholder_key(ep["api_key"]):
            continue
        m = ep["last_model"] or (ep["models"][0] if ep["models"] else "")
        ref = f"{eid}/{m}" if m else ""
        if ref and ref != ex:
            return ref
    for prov, m in FALLBACK_MODELS:
        if m == ex:
            continue
        k = _provider_key(prov, env)
        if k and not is_placeholder_key(k):
            return m
    return ""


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
    bad = check_endpoint_url(base)
    if bad:
        raise ProviderError(bad)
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
        raise ProviderError(f"HTTP {code}：{redact(str(getattr(e, 'reason', '')))}；检查 key 与 base_url") from e
    except (socket.timeout, TimeoutError) as e:
        raise ProviderError(f"请求超时（{timeout:g}s）；检查网络与 base_url") from e
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise ProviderError(f"请求超时（{timeout:g}s）；检查网络与 base_url") from e
        raise ProviderError(f"连接失败：{redact(str(reason))}；检查 base_url") from e
    except OSError as e:
        raise ProviderError(f"连接失败：{e}") from e
    try:
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
        obj = json.loads(text)
    except (ValueError, TypeError) as e:
        raise ProviderError(f"响应不是合法 JSON：{redact(str(e))}") from e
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
