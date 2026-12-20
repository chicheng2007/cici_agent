"""record.py 与 resume 穷尽测试：落盘、重建、元信息继承、续跑校验。"""
import json

import pytest

from cici.core import (
    Budget, FormatError, Kernel, MockLLM, Recorder, Task,
    answer, call, load_messages, load_state, read_events,
    verify_pairing,
)
from cici.core.record import _check_version, _meta_of, _rebuild, load_meta


def _write(p, rows):
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                 encoding="utf-8")


def _row(kind, seq, data, **kw):
    return {"v": 1, "run_id": kw.get("run_id", "r1"), "model": kw.get("model"),
            "epoch": kw.get("epoch", 0), "seq": seq, "step": kw.get("step", 1),
            "t": 1.0, "kind": kind, "data": data}


# ============================================================ read_events
class TestReadEvents:
    def test_missing_file(self, tmp_path):
        assert read_events(tmp_path / "none.jsonl") == []

    def test_reads_all(self, tmp_path):
        p = tmp_path / "r.jsonl"
        _write(p, [_row("message", 1, {"role": "user", "content": "a"}),
                   _row("done", 2, {"reason": "answer"})])
        assert len(read_events(p)) == 2

    def test_skips_bad_lines(self, tmp_path):
        p = tmp_path / "r.jsonl"
        p.write_text("bad json\n\n" + json.dumps(_row("message", 1, {"x": 1})) + "\n",
                     encoding="utf-8")
        assert len(read_events(p)) == 1

    def test_skips_non_dict_rows(self, tmp_path):
        p = tmp_path / "r.jsonl"
        p.write_text('"a string"\n[1,2]\n' + json.dumps(_row("message", 1, {"x": 1})) + "\n",
                     encoding="utf-8")
        assert len(read_events(p)) == 1

    def test_empty_file(self, tmp_path):
        p = tmp_path / "r.jsonl"
        p.write_text("", encoding="utf-8")
        assert read_events(p) == []


# =============================================================== _meta_of
class TestMetaOf:
    def test_first_row_with_run_id(self):
        rows = [_row("message", 1, {}, run_id="A", model="m"),
                _row("message", 2, {}, run_id="B")]
        assert _meta_of(rows)["run_id"] == "A"

    def test_no_run_id(self):
        row = _row("message", 1, {})
        del row["run_id"]
        assert _meta_of([row]) == {}

    def test_load_meta(self, tmp_path):
        p = tmp_path / "r.jsonl"
        _write(p, [_row("message", 1, {}, run_id="XYZ", model="m2")])
        meta = load_meta(p)
        assert meta["run_id"] == "XYZ" and meta["model"] == "m2"


# ============================================================ Recorder 写
class TestRecorderWrite:
    def test_creates_parent_dir(self, tmp_path):
        p = tmp_path / "sub" / "dir" / "r.jsonl"
        rec = Recorder(p)
        rec.append("message", 1, {"role": "user", "content": "x"})
        rec.close()
        assert p.exists()

    def test_row_shape(self, tmp_path):
        p = tmp_path / "r.jsonl"
        rec = Recorder(p, run_id="R", model="M")
        rec.append("message", 3, {"a": 1})
        rec.close()
        row = read_events(p)[0]
        assert row["v"] == 1 and row["run_id"] == "R" and row["model"] == "M"
        assert row["step"] == 3 and row["seq"] == 1 and row["kind"] == "message"
        assert isinstance(row["t"], float) and row["data"] == {"a": 1}

    def test_seq_monotonic(self, tmp_path):
        p = tmp_path / "r.jsonl"
        rec = Recorder(p)
        for i in range(4):
            rec.append("message", i, {"i": i})
        rec.close()
        assert [r["seq"] for r in read_events(p)] == [1, 2, 3, 4]

    def test_inherits_run_id(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p, run_id="FIRST") as rec:
            rec.append("message", 1, {"a": 1})
        with Recorder(p) as rec:
            assert rec.run_id == "FIRST"
            rec.append("message", 2, {"a": 2})
        assert {r["run_id"] for r in read_events(p)} == {"FIRST"}

    def test_explicit_run_id_overrides(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p, run_id="FIRST") as rec:
            rec.append("message", 1, {"a": 1})
        with Recorder(p, run_id="SECOND") as rec:
            rec.append("message", 2, {"a": 2})
        assert {r["run_id"] for r in read_events(p)} == {"FIRST", "SECOND"}

    def test_inherits_model(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p, model="MODEL") as rec:
            rec.append("message", 1, {})
        with Recorder(p) as rec:
            assert rec.model == "MODEL"

    def test_inherits_epoch(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p) as rec:
            rec.append("message", 1, {})
            rec.checkpoint([{"role": "system"}], 1)  # epoch → 1，落盘
            assert rec.epoch == 1
        with Recorder(p) as rec:
            assert rec.epoch == 1

    def test_next_epoch_does_not_persist(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p) as rec:
            rec.append("message", 1, {})
            rec.next_epoch()
        # next_epoch 不写行，重开后 epoch 回到 0
        with Recorder(p) as rec:
            assert rec.epoch == 0

    def test_seq_continues(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p) as rec:
            rec.append("message", 1, {})
            rec.append("message", 2, {})
        with Recorder(p) as rec:
            rec.append("message", 3, {})
        assert [r["seq"] for r in read_events(p)] == [1, 2, 3]

    def test_checkpoint_increments_epoch(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p) as rec:
            assert rec.checkpoint([{"role": "system"}], 0) == 1
            assert rec.checkpoint([{"role": "system"}], 1) == 2

    def test_next_epoch(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p) as rec:
            assert rec.next_epoch() == 1
            assert rec.next_epoch() == 2

    def test_context_manager(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p) as rec:
            rec.append("message", 1, {})
        # with 退出后追加不应报错（文件已关闭，但 flush 已写入）
        assert len(read_events(p)) == 1

    def test_close_idempotent(self, tmp_path):
        rec = Recorder(tmp_path / "r.jsonl")
        rec.close()
        rec.close()

    def test_custom_fmt_version(self, tmp_path):
        p = tmp_path / "r.jsonl"
        rec = Recorder(p, fmt_version=1)
        rec.append("message", 1, {})
        rec.close()
        assert read_events(p)[0]["v"] == 1


