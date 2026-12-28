"""HTTP API + SSE + 极简状态页（ThreadingHTTPServer，标准库）。

安全：默认 127.0.0.1:8787；--host 非回环必须给 token（或环境 CICI_HUB_TOKEN），
否则拒绝启动。启用 token 时全部 /api/* 校验 Authorization: Bearer <t>（SSE 也允许 ?token=）。
"""
from __future__ import annotations

import hmac
import json
import os
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__, runs
from .adapters import make_adapter
from .registry import SESSIONS_FILE, Registry

WEB_INDEX = Path(__file__).resolve().parent / "web" / "index.html"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
MAX_BODY = 1024 * 1024


def _is_loopback(host: str) -> bool:
    h = str(host or "").strip().lower()
    return h in ("127.0.0.1", "localhost", "::1") or h.startswith("127.")


def default_adapter_factory(kind: str, sess, *, registry, options: dict,
                            ctf_dir=None):
    return make_adapter(kind, sess, registry=registry, ctf_dir=ctf_dir, **options)


class HubHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, handler_cls, *, registry: Registry,
                 token: Optional[str] = None, adapter_factory=None,
                 ctf_dir=None, log_path=None):
        self.registry = registry
        self.token = token
        self.ctf_dir = Path(ctf_dir) if ctf_dir is not None else runs.CTF_DIR
        if adapter_factory is None:
            def _factory(kind, sess, *, registry, options):
                return default_adapter_factory(
                    kind, sess, registry=registry, options=options,
                    ctf_dir=self.ctf_dir)
            self.adapter_factory = _factory
        else:
            self.adapter_factory = adapter_factory
        self.log_path = Path(log_path) if log_path is not None else None
        super().__init__(server_address, handler_cls)


def _session_dict(sess) -> dict:
    d = sess.to_dict()
    d["buffered"] = len(sess.events)
    return d


