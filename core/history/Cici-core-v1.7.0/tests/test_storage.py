"""存储接口：同一套断言跑两种实现（JSONL / SQLite）。

`SessionStore` 的契约只有六个方法；这层测试是它唯一的规格说明。
"""
import tempfile
import unittest
from pathlib import Path

from cici import MockLLM, answer
from cici.runtime import Runtime
from cici.storage.jsonl import JsonlStore
from cici.storage.sqlite import SqliteStore


def make_store(kind, root):
    return JsonlStore(root / "runs") if kind == "jsonl" else SqliteStore(root / "runs.db")


class StoreContract:
    """混入：子类指定 `kind`。"""

    kind = "jsonl"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.store = make_store(self.kind, self.tmp)

    def tearDown(self):
        self.store.close()

    def test_recorder_rows_messages(self):
        rec = self.store.recorder("s1")
        rec.append("message", 0, {"role": "system", "content": "s"})
        rec.append("message", 0, {"role": "user", "content": "u"})
        rec.checkpoint([{"role": "system", "content": "s"}], 1)
        rec.append("message", 1, {"role": "assistant", "content": "a"})
        rows = self.store.rows("s1")
        self.assertEqual([r["kind"] for r in rows],
                         ["message", "message", "checkpoint", "message"])
        self.assertEqual([r["seq"] for r in rows], [1, 2, 3, 4])
        # checkpoint 之后的重建：快照 + 增量
        self.assertEqual([m["content"] for m in self.store.messages("s1")], ["s", "a"])

    def test_incremental_rows(self):
        rec = self.store.recorder("s2")
        for i in range(5):
            rec.append("message", i, {"role": "user", "content": f"m{i}"})
        self.assertEqual([r["seq"] for r in self.store.rows("s2", since_seq=3)], [4, 5])

    def test_meta_and_sessions(self):
        self.store.set_meta("s3", {"title": "标题", "rounds": 2, "updated_at": 100.0,
                                   "last_message": "最后一句", "status": "idle"})
        self.store.set_meta("s4", {"title": "另一个", "rounds": 1, "updated_at": 200.0})
        self.assertEqual(self.store.meta("s3")["title"], "标题")
        sessions = self.store.sessions()
        self.assertEqual([s["id"] for s in sessions], ["s4", "s3"])       # 按时间倒序
        self.assertEqual(sessions[1]["last_message"], "最后一句")

    def test_unknown_session_is_empty(self):
        self.assertEqual(self.store.rows("nope"), [])
        self.assertEqual(self.store.messages("nope"), [])
        self.assertEqual(self.store.meta("nope"), {})


class TestJsonlStore(StoreContract, unittest.TestCase):
    kind = "jsonl"


class TestSqliteStore(StoreContract, unittest.TestCase):
    kind = "sqlite"


class TestRuntimeWithStores(unittest.TestCase):
    def _run(self, store):
        rt = Runtime(MockLLM([answer("一"), answer("二")]), root=Path(tempfile.mkdtemp()),
                     store=store)
        s = rt.create("x1")
        s.send("第一句")
        for _ in s.events(since_seq=0):
            pass
        s.send("第二句")
        for _ in s.events():
            pass
        self.assertEqual(len([m for m in s.history() if m.get("role") == "user"]), 2)
        meta = s.meta
        self.assertEqual(meta["rounds"], 2)
        self.assertEqual(meta["last_message"], "第二句")
        self.assertEqual([i["id"] for i in rt.info()], ["x1"])
        # 重开一个 Runtime（同一个 store）也要能恢复
        rt2 = Runtime(MockLLM([answer("三")]), store=store)
        s2 = rt2.get("x1")
        self.assertEqual(s2.meta["rounds"], 2)
        self.assertTrue(any(m.get("content") == "第二句" for m in s2.history()))
        rt.close()
        rt2.close()

    def test_jsonl(self):
        self._run(JsonlStore(Path(tempfile.mkdtemp()) / "runs"))

    def test_sqlite(self):
        self._run(SqliteStore(Path(tempfile.mkdtemp()) / "runs.db"))


if __name__ == "__main__":
    unittest.main()