# ============================================================ _rebuild
class TestRebuild:
    def test_no_checkpoint(self):
        rows = [_row("message", 1, {"role": "system"}),
                _row("done", 2, {"reason": "answer"}),
                _row("message", 3, {"role": "user"})]
        assert _rebuild(rows) == [{"role": "system"}, {"role": "user"}]

    def test_from_last_checkpoint(self):
        rows = [
            _row("message", 1, {"role": "system"}),
            _row("checkpoint", 2, {"msgs": [{"role": "system"}, {"role": "user"}]}),
            _row("message", 3, {"role": "assistant", "content": "new"}),
            _row("checkpoint", 4, {"msgs": [{"role": "system"}]}),
            _row("message", 5, {"role": "assistant", "content": "after"}),
        ]
        assert _rebuild(rows) == [{"role": "system"}, {"role": "assistant", "content": "after"}]

    def test_ignores_message_before_checkpoint_seq(self):
        rows = [
            _row("message", 9, {"role": "user", "content": "old"}),
            _row("checkpoint", 5, {"msgs": [{"role": "system"}], "epoch": 1}),
            _row("message", 6, {"role": "assistant", "content": "new"}),
        ]
        # seq=9 > ckpt_seq=5，仍会被追加；这里验证只按 seq 判断
        assert {"role": "assistant", "content": "new"} in _rebuild(rows)

    def test_checkpoint_empty_msgs(self):
        rows = [_row("checkpoint", 1, {"msgs": []}),
                _row("message", 2, {"role": "user"})]
        assert _rebuild(rows) == [{"role": "user"}]


# ==================================================== load_messages/state
class TestLoad:
    def test_load_messages_basic(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p) as rec:
            for m in [{"role": "system", "content": "s"},
                      {"role": "user", "content": "u"},
                      {"role": "assistant", "content": "a"}]:
                rec.append("message", 1, m)
        assert load_messages(p) == [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": "a"},
        ]

    def test_load_messages_after_checkpoint(self, tmp_path):
        p = tmp_path / "r.jsonl"
        snap = [{"role": "system"}, {"role": "user"}]
        with Recorder(p) as rec:
            rec.append("message", 1, {"role": "assistant", "content": "dropped"})
            rec.checkpoint(snap, 1)
            rec.append("message", 2, {"role": "assistant", "content": "kept"})
        assert load_messages(p) == snap + [{"role": "assistant", "content": "kept"}]

    def test_load_state_fields(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p, run_id="R") as rec:
            rec.append("message", 1, {"role": "system"})
            rec.checkpoint([{"role": "system"}], 1)
            rec.append("message", 2, {"role": "user"})
        st = load_state(p)
        assert set(st) == {"messages", "meta", "seq_high", "last_checkpoint_seq", "epoch"}
        assert st["seq_high"] == 3
        assert st["last_checkpoint_seq"] == 2
        assert st["epoch"] == 1

    def test_load_state_epoch_from_meta(self, tmp_path):
        p = tmp_path / "r.jsonl"
        _write(p, [_row("message", 1, {}, epoch=3)])
        assert load_state(p)["epoch"] == 3

    def test_check_version_rejects_newer(self):
        with pytest.raises(FormatError):
            _check_version([{"v": 999}])

    def test_check_version_allows_older(self):
        _check_version([{"v": 0}, {"v": 1}])

    def test_load_messages_rejects_newer(self, tmp_path):
        p = tmp_path / "r.jsonl"
        _write(p, [_row("message", 1, {"role": "user"}, ) | {"v": 2}])
        with pytest.raises(FormatError):
            load_messages(p)

    def test_load_state_rejects_newer(self, tmp_path):
        p = tmp_path / "r.jsonl"
        _write(p, [_row("message", 1, {"role": "user"}) | {"v": 2}])
        with pytest.raises(FormatError):
            load_state(p)


