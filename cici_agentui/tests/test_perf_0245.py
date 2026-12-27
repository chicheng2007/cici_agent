"""agentui v0.24.5 性能改动的锁定测试：parse_event / list_runs / ChatInput 草稿与历史 / 流式合并刷新。"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from textual.widgets import Markdown

from agentui import protocol
from agentui.app import AgentUI
from agentui.backend import Backend
from agentui.runs_list import list_runs
from agentui.widgets import MAX_HISTORY, ChatInput


# --------------------------------------------------------------- parse_event
def test_parse_event_returns_raw_kind_and_event():
    raw, evt = protocol.parse_event('{"kind":"finished","data":{}}')
    assert raw == "finished"
    assert evt["kind"] == protocol.DONE        # 别名翻译照旧
    assert protocol.parse_event("") == ("", None)
    raw2, evt2 = protocol.parse_event("not json")
    assert raw2 == "" and evt2["kind"] == protocol.LOG
    # normalize_line 只是 parse_event 的第二个返回值
    line = '{"kind":"assistant","data":{"text":"hi"}}'
    assert protocol.normalize_line(line) == protocol.parse_event(line)[1]


def test_translate_line_uses_raw_kind_for_finished():
    from agentui.adapters.cici_bridge import translate_line
    assert translate_line('{"kind":"finished","data":{"reason":"answer"}}') is None


# --------------------------------------------------------------- list_runs
def _mk_run(runs: Path, tag: str, *, mtime: float, with_summary: bool,
            with_transcript: bool = True, summary: dict | None = None) -> Path:
    d = runs / tag
    d.mkdir(parents=True)
    if with_transcript:
        (d / "transcript.jsonl").write_text(
            json.dumps({"v": 1, "model": "deepseek-flash", "kind": "message"}) + "\n",
            encoding="utf-8")
    if with_summary:
        (d / "summary.json").write_text(
            json.dumps(summary or {"model": "qwen4-max", "reason": "answer",
                                   "steps": 3, "cost": 0.01, "challenge": "misc1"}),
            encoding="utf-8")
    os.utime(d, (mtime, mtime))
    return d


def test_list_runs_orders_by_mtime_limit_and_skips_empty(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    now = time.time()
    _mk_run(runs, "old", mtime=now - 100, with_summary=True)
    _mk_run(runs, "new", mtime=now, with_summary=False)          # 只有 transcript
    _mk_run(runs, "empty", mtime=now + 10, with_summary=False, with_transcript=False)
    rows = list_runs(runs)
    assert [r["tag"] for r in rows] == ["new", "old"]
    assert rows[0]["reason"] is None and rows[0]["steps"] is None
    assert rows[1]["model"] == "qwen4-max" and rows[1]["steps"] == 3
    assert [r["tag"] for r in list_runs(runs, limit=1)] == ["new"]
    assert list_runs(runs, limit=0) == []
    assert list_runs(tmp_path / "nope") == []


def test_list_runs_summary_only_dir(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    d = runs / "t"
    d.mkdir()
    (d / "summary.json").write_text(json.dumps({"model": "m2", "reason": "answer"}),
                                    encoding="utf-8")
    rows = list_runs(runs)
    assert rows and rows[0]["tag"] == "t" and rows[0]["model"] == "m2"


# --------------------------------------------------------------- ChatInput
def test_chatinput_history_dedupe_and_cap():
    w = ChatInput()
    w.push("a")
    w.push("a")
    assert w._input_history == ["a"]                     # 相邻重复不入历史
    for i in range(MAX_HISTORY + 5):
        w.push(f"h{i}")
    assert len(w._input_history) == MAX_HISTORY          # 上限裁切
    assert w._input_history[-1] == f"h{MAX_HISTORY + 4}"


def test_chatinput_recall_restores_draft():
    w = ChatInput()
    w.push("old")
    w.value = "draft text"
    w._recall(-1)
    assert w.value == "old"
    w._recall(1)
    assert w.value == "draft text"


# --------------------------------------------------------------- 流式合并
class _ChunksBackend(Backend):
    label = "chunks"

    def __init__(self) -> None:
        self._on = None

    def start(self, on_event) -> None:
        self._on = on_event

    def send(self, text: str) -> None:
        self._on({"kind": protocol.ASSISTANT, "data": {"text": "he"}})
        self._on({"kind": protocol.ASSISTANT, "data": {"text": "llo"}})
        self._on({"kind": protocol.DONE, "data": {"reason": "answer"}})

    def cancel(self) -> None:
        pass

    def shutdown(self) -> None:
        pass


def test_streaming_chunks_coalesce_and_flush_on_done():
    app = AgentUI(backend=_ChunksBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "hi"
            await pilot.press("enter")
            for _ in range(60):
                await pilot.pause(0.05)
                if not app._busy:
                    break
            sources = [str(m.source or "") for m in app.query(Markdown)]
            assert any("hello" in s for s in sources), sources
            assert app._stream is None
            assert app._pending_chunks == []

    asyncio.run(run())
