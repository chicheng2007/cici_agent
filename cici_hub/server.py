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

from . import __version__, discover, runs
from .adapters import make_adapter
from .jobs import JOBS_DIR, JOB_FINAL, JobManager
from .notify import Notifier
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
                 ctf_dir=None, log_path=None, notifier=None, jobs=None,
                 max_sessions=None, idle_kill=None, session_timeout=None):
        self.registry = registry
        self.token = token
        self.notifier = notifier if notifier is not None else Notifier()
        self.jobs = jobs
        self.max_sessions = int(max_sessions) if max_sessions else None
        self.idle_kill = float(idle_kill) if idle_kill else None
        self.session_timeout = float(session_timeout) if session_timeout else None
        self._notified: set[tuple[str, str]] = set()
        self._notify_lock = threading.Lock()
        self._bg_stop = threading.Event()
        self._bg_threads: list[threading.Thread] = []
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

    # ---------- 通知 / 治理 ----------
    def _once(self, sess, tag: str) -> bool:
        with self._notify_lock:
            key = (sess.id, tag)
            if key in self._notified:
                return False
            self._notified.add(key)
            return True

    def _notify_end(self, sess) -> None:
        if not self._once(sess, "end"):
            return
        self.notifier.send({"event": "session_end", "session": sess.id,
                            "kind": sess.kind, "tag": sess.tag,
                            "state": sess.state, "steps": sess.steps,
                            "cost": sess.cost})

    def _on_publish(self, sess, obj) -> None:
        if not isinstance(obj, dict):
            return
        kind = str(obj.get("kind") or obj.get("type") or "").strip().lower()
        data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        reason = str(data.get("reason") or "").strip().lower()
        if kind in ("finished", "awaiting_input", "ask", "done") and reason != "process-exit":
            answer = data.get("answer")
            if answer or reason in ("answer", "success"):
                if self._once(sess, "answer"):
                    self.notifier.send({"event": "answer", "session": sess.id,
                                        "kind": sess.kind, "tag": sess.tag,
                                        "reason": reason or None, "answer": answer,
                                        "steps": data.get("steps"),
                                        "cost": data.get("cost")})
        if (kind in ("process_exit", "process-exit", "exit")
                or (kind == "done" and reason == "process-exit")):
            self._notify_end(sess)

    def start_background(self, *, reap_interval: float = 0.5) -> None:
        if self.jobs is not None:
            self.jobs.start()
        t = threading.Thread(target=self._reap_loop, args=(float(reap_interval),), daemon=True)
        t.start()
        self._bg_threads.append(t)

    def _reap_loop(self, interval: float) -> None:
        while not self._bg_stop.is_set():
            try:
                self.reap_once()
            except Exception:  # noqa: BLE001
                pass
            self._bg_stop.wait(interval)

    def reap_once(self) -> None:
        """治理：进程已退出的标 dead；超时 / 空闲过久的会话自动收掉。"""
        now = time.time()
        for sess in self.registry.list():
            proc = sess.proc
            if sess.state == "dead":
                if proc is not None and proc.poll() is None:
                    try:
                        proc.kill()
                    except Exception:  # noqa: BLE001
                        pass
                continue
            if proc is not None and proc.poll() is not None:
                self.registry.mark_dead(sess)
                self._notify_end(sess)
                continue
            reason = None
            if self.session_timeout and now - sess.created_at > self.session_timeout:
                reason = "session-timeout"
            elif (self.idle_kill and sess.state == "idle"
                  and now - sess.updated_at > self.idle_kill):
                reason = "idle-kill"
            if reason is None:
                continue
            self.stop_session(sess, reason)

    def stop_session(self, sess, reason: str) -> None:
        proc = sess.proc
        if proc is not None:
            if reason == "session-timeout":
                try:
                    proc.cancel()
                except Exception:  # noqa: BLE001
                    pass
            try:
                proc.exit()
            except Exception:  # noqa: BLE001
                pass
        self.registry.publish(sess, {"kind": "hub", "data": {"event": reason,
                                                            "session": sess.id}})
        self.registry.mark_dead(sess)
        self._notify_end(sess)

    def stop_background(self) -> None:
        self._bg_stop.set()
        if self.jobs is not None:
            try:
                self.jobs.stop()
            except Exception:  # noqa: BLE001
                pass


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
                    "features": ["jobs", "external", "notify", "lite"],
                })
            if parts == ["api", "sessions"]:
                items = [_session_dict(s) for s in self.server.registry.list()]
                if str(query.get("external") or "").lower() in ("1", "true", "yes"):
                    known = {s.tag for s in self.server.registry.list()}
                    try:
                        limit = int(query.get("limit") or 50)
                    except ValueError:
                        limit = 50
                    items.extend(discover.discover(known_tags=known, limit=limit))
                return self._send_json(200, items)
            if len(parts) == 4 and parts[:2] == ["api", "external"]:
                kind, tag = parts[2], parts[3]
                if kind not in runs.KINDS:
                    return self._error(400, f"未知 kind: {kind}")
                known = {s.tag for s in self.server.registry.list()}
                row = discover.find(kind, tag, known_tags=known)
                if row is None:
                    return self._error(404, "external session not found")
                return self._send_json(200, row)
            if len(parts) == 3 and parts[:2] == ["api", "sessions"]:
                return self._get_session(parts[2])
            if len(parts) == 4 and parts[:2] == ["api", "sessions"] and parts[3] == "events":
                return self._sse(parts[2], query)
            if parts == ["api", "stats"]:
                by = query.get("by") or None
                kind = query.get("kind") or None
                if kind is not None and kind not in runs.KINDS:
                    return self._error(400, f"未知 kind: {kind}")
                return self._send_json(200, runs.stats(kind=kind, by=by))
            if parts == ["api", "jobs"]:
                jobs = self.server.jobs.list() if self.server.jobs is not None else []
                return self._send_json(200, [j.summary() for j in jobs])
            if len(parts) == 3 and parts[:2] == ["api", "jobs"]:
                job = self.server.jobs.get(parts[2]) if self.server.jobs is not None else None
                if job is None:
                    return self._error(404, "job not found")
                return self._send_json(200, job.to_dict())
            if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "events":
                return self._sse_job(parts[2], query)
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
            if parts == ["api", "shutdown"]:
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return self._send_json(200, {"ok": True, "stopping": True})
            if parts == ["api", "jobs"]:
                return self._create_job(body)
            if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "cancel":
                return self._job_cancel(parts[2])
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
        if len(parts) == 3 and parts[:2] == ["api", "jobs"]:
            return self._delete_job(parts[2])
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
        if kind not in ("ctf", "lite"):
            return self._error(400, f"未知 kind: {kind}（支持 ctf / lite）")
        max_sessions = getattr(self.server, "max_sessions", None)
        if max_sessions and self.server.registry.count_alive() >= int(max_sessions):
            return self._error(429, f"会话数已达上限（max_sessions={max_sessions}）；先 stop 一些或调大 --max-sessions")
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
        task = str(body.get("task") or "").strip()
        if task:
            options["task"] = task
        if kind == "ctf" and body.get("ctf"):
            options["ctf"] = True
        sess = self.server.registry.create(
            kind=kind, tag=tag, workspace=workspace, model=model)
        try:
            sess.proc = self.server.adapter_factory(
                kind, sess, registry=self.server.registry, options=options)
        except Exception as exc:  # noqa: BLE001
            self.server.registry.remove(sess.id)
            return self._error(500, f"启动会话失败：{type(exc).__name__}: {exc}")
        if kind == "lite" and task:
            try:
                sess.proc.user(task)
            except Exception as exc:  # noqa: BLE001
                try:
                    sess.proc.exit()
                except Exception:  # noqa: BLE001
                    pass
                self.server.registry.remove(sess.id)
                return self._error(500, f"发送任务失败：{type(exc).__name__}: {exc}")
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
        self.server._notify_end(sess)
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

    # ---------- jobs ----------
    def _create_job(self, body: dict) -> None:
        if self.server.jobs is None:
            return self._error(400, "jobs 未启用")
        try:
            job = self.server.jobs.create(body)
        except ValueError as exc:
            return self._error(400, str(exc))
        return self._send_json(201, job.to_dict())

    def _job_cancel(self, jid: str) -> None:
        if self.server.jobs is None:
            return self._error(400, "jobs 未启用")
        try:
            job = self.server.jobs.cancel(jid)
        except KeyError:
            return self._error(404, "job not found")
        return self._send_json(200, job.to_dict())

    def _delete_job(self, jid: str) -> None:
        if self.server.jobs is None:
            return self._error(400, "jobs 未启用")
        try:
            ok = self.server.jobs.delete(jid)
        except ValueError as exc:
            return self._error(409, str(exc))
        if not ok:
            return self._error(404, "job not found")
        return self._send_json(200, {"ok": True, "id": jid})

    def _sse_job(self, jid: str, query: dict) -> None:
        job = self.server.jobs.get(jid) if self.server.jobs is not None else None
        if job is None:
            return self._error(404, "job not found")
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
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        q: queue.Queue = queue.Queue()
        job.subscribe(since, q)
        try:
            while True:
                try:
                    seq, obj = q.get(timeout=15.0)
                except queue.Empty:
                    if job.state in JOB_FINAL:
                        break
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
                if job.state in JOB_FINAL and isinstance(obj, dict) and obj.get("event") == "job":
                    break
        finally:
            job.unsubscribe(q)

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
    notifier=None,
    notify_cmd: Optional[str] = None,
    notify_webhook: Optional[str] = None,
    jobs_dir=None,
    max_sessions: Optional[int] = None,
    idle_kill: Optional[float] = None,
    session_timeout: Optional[float] = None,
    prune_dead: bool = False,
    resume_jobs: bool = True,
    start_background: bool = True,
) -> HubHTTPServer:
    if token is None:
        token = os.environ.get("CICI_HUB_TOKEN") or None
    if not _is_loopback(host) and not token:
        raise ValueError("非回环 host 必须设置 --token（或环境变量 CICI_HUB_TOKEN）")
    reg = registry if registry is not None else Registry(state_path=SESSIONS_FILE)
    if prune_dead:
        reg.prune_dead()
    notif = notifier if notifier is not None else Notifier(cmd=notify_cmd, webhook=notify_webhook)
    srv = HubHTTPServer(
        (host, int(port)), HubHandler,
        registry=reg, token=token, adapter_factory=adapter_factory,
        ctf_dir=ctf_dir, log_path=log_path, notifier=notif,
        max_sessions=max_sessions, idle_kill=idle_kill,
        session_timeout=session_timeout,
    )
    jdir = JOBS_DIR if jobs_dir is None else jobs_dir
    srv.jobs = JobManager(
        reg, srv.adapter_factory, jobs_dir=jdir, notify=notif,
        max_sessions=srv.max_sessions, ctf_dir=srv.ctf_dir,
        resume=resume_jobs,
    )
    reg.on_publish = srv._on_publish
    if start_background:
        srv.start_background()
    return srv


def serve(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
          token: Optional[str] = None, **kwargs) -> None:
    srv = make_server(host, port, token=token, **kwargs)
    host_s, port_n = srv.server_address[:2]
    auth = "token 已启用" if srv.token else "无 token（仅本机）"
    print(f"cici_hub {__version__} http://{host_s}:{port_n} · {auth}", flush=True)
    print("jobs: %d 个（含未完成续跑）· 通知：%s" % (
        len(srv.jobs.list()) if srv.jobs is not None else 0,
        "已启用" if srv.notifier.enabled else "关"), flush=True)
    try:
        srv.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\ncici_hub 已停止", flush=True)
    finally:
        srv.stop_background()
        try:
            srv.server_close()
        except OSError:
            pass
