"""cici_hub 命令行：serve | list | new | send | interrupt | logs | runs | stats | stop | health | open"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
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
    serve(args.host, args.port, token=args.token,
          max_sessions=args.max_sessions, idle_kill=args.idle_kill,
          session_timeout=args.session_timeout,
          notify_cmd=args.notify_cmd, notify_webhook=args.notify_webhook,
          prune_dead=args.prune_dead, jobs_dir=args.jobs_dir,
          resume_jobs=not args.no_resume_jobs)
    return 0


def _jobs_body(args) -> dict:
    body: dict = {"parallel": int(args.parallel)}
    for key in ("kind", "model", "workspace", "steps", "cost", "seconds", "multi"):
        val = getattr(args, key, None)
        if val is not None:
            body[key] = val
    if getattr(args, "tools", None):
        body["tools"] = [x.strip() for x in args.tools.split(",") if x.strip()]
    items: list[dict] = []
    if getattr(args, "file", None):
        with open(args.file, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            for key in ("parallel", "kind", "model", "workspace", "steps", "cost",
                        "seconds", "multi", "tools"):
                if key in raw and raw[key] is not None:
                    body[key] = raw[key]
            raw_items = raw.get("items") or []
        elif isinstance(raw, list):
            raw_items = raw
        else:
            raise ValueError("任务文件必须是 JSON 数组或 {items: [...]}")
        for it in raw_items:
            items.append(it if isinstance(it, dict) else {"challenge": str(it)})
    challenges = list(getattr(args, "challenges", None) or [])
    if getattr(args, "positional", None):
        challenges = list(args.positional) + challenges
    for chunk in challenges:
        for name in str(chunk).split(","):
            name = name.strip()
            if name:
                items.append({"challenge": name})
    if not items:
        raise ValueError("要给 --challenges a,b,c（或位置参数）或 --file tasks.json")
    body["items"] = items
    return body


def _job_line(job: dict) -> str:
    counts = job.get("counts") or {}
    total = job.get("total") or sum(counts.values())
    done = counts.get("done", 0)
    failed = counts.get("failed", 0)
    err = counts.get("error", 0)
    return (f"{job.get('id')}  {job.get('state'):9}  {done + failed + err}/{total}"
            f"  ok={done} failed={failed} error={err}  par={job.get('parallel')}")


def _print_job(job: dict, *, as_json: bool = False) -> None:
    if as_json:
        _print(job)
        return
    print(_job_line(job))
    for it in job.get("items") or []:
        res = it.get("result") or {}
        tail = ""
        if it.get("status") in ("done", "failed"):
            tail = (f"  answer={str(res.get('answer'))[:60]!r}  reason={res.get('reason')}"
                    f"  steps={res.get('steps')}  cost={res.get('cost')}")
        elif it.get("error"):
            tail = f"  error={str(it.get('error'))[:80]}"
        elif it.get("session"):
            tail = f"  session={it.get('session')}  tag={it.get('tag')}"
        print(f"  [{it.get('index')}] {it.get('challenge'):12} {it.get('status'):9}{tail}")


def _job_wait(args, job_id: str, timeout: float | None = None) -> dict | None:
    deadline = None if not timeout else time.time() + timeout
    while True:
        job = _request("GET", f"/api/jobs/{job_id}", base=args.hub, token=args.token)
        if job.get("state") in ("done", "partial", "error", "cancelled"):
            return job
        if deadline is not None and time.time() > deadline:
            return None
        time.sleep(0.5)


def _cmd_batch(args) -> int:
    body = _jobs_body(args)
    job = _request("POST", "/api/jobs", body, base=args.hub, token=args.token)
    jid = job.get("id")
    if args.wait:
        job = _job_wait(args, jid) or job
    _print_job(job, as_json=args.json)
    if args.wait:
        counts = job.get("counts") or {}
        return 0 if counts.get("done", 0) == job.get("total") else 1
    return 0


def _cmd_jobs(args) -> int:
    jobs = _request("GET", "/api/jobs", base=args.hub, token=args.token)
    if args.json:
        _print(jobs)
        return 0
    if not jobs:
        print("（没有任务）")
        return 0
    for job in jobs:
        print(_job_line(job))
    return 0


def _cmd_job(args) -> int:
    if args.watch:
        job = _job_wait(args, args.id)
        if job is None:
            print("等待超时", file=sys.stderr)
            return 1
    else:
        job = _request("GET", f"/api/jobs/{args.id}", base=args.hub, token=args.token)
    _print_job(job, as_json=args.json)
    return 0


def _cmd_job_cancel(args) -> int:
    job = _request("POST", f"/api/jobs/{args.id}/cancel", {}, base=args.hub, token=args.token)
    _print_job(job, as_json=args.json)
    return 0


def _cmd_job_rm(args) -> int:
    _print(_request("DELETE", f"/api/jobs/{args.id}", base=args.hub, token=args.token))
    return 0


def _cmd_health(args) -> int:
    _print(_request("GET", "/api/health", base=args.hub, token=args.token))
    return 0


def _cmd_list(args) -> int:
    path = "/api/sessions"
    if not getattr(args, "no_external", False):
        path += "?external=1"
    sessions = _request("GET", path, base=args.hub, token=args.token)
    if args.json:
        _print(sessions)
        return 0
    if not sessions:
        print("（没有会话）")
        return 0
    for s in sessions:
        tag = s.get("tag")
        mark = "ext" if s.get("external") else "hub"
        print(f"{s.get('id')}  {s.get('state'):5}  {mark}  {s.get('kind')}  "
              f"{tag}  model={s.get('model') or '-'}  "
              f"steps={s.get('steps')}  cost={s.get('cost')}")
    return 0


def _cmd_shutdown(args) -> int:
    _print(_request("POST", "/api/shutdown", {}, base=args.hub, token=args.token))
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
    path = "/api/stats"
    params = []
    if getattr(args, "kind", None):
        params.append("kind=" + urllib.parse.quote(args.kind))
    if getattr(args, "by", None):
        params.append("by=" + urllib.parse.quote(args.by))
    if params:
        path += "?" + "&".join(params)
    _print(_request("GET", path, base=args.hub, token=args.token))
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
    sp.add_argument("--max-sessions", type=int, default=None, help="同时在跑的会话上限（超过拒绝新建）")
    sp.add_argument("--idle-kill", type=float, default=None, metavar="SEC",
                    help="空闲超过 SEC 秒的会话自动收掉（0/不填 = 关）")
    sp.add_argument("--session-timeout", type=float, default=None, metavar="SEC",
                    help="会话总时长超过 SEC 秒自动软停并收掉")
    sp.add_argument("--notify-cmd", default=None, help="通知命令（payload JSON 走 stdin）")
    sp.add_argument("--notify-webhook", default=None, help="通知 webhook URL（POST JSON）")
    sp.add_argument("--prune-dead", action="store_true", help="启动时清掉 state 里的已死会话")
    sp.add_argument("--jobs-dir", default=None, help="批量任务落盘目录（默认 cici_hub/state/jobs）")
    sp.add_argument("--no-resume-jobs", action="store_true", help="启动时不续跑未完成任务")
    sp.set_defaults(func=_cmd_serve)

    sp = sub.add_parser("health", help="GET /api/health")
    _add_hub_args(sp)
    sp.set_defaults(func=_cmd_health)

    sp = sub.add_parser("list", help="列出会话（含外部会话：TUI/CLI 自己开的 ctf、lite）")
    _add_hub_args(sp)
    sp.add_argument("--json", action="store_true", help="输出原始 JSON")
    sp.add_argument("--no-external", action="store_true",
                    help="只看 hub 自己管的会话（默认连外部会话一起列，标记 ext）")
    sp.set_defaults(func=_cmd_list)

    sp = sub.add_parser("shutdown", help="让 hub daemon 退出（升级 / 重启用）")
    _add_hub_args(sp)
    sp.set_defaults(func=_cmd_shutdown)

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

    sp = sub.add_parser("stats", help="聚合统计（所有产物：ctf / lite / sandbox）")
    _add_hub_args(sp)
    sp.add_argument("--kind", choices=("ctf", "lite", "sandbox"), default=None)
    sp.add_argument("--by", choices=("model", "challenge", "day", "kind"), default=None,
                    help="标注按什么分组（结果里 by_model / by_challenge / by_day / by_kind 都返回）")
    sp.set_defaults(func=_cmd_stats)

    sp = sub.add_parser("stop", help="删除/停止会话（先 exit，3s 后 kill）")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.set_defaults(func=_cmd_stop)

    sp = sub.add_parser("open", help="打印并打开状态页 / 任务看板")
    _add_hub_args(sp)
    sp.set_defaults(func=_cmd_open)

    sp = sub.add_parser("batch", help="批量跑题：提交任务队列（hub 里按并发跑）")
    _add_hub_args(sp)
    sp.add_argument("positional", nargs="*", help="挑战名（可多个 / 逗号分隔）")
    sp.add_argument("--challenges", default=None, help="逗号分隔的挑战名，如 misc1,misc2,web1")
    sp.add_argument("--file", default=None, help="任务文件 JSON（数组或 {items:[...]}）")
    sp.add_argument("--parallel", type=int, default=2, help="并发会话数（默认 2）")
    sp.add_argument("--kind", default=None, choices=("ctf", "lite"))
    sp.add_argument("--model", default=None)
    sp.add_argument("--workspace", default=None)
    sp.add_argument("--tools", default=None, help="逗号分隔工具名")
    sp.add_argument("--steps", type=int, default=None)
    sp.add_argument("--cost", type=float, default=None)
    sp.add_argument("--seconds", type=float, default=None)
    sp.add_argument("--multi", type=int, default=None)
    sp.add_argument("--wait", action="store_true", help="等任务结束再退出（全 ok 返回 0）")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=_cmd_batch)

    sp = sub.add_parser("jobs", help="列出批量任务")
    _add_hub_args(sp)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=_cmd_jobs)

    sp = sub.add_parser("job", help="查看某个任务（--watch 等结束）")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.add_argument("--watch", action="store_true", help="轮询到任务结束")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=_cmd_job)

    sp = sub.add_parser("job-cancel", help="取消任务（queued → cancelled，running → 收掉会话）")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=_cmd_job_cancel)

    sp = sub.add_parser("job-rm", help="删除已结束的任务")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.set_defaults(func=_cmd_job_rm)

    sp = sub.add_parser("attach", help="接上会话看事件流（logs 的别名；可多端同时接）")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.add_argument("--since", type=int, default=0)
    sp.set_defaults(func=_cmd_logs)

    sp = sub.add_parser("rm", help="删除会话（stop 的别名）")
    _add_hub_args(sp)
    sp.add_argument("id")
    sp.set_defaults(func=_cmd_stop)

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
