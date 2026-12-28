"""cici_hub 命令行：serve | list | new | send | interrupt | logs | runs | stats | stop | health | open"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from . import __version__
from .server import DEFAULT_HOST, DEFAULT_PORT, serve


def _add_hub_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--hub", default=os.environ.get("CICI_HUB", "http://127.0.0.1:8787"),
                   help="hub 地址（默认 http://127.0.0.1:8787，或环境 CICI_HUB）")
    p.add_argument("--token", default=os.environ.get("CICI_HUB_TOKEN"),
                   help="访问 token（默认环境 CICI_HUB_TOKEN）")


def _request(method: str, path: str, body=None, *, base: str, token: str | None,
             timeout: float = 15.0):
    url = base.rstrip("/") + path
    data = None
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code}: {raw or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接 hub {base}: {exc.reason}") from exc
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return {"raw": raw}


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _cmd_serve(args) -> int:
    serve(args.host, args.port, token=args.token)
    return 0


def _cmd_health(args) -> int:
    _print(_request("GET", "/api/health", base=args.hub, token=args.token))
    return 0


def _cmd_list(args) -> int:
    sessions = _request("GET", "/api/sessions", base=args.hub, token=args.token)
    if args.json:
        _print(sessions)
        return 0
    if not sessions:
        print("（没有会话）")
        return 0
    for s in sessions:
        print(f"{s.get('id')}  {s.get('state'):5}  {s.get('kind')}  "
              f"{s.get('tag')}  model={s.get('model') or '-'}  "
              f"steps={s.get('steps')}  cost={s.get('cost')}")
    return 0


def _cmd_new(args) -> int:
    body = {
        "kind": args.kind,
        "workspace": args.workspace,
        "multi": args.multi,
    }
    if args.model:
        body["model"] = args.model
    if args.tools:
        body["tools"] = [x.strip() for x in args.tools.split(",") if x.strip()]
    if args.steps is not None:
        body["steps"] = args.steps
    if args.cost is not None:
        body["cost"] = args.cost
    if args.seconds is not None:
        body["seconds"] = args.seconds
    if args.tag:
        body["tag"] = args.tag
    _print(_request("POST", "/api/sessions", body, base=args.hub, token=args.token))
    return 0


def _cmd_send(args) -> int:
    text = " ".join(args.text).strip()
    _print(_request("POST", f"/api/sessions/{args.id}/messages", {"text": text},
                    base=args.hub, token=args.token))
    return 0


def _cmd_interrupt(args) -> int:
    _print(_request("POST", f"/api/sessions/{args.id}/interrupt", {},
                    base=args.hub, token=args.token))
    return 0


def _cmd_stop(args) -> int:
    _print(_request("DELETE", f"/api/sessions/{args.id}", base=args.hub, token=args.token))
    return 0


def _cmd_runs(args) -> int:
    path = "/api/runs"
    if args.kind:
        path += "?kind=" + urllib.parse.quote(args.kind)
    _print(_request("GET", path, base=args.hub, token=args.token))
    return 0


def _cmd_stats(args) -> int:
    _print(_request("GET", "/api/stats", base=args.hub, token=args.token))
    return 0


def _cmd_open(args) -> int:
    url = args.hub.rstrip("/") + "/"
    print(url)
    try:
        webbrowser.open(url)
    except Exception:  # noqa: BLE001
        pass
    return 0


def _cmd_logs(args) -> int:
    path = f"/api/sessions/{args.id}/events?since={int(args.since or 0)}"
    if args.token:
        path += "&token=" + urllib.parse.quote(args.token)
    url = args.hub.rstrip("/") + path
    headers = {"Accept": "text/event-stream"}
    if args.token:
        headers["Authorization"] = f"Bearer {args.token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=None) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data:"):
                    payload = line[5:].strip()
                    try:
                        obj = json.loads(payload)
                    except ValueError:
                        print(payload, flush=True)
                        continue
                    print(json.dumps(obj, ensure_ascii=False), flush=True)
    except KeyboardInterrupt:
        return 0
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"无法连接 hub {args.hub}: {exc.reason}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m cici_hub",
        description=f"cici_hub {__version__} —— Cici 控制面（登记/启停会话、SSE 事件总线、产物扫描）。",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("serve", help="启动本地 daemon（默认 127.0.0.1:8787）")
    sp.add_argument("--host", default=DEFAULT_HOST)
    sp.add_argument("--port", type=int, default=DEFAULT_PORT)
    sp.add_argument("--token", default=os.environ.get("CICI_HUB_TOKEN"),
                    help="访问 token（默认环境 CICI_HUB_TOKEN；非回环 host 必填）")
    sp.set_defaults(func=_cmd_serve)

    sp = sub.add_parser("health", help="GET /api/health")
    _add_hub_args(sp)
    sp.set_defaults(func=_cmd_health)

    sp = sub.add_parser("list", help="列出会话")
    _add_hub_args(sp)
    sp.add_argument("--json", action="store_true", help="输出原始 JSON")
    sp.set_defaults(func=_cmd_list)

    sp = sub.add_parser("new", help="新建会话（起 ctf bridge 子进程）")
    _add_hub_args(sp)
    sp.add_argument("--kind", default="ctf")
    sp.add_argument("--workspace", default=".")
    sp.add_argument("--model", default=None)
    sp.add_argument("--tools", default=None, help="逗号分隔工具名")
    sp.add_argument("--multi", type=int, default=0)
    sp.add_argument("--steps", type=int, default=None)
    sp.add_argument("--cost", type=float, default=None)
    sp.add_argument("--seconds", type=float, default=None)
    sp.add_argument("--tag", default=None)
    sp.set_defaults(func=_cmd_new)

    sp = sub.add_parser("send", help="向会话发一条用户消息")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.add_argument("text", nargs="+")
    sp.set_defaults(func=_cmd_send)

    sp = sub.add_parser("interrupt", help="软停当前回合")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.set_defaults(func=_cmd_interrupt)

    sp = sub.add_parser("logs", help="跟随会场 SSE 事件")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.add_argument("--since", type=int, default=0)
    sp.set_defaults(func=_cmd_logs)

    sp = sub.add_parser("runs", help="只读扫描所有 Cici 产物")
    _add_hub_args(sp)
    sp.add_argument("--kind", choices=("ctf", "lite", "sandbox"), default=None)
    sp.set_defaults(func=_cmd_runs)

    sp = sub.add_parser("stats", help="聚合统计")
    _add_hub_args(sp)
    sp.set_defaults(func=_cmd_stats)

    sp = sub.add_parser("stop", help="删除/停止会话（先 exit，3s 后 kill）")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.set_defaults(func=_cmd_stop)

    sp = sub.add_parser("open", help="打印并打开极简状态页")
    _add_hub_args(sp)
    sp.set_defaults(func=_cmd_open)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except RuntimeError as exc:
        print(f"[cici_hub] {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"[cici_hub] {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
