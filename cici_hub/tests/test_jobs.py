from __future__ import annotations

import threading

from cici_hub.jobs import JobManager
from cici_hub.registry import Registry


class FakeAdapter:
    def __init__(self, sess, registry, options):
        self.sess = sess
        self.registry = registry
        self.options = options
        self.lines: list[dict] = []
        self._exited = threading.Event()

    @property
    def pid(self):
        return 5151

    def user(self, text):
        self.lines.append({"type": "user", "text": text})

    def cancel(self):
        self.lines.append({"type": "cancel"})

    def exit(self):
        self.lines.append({"type": "exit"})
        self._exited.set()

    def poll(self):
        return 0 if self._exited.is_set() else None

    def kill(self):
        self._exited.set()


def make_mgr(tmp_path, **kw):
    reg = Registry(state_path=None)
    created = []

    def factory(kind, sess, *, registry, options):
        a = FakeAdapter(sess, registry, options)
        created.append(a)
        return a

    mgr = JobManager(reg, factory, jobs_dir=tmp_path / "jobs", **kw)
    mgr.ctf_dir = tmp_path / "ctf"
    return mgr, reg, created


def finish(reg, sess, *, reason="answer", answer="flag{demo}", steps=3, cost=0.02):
    reg.publish(sess, {"kind": "finished", "data": {
        "reason": reason, "answer": answer, "steps": steps, "cost": cost}})


def test_parallel_queue_and_done(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    job = mgr.create({"parallel": 1, "model": "m1",
                      "items": [{"challenge": "misc1"}, {"challenge": "misc2"}]})
    assert job.state == "queued"
    mgr.tick()
    # 并发 1：只起第一个
    assert len(created) == 1
    assert [it.status for it in job.items] == ["running", "queued"]
    assert job.state == "running"
    # ctf 任务：--task 走 options，且启用 ctf 模式
    opt = created[0].options
    assert opt["task"].startswith("解这道题：misc1") and opt["ctf"] is True
    assert opt["workspace"].endswith("challenges/misc1")
    sess = reg.get(job.items[0].session_id)
    finish(reg, sess, answer="flag{one}")
    mgr.tick()
    # 同一 tick 里：收掉第一项 → 空出槽位 → 起第二项
    assert [it.status for it in job.items] == ["done", "running"]
    assert job.items[0].result["answer"] == "flag{one}"
    assert sess.state == "dead"          # 收结果后关掉会话
    assert len(created) == 2
    sess2 = reg.get(job.items[1].session_id)
    finish(reg, sess2, answer="flag{two}", steps=5, cost=0.03)
    mgr.tick()
    assert job.state == "done"
    assert job.counts()["done"] == 2
    assert job.items[1].result["steps"] == 5 and job.items[1].result["cost"] == 0.03
    summary = job.summary()
    assert summary["total"] == 2 and summary["counts"]["done"] == 2


def test_fatal_marks_error_and_job_partial(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    job = mgr.create({"parallel": 2, "items": [{"challenge": "a"}, {"challenge": "b"}]})
    mgr.tick()
    assert len(created) == 2
    s1 = reg.get(job.items[0].session_id)
    s2 = reg.get(job.items[1].session_id)
    reg.publish(s1, {"kind": "fatal", "data": {"error": "缺 key"}})
    finish(reg, s2, reason="budget", answer=None)
    mgr.tick()
    assert job.items[0].status == "error" and "缺 key" in job.items[0].error
    assert job.items[1].status == "failed" and job.items[1].result["ok"] is False
    assert job.state == "partial"


def test_cancel_job(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    job = mgr.create({"parallel": 1, "items": [{"challenge": "a"}, {"challenge": "b"}]})
    mgr.tick()
    assert len(created) == 1
    mgr.cancel(job.id)
    assert job.state == "cancelled"
    assert [it.status for it in job.items] == ["cancelled", "cancelled"]
    assert {"type": "exit"} in created[0].lines
    mgr.tick()
    assert len(created) == 1             # 取消后不再起新会话


def test_lite_item_gets_user_prompt(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    job = mgr.create({"parallel": 1, "kind": "lite",
                      "items": [{"challenge": "t1", "prompt": "列目录"}]})
    mgr.tick()
    assert created[0].lines[0] == {"type": "user", "text": "列目录"}
    assert created[0].options["kind"] if "kind" in created[0].options else True
    sess = reg.get(job.items[0].session_id)
    assert sess.kind == "lite"
    finish(reg, sess, answer="ok")
    mgr.tick()
    assert job.state == "done"


def test_max_sessions_blocks_dispatch(tmp_path):
    reg = Registry(state_path=None)
    created = []

    def factory(kind, sess, *, registry, options):
        a = FakeAdapter(sess, registry, options)
        created.append(a)
        return a

    # 占满一个会话
    reg.create(kind="ctf", tag="busy", workspace=".", model="m")
    mgr = JobManager(reg, factory, jobs_dir=tmp_path / "jobs", max_sessions=1)
    mgr.ctf_dir = tmp_path / "ctf"
    job = mgr.create({"parallel": 2, "items": [{"challenge": "a"}]})
    mgr.tick()
    assert created == [] and job.items[0].status == "queued"


def test_persistence_and_resume(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    job = mgr.create({"parallel": 1, "items": [{"challenge": "a"}, {"challenge": "b"}]})
    mgr.tick()
    jid = job.id
    assert (tmp_path / "jobs" / f"{jid}.json").is_file()
    # 新建 manager 模拟 daemon 重启：running 项回退 queued，任务可继续
    mgr2, reg2, created2 = make_mgr(tmp_path)
    loaded = mgr2.get(jid)
    assert loaded is not None and loaded.state == "queued"
    assert [it.status for it in loaded.items] == ["queued", "queued"]
    mgr2.tick()
    assert len(created2) == 1 and loaded.items[0].status == "running"


def test_delete_requires_final(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    job = mgr.create({"parallel": 1, "items": [{"challenge": "a"}]})
    mgr.tick()
    try:
        mgr.delete(job.id)
        raise AssertionError("未结束的任务不该能删")
    except ValueError:
        pass
    finish(reg, reg.get(job.items[0].session_id))
    mgr.tick()
    assert mgr.delete(job.id) is True
    assert mgr.get(job.id) is None
    assert not (tmp_path / "jobs" / f"{job.id}.json").exists()


def test_bad_create_body(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    for body in ({}, {"items": []}, {"items": [{}]}, {"items": [{"challenge": "../x"}]}):
        try:
            mgr.create(body)
            raise AssertionError(f"应该拒绝：{body}")
        except ValueError:
            pass


def test_job_events_published(tmp_path):
    mgr, reg, created = make_mgr(tmp_path)
    job = mgr.create({"parallel": 1, "items": [{"challenge": "a"}]})
    mgr.tick()
    kinds = [(e.get("event"), e.get("status") or e.get("state")) for _s, e in job.events]
    assert ("item", "running") in kinds
    finish(reg, reg.get(job.items[0].session_id))
    mgr.tick()
    kinds = [(e.get("event"), e.get("status") or e.get("state")) for _s, e in job.events]
    assert ("item", "done") in kinds and ("job", "done") in kinds
