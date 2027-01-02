#!/usr/bin/env python3
"""供应商体检：对真实端点发最少请求，摸清 usage / tool_calls / 接受度。

    python3 -m cici probe                  # 探 .env 里配了 key 的全部 provider
    python3 -m cici probe deepseek bailian # 只探指定的

产物：profile/usage_matrix.json + profile/cross_model.json。
结论用来修 cici/core/llm.py 里的 USAGE_FIELD_HINTS 与 thinking 参数透传，不靠猜。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from .runner import ROOT

ENV_PATH = ROOT / ".env"
OUT_DIR = ROOT.parent / "tests" / "ctf" / "profile"

PROVIDERS = {
    "deepseek": ("https://api.deepseek.com", "deepseek-flash"),
    "glm": ("https://open.bigmodel.cn/api/paas/v4", "glm-5.4"),
    "qwen": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen4-max"),
    "kimi": ("https://api.moonshot.cn/v1", "kimi-k3.1-pro"),
    "minimax": ("https://api.minimaxi.com/v1", "MiniMax-M4"),
    # 百炼聚合：一个 key 多家模型，用 BAILIAN_MODELS 指定要探哪些
    "bailian": ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen4-max"),
}

TOOL = {
    "type": "function",
    "function": {
        "name": "echo",
        "description": "回显文本",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要回显的文本"}},
            "required": ["text"],
        },
    },
}


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def profiles(env: dict[str, str]) -> list[dict]:
    """从 .env 组装 provider 列表：优先 <PREFIX>_*，其次 CICI_*。"""
    out = []
    for name, (default_base, default_model) in PROVIDERS.items():
        up = name.upper()
        key = env.get(f"{up}_API_KEY")
        if not key and name == "bailian":          # 百炼与 qwen 同一把 key
            key = env.get("QWEN_API_KEY")
        if not key and env.get("CICI_PROVIDER", "").lower() == name:
            key = env.get("CICI_API_KEY")
        if not key:
            continue
        base = env.get(f"{up}_BASE_URL") or (
            env.get("CICI_BASE_URL") if env.get("CICI_PROVIDER", "").lower() == name else None
        ) or default_base
        model = env.get(f"{up}_MODEL") or (
            env.get("CICI_MODEL") if env.get("CICI_PROVIDER", "").lower() == name else None
        ) or default_model
        multi = env.get(f"{up}_MODELS")
        models = [m.strip() for m in multi.split(",") if m.strip()] if multi else [model]
        for m in models:
            out.append({"name": f"{name}:{m}" if len(models) > 1 else name,
                        "base_url": base.rstrip("/"), "api_key": key, "model": m})
    return out


def post(base: str, key: str, payload: dict, timeout: int = 120) -> tuple[dict | None, dict | None]:
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")), None
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:600]
        # #31 1.4：错误响应体常回显 Authorization / 内部路由 —— 落盘前脱敏
        try:
            from ..providers import redact as _redact
            body = _redact(body, limit=600)
        except Exception:
            pass
        return None, {"http": e.code, "body": body}
    except Exception as e:  # 网络 / 超时 / JSON
        return None, {"error": f"{type(e).__name__}: {e}"}


def usage_paths(obj: object, prefix: str = "") -> list[str]:
    """把 usage 打成字段路径，例如 prompt_tokens_details.cached_tokens。"""
    out: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else k
            if isinstance(v, (dict, list)):
                out.extend(usage_paths(v, p))
            else:
                out.append(p)
    return out


def probe(p: dict) -> dict:
    name, base, key, model = p["name"], p["base_url"], p["api_key"], p["model"]
    res: dict = {"provider": name, "base_url": base, "model": model, "checks": {}}
    plain_msgs = [{"role": "user", "content": "回复两个字：可用"}]

    # 1) 最简对话：usage 的真实字段结构 + reasoning 是否存在
    data, err = post(base, key, {"model": model, "messages": plain_msgs})
    if err:
        res["checks"]["plain"] = {"ok": False, **err}
        return res
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    res["checks"]["plain"] = {
        "ok": True,
        "usage_paths": usage_paths(data.get("usage") or {}),
        "usage_raw": data.get("usage"),
        "finish_reason": (data.get("choices") or [{}])[0].get("finish_reason"),
        "has_reasoning_content": bool(msg.get("reasoning_content") or msg.get("reasoning")),
        "reasoning_len": len(str(msg.get("reasoning_content") or msg.get("reasoning") or "")),
    }

    # 2) 带工具，引导它调用：tool_calls 形状（id 格式 / arguments 是否字符串）
    data, err = post(base, key, {
        "model": model,
        "messages": [{"role": "user", "content": "调用 echo 工具，text 填 ping。不要解释。"}],
        "tools": [TOOL],
        "tool_choice": "auto",
    })
    if err:
        res["checks"]["tools"] = {"ok": False, **err}
        return res
    msg = (data.get("choices") or [{}])[0].get("message") or {}
    calls = msg.get("tool_calls") or []
    res["checks"]["tools"] = {
        "ok": True,
        "tool_calls": len(calls),
        "first_call": calls[0] if calls else None,
        "arguments_is_str": isinstance((calls[0].get("function") or {}).get("arguments"), str) if calls else None,
        "content_when_calling": msg.get("content"),
        "finish_reason": (data.get("choices") or [{}])[0].get("finish_reason"),
        "parallel_tool_calls": len(calls) > 1,
    }

    # 3) 把 assistant(tool_calls) + tool 结果喂回去：content=None 与配对是否被接受
    if calls:
        hist = [
            {"role": "user", "content": "调用 echo 工具，text 填 ping。不要解释。"},
            {"role": "assistant", "content": None, "tool_calls": calls},
            {"role": "tool", "tool_call_id": calls[0].get("id"), "content": "ping"},
        ]
        data, err = post(base, key, {"model": model, "messages": hist, "tools": [TOOL]})
        res["checks"]["tool_history_content_none"] = (
            {"ok": True, "reply": ((data.get("choices") or [{}])[0].get("message") or {}).get("content")}
            if not err else {"ok": False, **err}
        )
        # 3b) content 用空字符串的变体
        hist2 = [dict(m) for m in hist]
        hist2[1] = {**hist2[1], "content": ""}
        data, err = post(base, key, {"model": model, "messages": hist2, "tools": [TOOL]})
        res["checks"]["tool_history_content_empty"] = (
            {"ok": True} if not err else {"ok": False, **err}
        )
    else:
        res["checks"]["tool_history_content_none"] = {"ok": None, "note": "模型没调工具，无法测"}

    # 4) thinking / reasoning 参数
    for label, extra in (
        ("thinking_enabled", {"thinking": {"type": "enabled"}}),
        ("reasoning_effort_high", {"reasoning_effort": "high"}),
    ):
        data, err = post(base, key, {"model": model, "messages": plain_msgs, **extra})
        if err:
            res["checks"][label] = {"ok": False, **err}
        else:
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            res["checks"][label] = {
                "ok": True,
                "has_reasoning": bool(msg.get("reasoning_content") or msg.get("reasoning")),
                "usage_paths": usage_paths(data.get("usage") or {}),
            }

    # 5) 并行工具调用：一次给两个工具，看会不会同时调
    data, err = post(base, key, {
        "model": model,
        "messages": [{"role": "user",
                      "content": "同时调用 echo 两次：一次 text=a，一次 text=b。不要解释。"}],
        "tools": [TOOL],
        "tool_choice": "auto",
    })
    if not err:
        calls = ((data.get("choices") or [{}])[0].get("message") or {}).get("tool_calls") or []
        res["checks"]["parallel"] = {"ok": True, "count": len(calls)}
    else:
        res["checks"]["parallel"] = {"ok": False, **err}

    return res


def probe_cross(provs: list[dict]) -> list[dict]:
    """跨模型续跑：用 A 生成 tool 历史，分别喂给 A 和 B，看 B 是否接受。"""
    out = []
    by_base: dict[str, list[dict]] = {}
    for p in provs:
        by_base.setdefault(p["base_url"], []).append(p)
    for base, group in by_base.items():
        if len(group) < 2:
            continue
        a, b = group[0], group[1]
        data, err = post(base, a["api_key"], {
            "model": a["model"],
            "messages": [{"role": "user", "content": "调用 echo 工具，text 填 ping。不要解释。"}],
            "tools": [TOOL], "tool_choice": "auto",
        })
        if err:
            out.append({"base": base, "from": a["model"], "to": b["model"], "ok": False, **err})
            continue
        calls = ((data.get("choices") or [{}])[0].get("message") or {}).get("tool_calls") or []
        if not calls:
            out.append({"base": base, "from": a["model"], "to": b["model"],
                        "ok": None, "note": "A 没调工具，无法构造历史"})
            continue
        hist = [
            {"role": "user", "content": "调用 echo 工具，text 填 ping。不要解释。"},
            {"role": "assistant", "content": None, "tool_calls": calls},
            {"role": "tool", "tool_call_id": calls[0].get("id"), "content": "ping"},
        ]
        row = {"base": base, "from": a["model"], "to": b["model"]}
        for target in (a, b):
            d2, e2 = post(base, target["api_key"],
                          {"model": target["model"], "messages": hist, "tools": [TOOL]})
            row[f"{target['model']}_accepts_A_history"] = (
                {"ok": True, "reply": ((d2.get("choices") or [{}])[0].get("message") or {}).get("content")}
                if not e2 else {"ok": False, **e2}
            )
        out.append(row)
    return out


def run(providers: list[str] | None = None, out_dir: str | None = None) -> int:
    """探测供应商。providers 为空则探 .env 里所有配置了 key 的。"""
    global OUT_DIR
    if out_dir:
        OUT_DIR = Path(out_dir)
    env = load_env(ENV_PATH)
    targets = profiles(env)
    if not targets:
        print("没有可用的 key：请在 .env 里填 CICI_API_KEY 或 <PREFIX>_API_KEY")
        return 2
    want = providers or []
    if want:
        targets = [t for t in targets if t["name"].split(":")[0] in want or t["name"] in want]
        if not targets:
            print(f"没有匹配的 provider：{want}")
            return 2

    results = []
    for p in targets:
        print(f"== {p['name']}  {p['model']}  @ {p['base_url']}")
        r = probe(p)
        results.append(r)
        for k, v in r["checks"].items():
            if v.get("ok") is False:
                print(f"  [FAIL] {k}: {v.get('http') or v.get('error')} {str(v.get('body'))[:160]}")
            elif k == "plain":
                print(f"  [ok]   plain       usage={v.get('usage_paths')}")
                print(f"  [ok]   reasoning   present={v.get('has_reasoning_content')} len={v.get('reasoning_len')}")
            elif k == "tools":
                print(f"  [ok]   tools       calls={v.get('tool_calls')} args_str={v.get('arguments_is_str')} "
                      f"content_when_calling={v.get('content_when_calling')!r}")
            else:
                print(f"  [ok]   {k:<24} {json.dumps({kk: vv for kk, vv in v.items() if kk != 'usage_raw'}, ensure_ascii=False)[:120]}")

    OUT_DIR.mkdir(exist_ok=True)
    out = OUT_DIR / "usage_matrix.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写出: {out}")

    cross = probe_cross(targets)
    if cross:
        print("\n== 跨模型续跑（A 生成的 tool 历史喂给 B）")
        for row in cross:
            print(f"  {row['from']} -> {row['to']}")
            for k in [k for k in row if k.endswith("_accepts_A_history")]:
                v = row[k]
                print(f"    {k}: ok={v.get('ok')} {str(v.get('http') or v.get('error') or '')[:90]}")
        (OUT_DIR / "cross_model.json").write_text(
            json.dumps(cross, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"写出: {OUT_DIR / 'cross_model.json'}")

    print("下一步：按 usage_paths 修 cici/core/llm.py 的 USAGE_FIELD_HINTS，并把结论写进 KERNEL.md §10.2")
    return 0


def main() -> int:
    """兼容  的老用法。"""
    return run([a for a in sys.argv[1:] if not a.startswith("-")])


if __name__ == "__main__":
    raise SystemExit(main())
