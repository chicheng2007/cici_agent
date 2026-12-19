"""http：发 HTTP 请求（web 题打点用），同一 build 内 cookie 持久。

基于标准库 urllib + http.cookiejar：
  - cookie 跨调用保留（像浏览器会话），4xx / 5xx 不抛异常——状态码 + 响应头 + 响应体照常返回
  - 响应体走 output.render 的截断 / 落盘规则（同 exec）

威胁模型同 exec：宿主权限、能联网，不是沙箱。
"""
from __future__ import annotations

import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from urllib.parse import quote, urlsplit, urlunsplit

from .output import render
from .registry import BuildContext, Registry

DEFAULT_TIMEOUT = 20
MAX_TIMEOUT = 120

SNIPPET = "HTTP 请求（cookie）"
GUIDELINES = ["Web 用 http。"]
#: 响应体最多读这么多（再大就截断 + 走 render 的 artifact）
MAX_BODY = 2 * 1024 * 1024

SPEC = {
    "type": "function",
    "function": {
        "name": "http",
        "description": (
            "发一个 HTTP 请求（web 题打点用）。cookie 在同一会话内跨调用保留（像浏览器）；"
            "4xx / 5xx 不报错，照常返回状态行 + 响应头 + 响应体。"
            "要伪造 / 改写 cookie 就直接在 headers 里给 Cookie。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string",
                        "description": "完整 URL，如 http://127.0.0.1:8000/login?user=guest"},
                "method": {"type": "string",
                           "description": "GET / POST / PUT / DELETE / PATCH / HEAD，默认 GET"},
                "headers": {"type": "object",
                            "description": "额外请求头，如 {\"X-Forwarded-For\": \"127.0.0.1\"}"},
                "body": {"type": "string", "description": "请求体（POST 用），原样发送"},
                "timeout": {"type": "number", "description": "秒，默认 20，上限 120"},
            },
            "required": ["url"],
        },
    },
}


def _quote_nonascii(url: str) -> str:
    """URL 里有中文等非 ASCII 时，把路径 / query 转成百分号编码（urllib 不认裸 UTF-8）。"""
    if url.isascii():
        return url
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc,
                       quote(p.path, safe="/%:@!$&'()*+,;=-._~"),
                       quote(p.query, safe="=&%/:?@!$'()*+,;"),
                       p.fragment))


def register(reg: Registry, ctx: BuildContext) -> None:
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def handler(args: dict) -> str:
        url = str((args or {}).get("url") or "").strip()
        if not url:
            return render(tool="http", call="", exit_code=1, data="缺少 url".encode())
        if "://" not in url:
            url = "http://" + url
        url = _quote_nonascii(url)

        method = (str(args.get("method") or "GET").upper().strip() or "GET")
        try:
            timeout = float(args.get("timeout") or DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            timeout = float(DEFAULT_TIMEOUT)
        timeout = max(1.0, min(timeout, float(MAX_TIMEOUT)))

        raw_body = args.get("body")
        data = None if raw_body is None else str(raw_body).encode("utf-8")
        hdrs = {"User-Agent": "cici-http/1.0"}
        if isinstance(args.get("headers"), dict):
            hdrs.update({str(k): str(v) for k, v in args["headers"].items()})

        call = f"{method} {url}"
        call = call if len(call) <= 200 else call[:200] + "…"
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)

        t0 = time.monotonic()
        try:
            resp = opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:          # 4xx/5xx 也是响应，照样给
            resp = e
        except Exception as e:                        # 连不上 / 超时 / URL 非法
            return render(tool="http", call=call, exit_code=1,
                          data=f"请求失败：{type(e).__name__}: {e}".encode())

        try:
            status = getattr(resp, "status", None) or getattr(resp, "code", 0)
            reason = getattr(resp, "reason", "") or ""
            body = resp.read(MAX_BODY + 1) or b""
        except Exception as e:
            return render(tool="http", call=call, exit_code=1,
                          data=f"读取响应失败：{type(e).__name__}: {e}".encode())
        finally:
            try:
                resp.close()
            except Exception:
                pass

        elapsed = int((time.monotonic() - t0) * 1000)
        note = None
        if len(body) > MAX_BODY:
            body = body[:MAX_BODY]
            note = f"响应体超过 {MAX_BODY // 1048576} MB，只取前 {MAX_BODY} 字节"

        head = [f"HTTP {status} {reason}".rstrip()]
        for k, v in (getattr(resp, "headers", None) or {}).items():
            head.append(f"{k}: {v}")
        payload = ("\n".join(head) + "\n\n").encode("utf-8") + body

        return render(tool="http", call=call, data=payload, exit_code=0,
                      elapsed_ms=elapsed, note=note, art_sink=ctx.dump)

    reg.add("http", SPEC, handler)
