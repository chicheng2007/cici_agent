"""批量任务队列（hub v0.2）：把多道题 / 多个会话排进队列，按并发上限自动起停。

- `create(body)` 建任务：items（每项一个 challenge / prompt）、parallel、默认参数
- 调度线程 `tick()`：轮询运行中的会话，抓到 `finished` / `fatal` 事件后收结果并关会话；
  有空位就把 queued 的项起成会话（每个会话 = 一个 adapter 子进程）
- 事件：`job`（状态变化）/ `item`（单项变化），支持 SSE `subscribe(since, q)`
- 落盘：`<jobs_dir>/<job_id>.json`（原子写）；daemon 重启后把未完成任务的 running 项回退
  成 queued 继续跑（受 `resume=True` 控制）
- 单测可注入 `adapter_factory(kind, sess, *, registry, options)`（与 server 用同一个）
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from . import runs

JOBS_DIR = Path(__file__).resolve().parent / "state" / "jobs"
ITEM_FINAL = ("done", "failed", "error", "cancelled")
JOB_FINAL = ("done", "partial", "error", "cancelled")
EVENT_CAP = 500
OK_REASONS = ("answer", "success")
FAIL_REASONS = ("fatal", "error")
DEFAULT_PROMPT = ("解这道题：{challenge}。工作区里有题目文件，自己看文件、跑命令、写脚本，"
                  "拿到 flag 后直接给出 flag。")


def new_job_id() -> str:
    return "j" + uuid.uuid4().hex[:8]


class JobItem:
    def __init__(self, index: int, challenge: str, *, prompt: str = "",
                 workspace: Optional[str] = None, model: Optional[str] = None,
                 tag: Optional[str] = None, kind: Optional[str] = None,
                 tools=None, steps=None, cost=None, seconds=None, multi=None):
        self.index = int(index)
        self.challenge = str(challenge)
        self.prompt = str(prompt or "")
        self.workspace = workspace
        self.model = model
        self.tag = tag
        self.kind = kind
        self.tools = tools
        self.steps = steps
        self.cost = cost
        self.seconds = seconds
        self.multi = multi
        self.status = "queued"          # queued | running | done | failed | error | cancelled
        self.session_id: Optional[str] = None
        self.actual_tag: Optional[str] = None
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None
        self.result: Optional[dict] = None
        self.error: Optional[str] = None

    @property
    def final(self) -> bool:
        return self.status in ITEM_FINAL

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "challenge": self.challenge,
            "status": self.status,
            "session": self.session_id,
            "tag": self.actual_tag,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
        }

    def save_dict(self) -> dict:
        d = self.to_dict()
        d.update({
            "prompt": self.prompt,
            "workspace": self.workspace,
            "model": self.model,
            "tag_override": self.tag,
            "kind": self.kind,
            "tools": self.tools,
            "steps": self.steps,
            "cost": self.cost,
            "seconds": self.seconds,
            "multi": self.multi,
        })
        return d

    @classmethod
    def from_dict(cls, row: dict) -> "JobItem":
        item = cls(int(row.get("index") or 0), str(row.get("challenge") or ""),
                   prompt=str(row.get("prompt") or ""),
                   workspace=row.get("workspace"), model=row.get("model"),
                   tag=row.get("tag_override"), kind=row.get("kind"),
                   tools=row.get("tools"), steps=row.get("steps"),
                   cost=row.get("cost"), seconds=row.get("seconds"),
                   multi=row.get("multi"))
        item.status = str(row.get("status") or "queued")
        item.session_id = row.get("session")
        item.actual_tag = row.get("tag")
        item.started_at = row.get("started_at")
        item.finished_at = row.get("finished_at")
        item.result = row.get("result")
        item.error = row.get("error")
        return item


class Job:
    def __init__(self, job_id: str, items: list[JobItem], *, parallel: int = 2,
                 defaults: Optional[dict] = None, created_at: Optional[float] = None):
        self.id = str(job_id)
        self.items = list(items)
        self.parallel = max(1, int(parallel or 1))
        self.defaults = dict(defaults or {})
        self.created_at = float(created_at or time.time())
        self.updated_at = self.created_at
        self.state = "queued"           # queued | running | done | partial | error | cancelled
        self.seq = 0
        self.events: list[tuple[int, dict]] = []
        self.subs: list[queue.Queue] = []
        self.lock = threading.Lock()
        self.notified_final = False

    # ---------- 事件 ----------
    def publish(self, obj: dict) -> int:
        with self.lock:
            self.seq += 1
            seq = self.seq
            self.events.append((seq, obj))
            del self.events[:-EVENT_CAP]
            self.updated_at = time.time()
            subs = list(self.subs)
        for q in subs:
            try:
                q.put_nowait((seq, obj))
            except queue.Full:
                pass
        return seq

    def subscribe(self, since: int, q: queue.Queue) -> queue.Queue:
        since = int(since or 0)
        with self.lock:
            for seq, obj in self.events:
                if seq > since:
                    q.put((seq, obj))
            self.subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            try:
                self.subs.remove(q)
            except ValueError:
                pass

    # ---------- 统计 ----------
    def counts(self) -> dict:
        out = {k: 0 for k in ("queued", "running", "done", "failed", "error", "cancelled")}
        for it in self.items:
            out[it.status] = out.get(it.status, 0) + 1
        return out

    def summary(self) -> dict:
        return {
            "id": self.id,
            "state": self.state,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "parallel": self.parallel,
            "total": len(self.items),
            "counts": self.counts(),
        }

    def to_dict(self, *, include_events: bool = False) -> dict:
        d = self.summary()
        d["defaults"] = dict(self.defaults)
        d["items"] = [it.to_dict() for it in self.items]
        if include_events:
            d["seq"] = self.seq
            d["events"] = [{"seq": s, **obj} for s, obj in self.events]
        return d

    def save_dict(self) -> dict:
        return {
            "id": self.id,
            "state": self.state,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "parallel": self.parallel,
            "defaults": dict(self.defaults),
            "items": [it.save_dict() for it in self.items],
        }


def _last_result(sess) -> tuple[Optional[dict], Optional[str]]:
    """从会话事件里找本轮结果：返回 (result, fatal_error)。"""
    try:
        events = list(sess.events)
    except Exception:  # noqa: BLE001
        events = []
    fatal = None
    for _seq, obj in reversed(events):
        if not isinstance(obj, dict):
            continue
        kind = str(obj.get("kind") or "").strip().lower()
        data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        if kind in ("finished", "awaiting_input", "ask", "done"):
            if "reason" in data or "answer" in data:
                reason = str(data.get("reason") or "").strip().lower()
                if reason == "process-exit":
                    continue            # 进程退出不是一轮的结果
                return {
                    "ok": reason in OK_REASONS,
                    "reason": reason or None,
                    "answer": data.get("answer"),
                    "steps": data.get("steps"),
                    "cost": data.get("cost"),
                    "usage": data.get("usage"),
                }, None
        if kind in ("fatal", "error") and fatal is None:
            fatal = str(data.get("error") or data.get("text") or "fatal")[:500]
    return None, fatal


class JobManager:
    def __init__(
        self,
        registry,
        adapter_factory: Callable[..., Any],
        *,
        jobs_dir: str | Path | None = JOBS_DIR,
        notify=None,
        max_sessions: Optional[int] = None,
        ctf_dir: str | Path | None = None,
        poll_interval: float = 0.2,
        resume: bool = True,
    ):
        self.registry = registry
        self.adapter_factory = adapter_factory
        self.jobs: dict[str, Job] = {}
        self.lock = threading.RLock()
        self.jobs_dir = Path(jobs_dir) if jobs_dir is not None else None
        self.notify = notify
        self.max_sessions = max_sessions
        self.ctf_dir = Path(ctf_dir) if ctf_dir is not None else runs.CTF_DIR
        self.poll_interval = float(poll_interval)
        self.resume = bool(resume)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        if self.jobs_dir is not None and self.resume:
            self._load()

    # ---------- 持久化 ----------
    def _save(self, job: Job) -> None:
        if self.jobs_dir is None:
            return
        try:
            self.jobs_dir.mkdir(parents=True, exist_ok=True)
            path = self.jobs_dir / f"{job.id}.json"
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(job.save_dict(), ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    def _load(self) -> None:
        if self.jobs_dir is None or not self.jobs_dir.is_dir():
            return
        for path in sorted(self.jobs_dir.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            items = [JobItem.from_dict(x) for x in raw.get("items") or [] if isinstance(x, dict)]
            job = Job(str(raw["id"]), items, parallel=int(raw.get("parallel") or 2),
                      defaults=raw.get("defaults") if isinstance(raw.get("defaults"), dict) else {},
                      created_at=float(raw.get("created_at") or time.time()))
            job.state = str(raw.get("state") or "queued")
            if job.state not in JOB_FINAL:
                # daemon 重启：运行中的项已失去子进程 → 回退成 queued 继续跑
                for it in job.items:
                    if it.status == "running":
                        it.status = "queued"
                        it.session_id = None
                        it.started_at = None
                job.state = "queued"
            self.jobs[job.id] = job

    # ---------- 创建 / 查询 ----------
    def create(self, body: dict) -> Job:
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("items 不能为空（每项含 challenge 或 prompt）")
        defaults = {}
        for key in ("kind", "model", "workspace", "tools", "steps", "cost",
                    "seconds", "multi"):
            if key in body and body[key] is not None:
                defaults[key] = body[key]
        items: list[JobItem] = []
        for idx, raw in enumerate(raw_items):
            if isinstance(raw, str):
                raw = {"challenge": raw}
            if not isinstance(raw, dict):
                raise ValueError(f"items[{idx}] 必须是对象或字符串")
            challenge = str(raw.get("challenge") or "").strip()
            prompt = str(raw.get("prompt") or "").strip()
            if not challenge and not prompt:
                raise ValueError(f"items[{idx}] 需要 challenge（或 prompt）")
            if challenge and not runs.valid_tag(challenge):
                raise ValueError(f"items[{idx}] challenge 非法：{challenge!r}")
            tools = raw.get("tools")
            if isinstance(tools, str):
                tools = [x.strip() for x in tools.split(",") if x.strip()]
            elif not isinstance(tools, list):
                tools = None
            items.append(JobItem(idx, challenge or f"item{idx}", prompt=prompt,
                                 workspace=raw.get("workspace"), model=raw.get("model"),
                                 tag=raw.get("tag"), kind=raw.get("kind"), tools=tools,
                                 steps=raw.get("steps"), cost=raw.get("cost"),
                                 seconds=raw.get("seconds"), multi=raw.get("multi")))
        parallel = body.get("parallel")
        try:
            parallel = max(1, min(16, int(parallel or 2)))
        except (TypeError, ValueError):
            parallel = 2
        job = Job(new_job_id(), items, parallel=parallel, defaults=defaults)
        with self.lock:
            self.jobs[job.id] = job
        job.publish({"event": "job", "id": job.id, "state": job.state,
                     "total": len(job.items)})
        self._save(job)
        return job

    def get(self, job_id: str) -> Optional[Job]:
        with self.lock:
            return self.jobs.get(str(job_id))

    def list(self) -> list[Job]:
        with self.lock:
            items = list(self.jobs.values())
        items.sort(key=lambda j: j.updated_at, reverse=True)
        return items

    def delete(self, job_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(str(job_id))
            if job is None:
                return False
            if job.state not in JOB_FINAL:
                raise ValueError("任务未结束，先 cancel")
            self.jobs.pop(job.id, None)
        if self.jobs_dir is not None:
            try:
                (self.jobs_dir / f"{job.id}.json").unlink()
            except OSError:
                pass
        return True

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job is None:
            raise KeyError("job not found")
        for it in job.items:
            if it.final:
                continue
            was_running = it.status == "running"
            it.status = "cancelled"
            it.finished_at = time.time()
            if was_running and it.session_id:
                self._stop_session(it.session_id)
                it.session_id = None
            job.publish({"event": "item", "id": job.id, "index": it.index,
                         "challenge": it.challenge, "status": "cancelled"})
        self._refresh(job)
        self._save(job)
        return job

    # ---------- 调度 ----------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=2.0)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(self.poll_interval)

    def tick(self) -> None:
        for job in self.list():
            if job.state in JOB_FINAL:
                continue
            self._poll(job)
            self._dispatch(job)
            self._refresh(job)

    def _stop_session(self, sid: str) -> None:
        sess = self.registry.get(sid)
        if sess is None:
            return
        proc = sess.proc
        if proc is not None:
            try:
                proc.exit()
            except Exception:  # noqa: BLE001
                pass
        self.registry.mark_dead(sess)

    def _finish_item(self, job: Job, it: JobItem, status: str, *, result=None,
                     error: Optional[str] = None) -> None:
        it.status = status
        it.result = result
        it.error = error
        it.finished_at = time.time()
        if it.session_id:
            self._stop_session(it.session_id)
            it.session_id = None
        job.publish({"event": "item", "id": job.id, "index": it.index,
                     "challenge": it.challenge, "status": status,
                     "result": result, "error": error})

    def _poll(self, job: Job) -> None:
        for it in job.items:
            if it.status != "running" or not it.session_id:
                continue
            sess = self.registry.get(it.session_id)
            if sess is None:
                self._finish_item(job, it, "error", error="会话丢失")
                continue
            result, fatal = _last_result(sess)
            if result is not None:
                if result.get("ok"):
                    self._finish_item(job, it, "done", result=result)
                elif result.get("reason") in FAIL_REASONS:
                    self._finish_item(job, it, "error", result=result,
                                      error=str(result.get("answer") or result.get("reason")))
                else:
                    self._finish_item(job, it, "failed", result=result)
                continue
            if fatal is not None:
                self._finish_item(job, it, "error", error=fatal)
                continue
            if sess.state == "dead":
                self._finish_item(job, it, "error", error="会话已退出（没有结果）")

    def _dispatch(self, job: Job) -> None:
        running = sum(1 for it in job.items if it.status == "running")
        if running >= job.parallel:
            return
        for it in job.items:
            if running >= job.parallel:
                break
            if it.status != "queued":
                continue
            if self.max_sessions is not None and self.registry.count_alive() >= int(self.max_sessions):
                break
            try:
                self._launch(job, it)
            except Exception as exc:  # noqa: BLE001
                self._finish_item(job, it, "error", error=f"启动失败：{type(exc).__name__}: {exc}")
                continue
            running += 1

    def _launch(self, job: Job, it: JobItem) -> None:
        d = job.defaults
        kind = str(it.kind or d.get("kind") or "ctf").strip().lower()
        if kind not in ("ctf", "lite"):
            raise ValueError(f"未知 kind: {kind}")
        model = it.model if it.model is not None else d.get("model")
        workspace = it.workspace if it.workspace is not None else d.get("workspace")
        if not workspace:
            if kind == "ctf" and it.challenge:
                workspace = str(self.ctf_dir / "challenges" / it.challenge)
            else:
                workspace = "."
        tools = it.tools if it.tools is not None else d.get("tools")
        if isinstance(tools, str):
            tools = [x.strip() for x in tools.split(",") if x.strip()]
        steps = it.steps if it.steps is not None else d.get("steps")
        cost = it.cost if it.cost is not None else d.get("cost")
        seconds = it.seconds if it.seconds is not None else d.get("seconds")
        multi = it.multi if it.multi is not None else d.get("multi")
        tag = it.tag or f"{job.id}-{it.challenge}"
        prompt = it.prompt or DEFAULT_PROMPT.format(challenge=it.challenge)

        sess = self.registry.create(kind=kind, tag=tag, workspace=str(workspace),
                                    model=str(model or ""))
        options: dict[str, Any] = {
            "workspace": str(workspace), "model": str(model or ""),
            "tools": tools, "multi": int(multi or 0), "steps": steps,
            "cost": cost, "seconds": seconds, "tag": tag,
        }
        if kind == "ctf":
            options["task"] = prompt
            options["ctf"] = True
        try:
            adapter = self.adapter_factory(kind, sess, registry=self.registry, options=options)
        except Exception:
            self.registry.remove(sess.id)
            raise
        sess.proc = adapter
        if kind == "lite":
            try:
                adapter.user(prompt)
            except Exception as exc:  # noqa: BLE001
                self._finish_item(job, it, "error", error=f"发送任务失败：{exc}")
                return
        it.status = "running"
        it.session_id = sess.id
        it.actual_tag = tag
        it.started_at = time.time()
        job.publish({"event": "item", "id": job.id, "index": it.index,
                     "challenge": it.challenge, "status": "running",
                     "session": sess.id, "tag": tag})
        self._save(job)

    def _refresh(self, job: Job) -> None:
        counts = job.counts()
        if counts["queued"] or counts["running"]:
            new_state = "running" if counts["running"] else "queued"
        else:
            total = len(job.items)
            if counts["done"] == total:
                new_state = "done"
            elif counts["cancelled"] == total:
                new_state = "cancelled"
            elif counts["error"] == total:
                new_state = "error"
            elif counts["error"] or counts["failed"] or counts["cancelled"]:
                new_state = "partial"
            else:
                new_state = "done"
        if new_state != job.state:
            job.state = new_state
            job.publish({"event": "job", "id": job.id, "state": new_state,
                         "counts": counts})
            self._save(job)
        if new_state in JOB_FINAL and not job.notified_final:
            job.notified_final = True
            self._save(job)
            if self.notify is not None and getattr(self.notify, "enabled", False):
                self.notify.send({
                    "event": "job_done",
                    "job": job.id,
                    "state": new_state,
                    "counts": counts,
                    "total": len(job.items),
                    "results": [
                        {"index": it.index, "challenge": it.challenge,
                         "status": it.status,
                         "ok": bool((it.result or {}).get("ok")),
                         "answer": (it.result or {}).get("answer"),
                         "steps": (it.result or {}).get("steps"),
                         "cost": (it.result or {}).get("cost")}
                        for it in job.items
                    ],
                })
