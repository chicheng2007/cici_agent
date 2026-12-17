"""交付物：跑前跑后对比工作区，只报新增/改过的文件。"""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from cici.cli.bridge import _deliverables, _snapshot


class TestDeliverables(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_file_is_reported(self):
        before = _snapshot(self.ws)
        (self.ws / "out.json").write_text('{"a":1}', encoding="utf-8")
        files = _deliverables(self.ws, before)
        self.assertEqual([f["name"] for f in files], ["out.json"])
        self.assertTrue(files[0]["created"])
        self.assertEqual(files[0]["size"], 7)

    def test_unchanged_file_is_skipped(self):
        (self.ws / "keep.txt").write_text("x", encoding="utf-8")
        before = _snapshot(self.ws)
        (self.ws / "new.txt").write_text("y", encoding="utf-8")
        files = _deliverables(self.ws, before)
        self.assertEqual([f["name"] for f in files], ["new.txt"])

    def test_modified_file_is_reported_not_created(self):
        p = self.ws / "data.txt"
        p.write_text("old", encoding="utf-8")
        before = _snapshot(self.ws)
        time.sleep(0.01)
        p.write_text("new content", encoding="utf-8")
        os.utime(p, (time.time() + 1, time.time() + 1))   # 确保 mtime 变
        files = _deliverables(self.ws, before)
        self.assertEqual([f["name"] for f in files], ["data.txt"])
        self.assertFalse(files[0]["created"])

    def test_hidden_files_ignored(self):
        before = _snapshot(self.ws)
        (self.ws / ".secret").write_text("x", encoding="utf-8")
        self.assertEqual(_deliverables(self.ws, before), [])

    def test_dirs_ignored(self):
        before = _snapshot(self.ws)
        (self.ws / "sub").mkdir()
        self.assertEqual(_deliverables(self.ws, before), [])

    def test_capped_at_20_and_sorted_by_size(self):
        before = _snapshot(self.ws)
        for i in range(25):
            (self.ws / f"f{i}.txt").write_text("x" * (i + 1), encoding="utf-8")
        files = _deliverables(self.ws, before)
        self.assertEqual(len(files), 20)
        sizes = [f["size"] for f in files]
        self.assertEqual(sizes, sorted(sizes, reverse=True))


if __name__ == "__main__":
    unittest.main()
