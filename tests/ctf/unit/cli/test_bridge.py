"""bridge 的 stdin 行翻译：user / exit / cancel。"""
from __future__ import annotations

import io
import queue
import sys
import unittest

from cici.cli.bridge import _stdin_reader


class TestStdinReader(unittest.TestCase):
    def _feed(self, text, on_cancel=None):
        q: queue.Queue = queue.Queue()
        orig = sys.stdin
        sys.stdin = io.StringIO(text)
        try:
            _stdin_reader(q, on_cancel)
        finally:
            sys.stdin = orig
        items = []
        while not q.empty():
            items.append(q.get_nowait())
        return items

    def test_user_then_exit(self):
        self.assertEqual(self._feed('{"type":"user","text":"hi"}\n{"type":"exit"}\n'),
                         ["hi", None])

    def test_cancel_calls_callback_and_keeps_reading(self):
        called = []
        items = self._feed('{"type":"cancel"}\n{"type":"user","text":"next"}\n',
                           on_cancel=lambda: called.append(1))
        self.assertEqual(called, [1])
        self.assertEqual(items, ["next", None])

    def test_cancel_without_callback_is_tolerated(self):
        self.assertEqual(self._feed('{"type":"cancel"}\n'), [None])
