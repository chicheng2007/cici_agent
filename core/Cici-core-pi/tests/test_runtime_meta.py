"""会话元数据 + 事件回放（1.4.0）。

前端真正会用的两件：断线重连要补事件、会话列表要有标题/时间/状态。
这两条都在 runtime 层（不碰 engine / storage 的接口）。
"""
import json
import tempfile
import unittest
from pathlib import Path

from cici import MockLLM, answer, call
from cici.runtime import Runtime


def make_rt(script, **kw):
    d = Path(tempfile.mkdtemp())
    rt = Runtime(MockLLM(script), root=d / "runs", workspace=d / "ws", **kw)
    return rt, d


def drain(session, since_seq=0):
    frames = []
    for ev in session.events(since_seq=since_seq):
        frames.append(ev)
        if ev["type"] == "approval_request":
            session.approve(ev["call_id"], True)
    return frames


class TestMeta(unittest.TestCase):
    def test_meta_fields(self):
        rt, _ = make_rt([answer("好")])
        s = rt.create("m1")
        s.send("找出 flag")
        drain(s)
        meta = s.meta
        for key in ("id", "title", "created_at", "updated_at", "rounds", "last_message", "status"):
            self.assertIn(key, meta)
        self.assertEqual(meta["id"], "m1")
        self.assertEqual(meta["rounds"], 1)
        self.assertEqual(meta["last_message"], "找出 flag")
        self.assertEqual(meta["status"], "idle")
        rt.close()

    def test_title_from_first_message(self):
        rt, _ = make_rt([answer("好")])
        s = rt.create("m2")
        s.send("这是一条很长的第一条消息" * 5)
        drain(s)
        self.assertTrue(s.meta["title"].startswith("这是一条很长的第一条消息"))
        self.assertLessEqual(len(s.meta["title"]), 40)
        rt.close()

    def test_meta_updates_on_second_turn(self):
        rt, _ = make_rt([answer("一"), answer("二")])
        s = rt.create("m3")
        s.send("第一句")
        drain(s)
        s.send("第二句")
        drain(s)
        meta = s.meta
        self.assertEqual(meta["rounds"], 2)
        self.assertEqual(meta["last_message"], "第二句")
        rt.close()

    def test_meta_survives_new_runtime(self):
        rt, d = make_rt([answer("好")])
        s = rt.create("m4")
        s.send("记住我")
        drain(s)
        rt.close()
        rt2 = Runtime(MockLLM([answer("x")]), root=d / "runs", workspace=d / "ws")
        info = {i["id"]: i for i in rt2.info()}
        self.assertIn("m4", info)
        self.assertEqual(info["m4"]["last_message"], "记住我")
        self.assertEqual(info["m4"]["rounds"], 1)
        rt2.close()


class TestReplay(unittest.TestCase):
    def test_replay_returns_recorded_frames(self):
        rt, _ = make_rt([call("exec", {"command": "true"}), answer("完成")])
        s = rt.create("r1")
        s.send("跑一下")
        drain(s)
        frames = list(s.events(since_seq=0))
        types = [f["type"] for f in frames]
        self.assertIn("message", types)          # 记录视图：message / done → result
        self.assertIn("result", types)
        self.assertTrue(all("seq" in f for f in frames))

    def test_replay_after_seq_is_incremental(self):
        rt, _ = make_rt([answer("一"), answer("二")])
        s = rt.create("r2")
        s.send("第一句")
        drain(s)
        first = list(s.events(since_seq=0))
        last_seq = max(f["seq"] for f in first)
        s.send("第二句")
        drain(s)
        new = list(s.events(since_seq=last_seq))
        self.assertTrue(new)
        self.assertTrue(all(f["seq"] > last_seq for f in new))
        self.assertTrue(any(f["type"] == "message" for f in new))

    def test_replay_does_not_block_when_idle(self):
        rt, _ = make_rt([answer("好")])
        s = rt.create("r3")
        s.send("x")
        drain(s)
        # 没有运行中的轮次：回放完必须直接返回，不能挂在队列上
        frames = list(s.events(since_seq=0))
        self.assertTrue(frames)
        rt.close()


class TestRuntimeInfo(unittest.TestCase):
    def test_info_lists_with_meta_sorted(self):
        rt, _ = make_rt([answer("a"), answer("b")])
        s1 = rt.create("i1")
        s1.send("第一")
        drain(s1)
        s2 = rt.create("i2")
        s2.send("第二")
        drain(s2)
        info = rt.info()
        self.assertEqual({i["id"] for i in info}, {"i1", "i2"})
        for item in info:
            for key in ("id", "title", "rounds", "status", "updated_at"):
                self.assertIn(key, item)
        # 最近更新的在前
        self.assertEqual(info[0]["id"], "i2")
        rt.close()

    def test_info_ignores_junk_meta(self):
        rt, d = make_rt([answer("a")])
        s = rt.create("i3")
        s.send("x")
        drain(s)
        (d / "runs" / "i3.meta.json").write_text("{坏 json", encoding="utf-8")
        info = {i["id"]: i for i in rt.info()}
        self.assertIn("i3", info)          # 坏 meta 不能把列表炸掉
        rt.close()


if __name__ == "__main__":
    unittest.main()
