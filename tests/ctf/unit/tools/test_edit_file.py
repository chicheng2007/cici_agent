"""#24 edit_file（多段唯一替换 + 整批原子 + 同文件写串行）。"""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from cici.tools import files


class TestEditFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name)
        self.f = self.ws / "a.txt"
        self.f.write_text("line1\nline2\nline3\n", encoding="utf-8")

    def _edit(self, edits, path="a.txt"):
        return files.edit_file(path, edits, workspace=self.ws)

    def test_multi_segment_unique_replace(self):
        out = self._edit([{"old": "line1", "new": "L1"}, {"old": "line3", "new": "L3!"}])
        self.assertIn("已编辑 a.txt：2 段替换", out)
        self.assertEqual(self.f.read_text(encoding="utf-8"), "L1\nline2\nL3!\n")

    def test_delete_with_empty_new(self):
        out = self._edit([{"old": "line2\n", "new": ""}])
        self.assertIn("已编辑", out)
        self.assertEqual(self.f.read_text(encoding="utf-8"), "line1\nline3\n")

    def test_not_unique_or_missing_rejects_whole_batch(self):
        before = self.f.read_text(encoding="utf-8")
        out = self._edit([{"old": "line1", "new": "X"}, {"old": "nope", "new": "Y"}])
        self.assertIn("没找到", out)
        self.assertEqual(self.f.read_text(encoding="utf-8"), before)   # 整批不写
        self.f.write_text("dup\ndup\n", encoding="utf-8")
        out = self._edit([{"old": "dup", "new": "x"}])
        self.assertIn("不唯一", out)
        self.assertEqual(self.f.read_text(encoding="utf-8"), "dup\ndup\n")

    def test_empty_old_and_bad_args(self):
        assert "不能为空" in self._edit([])
        assert "非空字符串" in self._edit([{"old": "", "new": "x"}])
        assert "不是对象" in self._edit([1])
        assert "文件不存在" in self._edit([{"old": "a", "new": "b"}], path="nope.txt")

    def test_accepts_json_string_edits(self):
        out = self._edit(json.dumps([{"old": "line1", "new": "J1"}]))
        self.assertIn("已编辑", out)
        self.assertIn("J1", self.f.read_text(encoding="utf-8"))

    def test_path_guard(self):
        (self.ws / ".env").write_text("KEY=1\n", encoding="utf-8")
        out = self._edit([{"old": "KEY=1", "new": "KEY=2"}], path=".env")
        self.assertIn("拒绝", out)
        out = self._edit([{"old": "x", "new": "y"}], path="../evil.txt")
        self.assertIn("越界", out)

    def test_concurrent_writes_serialize(self):
        def worker(i):
            files.write_file("log.txt", f"row {i}\n", mode="a", workspace=self.ws)
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        lines = sorted((self.ws / "log.txt").read_text(encoding="utf-8").splitlines())
        self.assertEqual(len(lines), 16)
        self.assertEqual(lines, sorted(f"row {i}" for i in range(16)))


if __name__ == "__main__":
    unittest.main()
