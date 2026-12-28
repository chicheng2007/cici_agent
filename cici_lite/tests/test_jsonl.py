from __future__ import annotations

import io
import json

from cici_lite import Chat, MockLLM, answer
from cici_lite.jsonl import run_jsonl


def _rows(out: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]


def test_ready_two_rounds_and_finished(tmp_path):
    chat = Chat(workspace=str(tmp_path), llm=MockLLM([answer("答一"), answer("答二")]),
                transcript=None)
    stdin = io.StringIO(
        '{"type":"budget","steps":5}\n'
        '{"type":"user","text":"问一"}\n'
        '{"type":"user","text":"问二"}\n'
        '{"type":"exit"}\n')
    out = io.StringIO()
    rc = run_jsonl(chat, stdin=stdin, stdout=out)
    rows = _rows(out)
    assert rc == 0
    assert rows[0]["kind"] == "ready"
    assert rows[0]["data"]["engine"] == "cici_lite"
    assert rows[0]["data"]["model"] == chat.model
    kinds = [r["kind"] for r in rows]
    assert kinds.count("user") == 2
    finished = [r for r in rows if r["kind"] == "finished"]
    assert len(finished) == 2
    first = finished[0]["data"]
    assert first["reason"] == "answer" and first["answer"] == "答一"
    assert isinstance(first["steps"], int) and "usage" in first
    assert chat.budget.steps == 5


def test_fatal_does_not_kill_loop(tmp_path):
    class Boom(MockLLM):
        def __init__(self):
            super().__init__([])

        def chat(self, *a, **kw):  # noqa: D401
            raise RuntimeError("模型炸了")

    chat = Chat(workspace=str(tmp_path), llm=Boom(), transcript=None)
    stdin = io.StringIO('{"type":"user","text":"hi"}\n{"type":"user","text":"再来"}\n')
    out = io.StringIO()
    assert run_jsonl(chat, stdin=stdin, stdout=out) == 0
    rows = _rows(out)
    assert [r["kind"] for r in rows].count("fatal") == 2
    assert "模型炸了" in rows[-1]["data"]["error"]


def test_bad_lines_and_cancel_ignored(tmp_path):
    chat = Chat(workspace=str(tmp_path), llm=MockLLM([]), transcript=None)
    stdin = io.StringIO('not json\n[1,2]\n{"type":"unknown"}\n{"type":"cancel"}\n{"type":"user","text":"  "}\n')
    out = io.StringIO()
    assert run_jsonl(chat, stdin=stdin, stdout=out) == 0
    rows = _rows(out)
    assert [r["kind"] for r in rows] == ["ready"]