class HubHandler(BaseHTTPRequestHandler):
    server: HubHTTPServer

    # ---------- 基础 ----------
    def log_message(self, fmt, *args):  # noqa: A003
        if self.server.log_path is None:
            return
        try:
            line = "%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), fmt % args)
            self.server.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.server.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass

    def _query(self) -> dict:
        parsed = urlparse(self.path)
        return {k: v[-1] for k, v in parse_qs(parsed.query, keep_blank_values=True).items()}

    def _parts(self) -> list[str]:
        parsed = urlparse(self.path)
        return [unquote(p) for p in parsed.path.split("/") if p]

    def _auth_ok(self) -> bool:
        token = self.server.token
        if not token:
            return True
        supplied = ""
        header = self.headers.get("Authorization", "") or ""
        if header.lower().startswith("bearer "):
            supplied = header[7:].strip()
        if not supplied:
            supplied = self._query().get("token", "")
        return hmac.compare_digest(str(supplied), str(token))

    def _send_json(self, code: int, obj: Any) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _send_text(self, code: int, text: str, ctype: str = "text/plain; charset=utf-8") -> None:
        body = text.encode("utf-8", "replace")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _error(self, code: int, message: str) -> None:
        self._send_json(code, {"error": message})

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8", "replace"))
        except (ValueError, TypeError):
            raise ValueError("JSON 格式错误")
        if not isinstance(obj, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return obj

    # ---------- 路由分发 ----------
    def do_GET(self):  # noqa: N802
        parts = self._parts()
        if not parts:
            return self._status_page()
        if parts[0] != "api":
            return self._error(404, "not found")
        if not self._auth_ok():
            return self._error(401, "unauthorized")
        query = self._query()
        try:
            if parts == ["api", "health"]:
                return self._send_json(200, {
                    "ok": True,
                    "version": __version__,
                    "pid": os.getpid(),
                    "sessions": len(self.server.registry.sessions),
                })
            if parts == ["api", "sessions"]:
                return self._send_json(200, [
                    _session_dict(s) for s in self.server.registry.list()
                ])
            if len(parts) == 3 and parts[:2] == ["api", "sessions"]:
                return self._get_session(parts[2])
            if len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "events":
                return self._sse(parts[2], query)
            if parts == ["api", "stats"]:
                return self._send_json(200, runs.stats())
            if parts == ["api", "runs"]:
                kind = query.get("kind") or None
                if kind is not None and kind not in runs.KINDS:
                    return self._error(400, f"未知 kind: {kind}")
                return self._send_json(200, runs.list_runs(kind))
            if len(parts) == 5 and parts[:2] == ["api", "runs"] and parts[4] == "files":
                kind, tag = parts[2], parts[3]
                if kind not in runs.KINDS:
                    return self._error(400, f"未知 kind: {kind}")
                try:
                    files = runs.list_files(kind, tag)
                except (ValueError, FileNotFoundError, OSError):
                    return self._error(404, "not found")
                return self._send_json(200, files)
            if len(parts) == 5 and parts[:2] == ["api", "runs"] and parts[4] == "file":
                kind, tag = parts[2], parts[3]
                if kind not in runs.KINDS:
                    return self._error(400, f"未知 kind: {kind}")
                name = query.get("name", "")
                tail = None
                if query.get("tail"):
                    try:
                        tail = int(query["tail"])
                    except ValueError:
                        tail = None
                try:
                    text = runs.read_file(kind, tag, name, tail=tail)
                except (ValueError, KeyError, FileNotFoundError, PermissionError, OSError):
                    return self._error(404, "not found")
                ctype = ("application/json; charset=utf-8"
                         if name.endswith(".json") else "text/plain; charset=utf-8")
                return self._send_text(200, text, ctype)
        except Exception as exc:  # noqa: BLE001
            return self._error(500, f"{type(exc).__name__}: {exc}")
        return self._error(404, "not found")

    def do_POST(self):  # noqa: N802
        parts = self._parts()
        if not parts or parts[0] != "api":
            return self._error(404, "not found")
        if not self._auth_ok():
            return self._error(401, "unauthorized")
        try:
            body = self._read_json()
        except ValueError as exc:
            return self._error(400, str(exc))
        try:
            if parts == ["api", "sessions"]:
                return self._create_session(body)
            if len(parts) == 4 and parts[:2] == ["api", "sessions"]:
                return self._session_action(parts[2], parts[3], body)
        except Exception as exc:  # noqa: BLE001
            return self._error(500, f"{type(exc).__name__}: {exc}")
        return self._error(404, "not found")

    def do_DELETE(self):  # noqa: N802
        parts = self._parts()
        if not parts or parts[0] != "api":
            return self._error(404, "not found")
        if not self._auth_ok():
            return self._error(401, "unauthorized")
        if len(parts) == 3 and parts[:2] == ["api", "sessions"]:
            return self._delete_session(parts[2])
        return self._error(404, "not found")

    # ---------- 具体路由 ----------
    def _status_page(self) -> None:
        try:
            html = WEB_INDEX.read_text(encoding="utf-8")
        except OSError:
            html = "<!doctype html><meta charset=utf-8><h1>cici_hub {{version}}</h1>"
        html = html.replace("{{version}}", __version__)
        return self._send_text(200, html, "text/html; charset=utf-8")

    def _get_session(self, sid: str) -> None:
        sess = self.server.registry.get(sid)
        if sess is None:
            return self._error(404, "session not found")
        return self._send_json(200, _session_dict(sess))

    def _default_tag(self, registry: Registry) -> str:
        base = "hub-" + time.strftime("%Y%m%d-%H%M%S")
        tag = base
        existing = {s.tag for s in registry.list()}
        runs_dir = runs.CTF_DIR / "runs"
        n = 1
        while tag in existing or (runs_dir / tag).exists():
            n += 1
            tag = f"{base}-{n}"
        return tag

    def _create_session(self, body: dict) -> None:
        kind = str(body.get("kind") or "ctf").strip().lower()
        if kind != "ctf":
            return self._error(400, "v0.1 只支持 kind=ctf（cici_lite 只读扫描产物）")
        workspace = str(body.get("workspace") or ".")
        model = str(body.get("model") or "")
        tag = str(body.get("tag") or "").strip() or self._default_tag(self.server.registry)
        tools = body.get("tools")
        if isinstance(tools, str):
            tools = [x.strip() for x in tools.split(",") if x.strip()]
        elif isinstance(tools, list):
            tools = [str(x) for x in tools]
        else:
            tools = None
        options = {
            "workspace": workspace,
            "model": model,
            "tools": tools,
            "multi": int(body.get("multi") or 0),
            "steps": body.get("steps"),
            "cost": body.get("cost"),
            "seconds": body.get("seconds"),
            "tag": tag,
        }
        sess = self.server.registry.create(
            kind=kind, tag=tag, workspace=workspace, model=model)
        try:
            sess.proc = self.server.adapter_factory(
                kind, sess, registry=self.server.registry, options=options)
        except Exception as exc:  # noqa: BLE001
            self.server.registry.remove(sess.id)
            return self._error(500, f"启动会话失败：{type(exc).__name__}: {exc}")
        sess.state = "idle"
        self.server.registry.save()
        return self._send_json(201, {"id": sess.id, "tag": sess.tag})

    def _delete_session(self, sid: str) -> None:
        sess = self.server.registry.get(sid)
        if sess is None:
            return self._error(404, "session not found")
        proc = sess.proc
        if proc is not None:
            try:
                proc.exit()
            except Exception:  # noqa: BLE001
                pass
            deadline = time.time() + 3.0
            while time.time() < deadline:
                try:
                    code = proc.poll()
                except Exception:  # noqa: BLE001
                    code = None
                if code is not None:
                    break
                time.sleep(0.05)
            else:
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        self.server.registry.mark_dead(sess)
        return self._send_json(200, {"ok": True, "id": sid, "state": "dead"})

    def _session_action(self, sid: str, action: str, body: dict) -> None:
        sess = self.server.registry.get(sid)
        if sess is None:
            return self._error(404, "session not found")
        if sess.state == "dead":
            return self._error(409, "session is dead")
        proc = sess.proc
        if proc is None:
            return self._error(409, "session has no running process")

        def call(fn):
            try:
                fn()
                return True
            except RuntimeError as exc:
                sess.state = "dead"
                self._error(409, str(exc))
                return False
            except Exception as exc:  # noqa: BLE001
                self._error(500, f"{type(exc).__name__}: {exc}")
                return False

        if action == "messages":
            text = str(body.get("text") or "")
            if not text.strip():
                return self._error(400, "text 不能为空")
            seq = self.server.registry.publish(sess, {"type": "user", "text": text})
            if not call(lambda: proc.user(text)):
                return
            return self._send_json(200, {"ok": True, "id": sid, "seq": seq})
        if action == "interrupt":
            if call(proc.cancel):
                return self._send_json(200, {"ok": True})
            return
        if action == "budget":
            kw = {}
            for key in ("steps", "cost", "seconds", "tokens"):
                if key in body and body[key] is not None:
                    kw[key] = body[key]
            if call(lambda: proc.budget(**kw)):
                return self._send_json(200, {"ok": True})
            return
        if action == "model":
            name = str(body.get("name") or "").strip()
            if not name:
                return self._error(400, "name 不能为空")
            fn = (lambda: proc.model(name)) if hasattr(proc, "model") else (lambda: proc.set_model(name))
            if call(fn):
                return self._send_json(200, {"ok": True})
            return
        if action == "tools":
            names = body.get("list")
            if isinstance(names, str):
                names = [x.strip() for x in names.split(",") if x.strip()]
            if not isinstance(names, list):
                return self._error(400, "list 必须是数组")
            if call(lambda: proc.tools([str(x) for x in names])):
                return self._send_json(200, {"ok": True})
            return
        if action == "setting":
            key = str(body.get("key") or "").strip()
            if not key:
                return self._error(400, "key 不能为空")
            if call(lambda: proc.setting(key, bool(body.get("on")))):
                return self._send_json(200, {"ok": True})
            return
        if action == "multi":
            try:
                n = int(body.get("n") or 0)
            except (TypeError, ValueError):
                return self._error(400, "n 必须是整数")
            if call(lambda: proc.multi(n)):
                return self._send_json(200, {"ok": True})
            return
        if action == "resume":
            tag = str(body.get("tag") or "").strip()
            if not tag:
                return self._error(400, "tag 不能为空")
            if call(lambda: proc.resume(tag)):
                return self._send_json(200, {"ok": True})
            return
        if action == "mcp":
            if call(proc.mcp):
                return self._send_json(200, {"ok": True})
            return
        if action == "team":
            payload = {k: body[k] for k in ("action", "role", "task") if k in body}
            if call(lambda: proc.team(payload)):
                return self._send_json(200, {"ok": True})
            return
        if action == "ctf":
            if call(lambda: proc.ctf(bool(body.get("on")))):
                return self._send_json(200, {"ok": True})
            return
        return self._error(404, "unknown action")

    # ---------- SSE ----------
    def _sse(self, sid: str, query: dict) -> None:
        sess = self.server.registry.get(sid)
        if sess is None:
            return self._error(404, "session not found")
        try:
            since = int(query.get("since") or 0)
        except (TypeError, ValueError):
            since = 0
        if since < 0:
            since = 0
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        q: queue.Queue = queue.Queue()
        self.server.registry.subscribe(sess, since, q)
        try:
            while True:
                try:
                    seq, obj = q.get(timeout=15.0)
                except queue.Empty:
                    try:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
                        break
                    continue
                event = dict(obj) if isinstance(obj, dict) else {"data": obj}
                event["seq"] = seq
                data = json.dumps(event, ensure_ascii=False)
                chunk = f"id: {seq}\ndata: {data}\n\n".encode("utf-8")
                try:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError, ValueError):
                    break
        finally:
            self.server.registry.unsubscribe(sess, q)


def make_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    token: Optional[str] = None,
    registry: Optional[Registry] = None,
    adapter_factory=None,
    ctf_dir=None,
    log_path=None,
) -> HubHTTPServer:
    if token is None:
        token = os.environ.get("CICI_HUB_TOKEN") or None
    if not _is_loopback(host) and not token:
        raise ValueError("非回环 host 必须设置 --token（或环境变量 CICI_HUB_TOKEN）")
    reg = registry if registry is not None else Registry(state_path=SESSIONS_FILE)
    return HubHTTPServer(
        (host, int(port)), HubHandler,
        registry=reg, token=token, adapter_factory=adapter_factory,
        ctf_dir=ctf_dir, log_path=log_path,
    )


def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
          token: Optional[str] = None, **kwargs) -> None:
    srv = make_server(host, port, token=token, **kwargs)
    host_s, port_n = srv.server_address[:2]
    auth = "token 已启用" if srv.token else "无 token（仅本机）"
    print(f"cici_hub {__version__} http://{host_s}:{port_n} · {auth}", flush=True)
    try:
        srv.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\ncici_hub 已停止", flush=True)
    finally:
        try:
            srv.server_close()
        except OSError:
            pass