# ============================================================== resume
class TestResume:
    def _first_run(self, p, script=None):
        script = script or [call("a", {})]
        with Recorder(p, model="mock-v1") as rec:
            k = Kernel(MockLLM(script, model="mock-v1"), lambda n, a: "ok",
                       recorder=rec, retry_base=0)
            r = k.run(Task("do it", budget=Budget(steps=1)))
        return r

    def test_resume_continues(self, tmp_path):
        p = tmp_path / "r.jsonl"
        r1 = self._first_run(p)
        assert r1.reason == "steps"
        n = len(load_messages(p))

        k2 = Kernel(MockLLM([answer("done")], model="mock-v1"), lambda n, a: "ok")
        r2 = k2.resume(p, task=Task("do it", budget=Budget(steps=3)))
        assert r2.reason == "answer" and r2.answer == "done"
        assert len(r2.messages) > n
        assert verify_pairing(r2.messages) is None

    def test_resume_sets_resume_from(self, tmp_path):
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        t = Task("do it", budget=Budget(steps=2))
        k = Kernel(MockLLM([answer("x")], model="mock-v1"), lambda n, a: "ok")
        k.resume(p, task=t)
        assert t.resume_from == p

    def test_strict_model_mismatch_fatal(self, tmp_path):
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        k = Kernel(MockLLM([answer("x")], model="other"), lambda n, a: "ok")
        r = k.resume(p, task=Task("do it"), strict=True)
        assert r.reason == "fatal" and "校验失败" in r.error

    def test_non_strict_model_mismatch_warns(self, tmp_path):
        events = []
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        k = Kernel(MockLLM([answer("x")], model="other"), lambda n, a: "ok",
                   on_event=lambda e: events.append(e))
        k.resume(p, task=Task("do it"), strict=False)
        assert any(e.kind == "resume_mismatch" for e in events)

    def test_strict_instruction_mismatch_fatal(self, tmp_path):
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        k = Kernel(MockLLM([answer("x")], model="mock-v1"), lambda n, a: "ok")
        r = k.resume(p, instruction="different question", strict=True)
        assert r.reason == "fatal"

    def test_resume_high_version_fatal(self, tmp_path):
        p = tmp_path / "future.jsonl"
        _write(p, [_row("message", 1, {"role": "user"}) | {"v": 99}])
        k = Kernel(MockLLM([]), lambda n, a: "")
        r = k.resume(p)
        assert r.reason == "fatal"

    def test_resume_no_history_raises(self, tmp_path):
        p = tmp_path / "empty.jsonl"
        p.write_text("", encoding="utf-8")
        k = Kernel(MockLLM([]), lambda n, a: "")
        with pytest.raises(ValueError, match="没有可续跑的历史"):
            k.resume(p)

    def test_resume_creates_recorder(self, tmp_path):
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        k = Kernel(MockLLM([answer("x")], model="mock-v1"), lambda n, a: "ok")
        assert k.recorder is None
        k.resume(p, task=Task("do it"))
        assert k.recorder is not None
        k.close()

    def test_resume_no_duplicate_system(self, tmp_path):
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        k = Kernel(MockLLM([answer("x")], model="mock-v1"), lambda n, a: "ok")
        r = k.resume(p, task=Task("do it"))
        assert sum(1 for m in r.messages if m.get("role") == "system") == 1

    def test_resume_old_format_adds_system(self, tmp_path):
        p = tmp_path / "r.jsonl"
        _write(p, [_row("message", 1, {"role": "user", "content": "q"})])
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "")
        r = k.resume(p, task=Task("q"))
        assert r.messages[0].get("role") == "system"

    def test_resume_seq_continues(self, tmp_path):
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        before = max(r["seq"] for r in read_events(p))
        k = Kernel(MockLLM([answer("x")], model="mock-v1"), lambda n, a: "ok")
        k.resume(p, task=Task("do it"))
        after = [r["seq"] for r in read_events(p)]
        assert after == sorted(after) and max(after) > before

    def test_resume_with_instruction_arg(self, tmp_path):
        p = tmp_path / "r.jsonl"
        self._first_run(p)
        k = Kernel(MockLLM([answer("x")], model="mock-v1"), lambda n, a: "ok")
        r = k.resume(p, instruction="do it")
        assert r.reason == "answer"
