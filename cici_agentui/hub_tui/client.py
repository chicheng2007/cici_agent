"""HubClient —— hub_tui 自己的 HTTP 客户端（标准库 urllib；不依赖 agentui 的后端）。

只覆盖控制台要用的接口：会话列表 / 新建 / 删除、任务列表 / 详情 / 提交 / 取消。
聊天（attach）由 agentui 现有 HubBackend（`--session <id>`）负责，本模块不碰 SSE。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional


class HubClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8787", token: Optional[str] = None,
                 *, workspace: str = ".", model: Optional[str] = None,
                 timeout: float = 10.0) -> None:
        self.base_url = str(base_url).rstrip("/")
        self.token = token
        self.workspace = workspace
        self.model = model
        self.timeout = float(timeout)

    # ---------- 基础 ----------
    def _headers(self) -> dict:
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _req(self, method: str, path: str, body: Any = None) -> Any:
        url = self.base_url + path
        headers = self._headers()
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            msg = raw
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and parsed.get("error"):
                    msg = str(parsed["error"])
            except (ValueError, TypeError):
                pass
            raise RuntimeError(f"{method} {path} → HTTP {exc.code}: {msg or exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"无法连接 hub {self.base_url}: {exc.reason}") from exc
        if not raw.strip():
            return {}
        try:
            return json.loads(raw)
        except ValueError:
            return {"raw": raw}

    def health(self) -> dict:
        data = self._req("GET", "/api/health")
        return data if isinstance(data, dict) else {}

    # ---------- 会话 ----------
    def list_sessions(self, include_external: bool = True) -> list:
        path = "/api/sessions?external=1" if include_external else "/api/sessions"
        data = self._req("GET", path)
        if isinstance(data, dict):
            data = data.get("sessions") or []
        return data if isinstance(data, list) else []

    def get_external(self, kind: str, tag: str) -> dict:
        """外部会话（hub 没起、磁盘上有产物）的只读详情。"""
        return self._req("GET", f"/api/external/{urllib.parse.quote(str(kind))}/"
                                f"{urllib.parse.quote(str(tag))}")

    def create_session(self, *, kind: str = "ctf", workspace: Optional[str] = None,
                       model: Optional[str] = None, task: Optional[str] = None,
                       ctf: bool = False, tag: Optional[str] = None) -> dict:
        body: dict = {"kind": str(kind or "ctf"),
                      "workspace": str(workspace if workspace is not None else self.workspace)}
        if model:
            body["model"] = str(model)
        if task:
            body["task"] = str(task)
        if ctf:
            body["ctf"] = True
        if tag:
            body["tag"] = str(tag)
        res = self._req("POST", "/api/sessions", body)
        if not isinstance(res, dict) or not res.get("id"):
            raise RuntimeError(f"hub 未返回会话 id: {res!r}")
        return res

    def delete_session(self, sid: str):
        return self._req("DELETE", f"/api/sessions/{urllib.parse.quote(str(sid))}")

    # ---------- 任务 ----------
    def list_jobs(self) -> list:
        data = self._req("GET", "/api/jobs")
        if isinstance(data, dict):
            data = data.get("jobs") or []
        return data if isinstance(data, list) else []

    def get_job(self, job_id: str) -> dict:
        return self._req("GET", f"/api/jobs/{urllib.parse.quote(str(job_id))}")

    def submit_job(self, items, *, parallel: int = 2, kind: Optional[str] = None,
                   model: Optional[str] = None, workspace: Optional[str] = None,
                   steps=None, cost=None, seconds=None) -> dict:
        body: dict = {"items": list(items), "parallel": int(parallel or 2)}
        for key, val in (("kind", kind), ("model", model), ("workspace", workspace),
                         ("steps", steps), ("cost", cost), ("seconds", seconds)):
            if val is not None:
                body[key] = val
        res = self._req("POST", "/api/jobs", body)
        if not isinstance(res, dict) or not res.get("id"):
            raise RuntimeError(f"hub 未返回任务 id: {res!r}")
        return res

    def cancel_job(self, job_id: str) -> dict:
        return self._req("POST", f"/api/jobs/{urllib.parse.quote(str(job_id))}/cancel", {})
