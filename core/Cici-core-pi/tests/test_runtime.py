"""Runtime / Session：多轮、事件、审批、取消、并发保护、磁盘恢复。

只证明「前端需要的四件事」都通了，不重复测内核（那有 224 条）。
"""
import tempfile
import threading
import time
import unittest
from pathlib import Path

from cici import Budget, MockLLM, answer, call
from cici.runtime import Runtime, Session
from cici.tools import Tool


def make_rt(script, **kw):
    d = Path(tempfile.mkdtemp())
    rt = Runtime(MockLLM(script), root=d / "runs", workspace=d / "ws", **kw)
    return rt, d


class TestSingleRound(unittest.TestCase):
    def test_events_then_result(self):
        rt, _ = make_rt([call("bash", {"command": "true"}), answer("第一轮完成")])
        s = rt.create("s1")
        s.send("看看")
        frames = []
        for ev in s.events():
            frames.append(ev["type"])
            if ev["type"] == "approval_request":
                s.approve(ev["call_id"], True)
        self.assertIn("step_start", frames)
        self.assertIn("assistant", frames)
        self.assertIn("tool_end", frames)
        self.assertEqual(frames[-1], "result")
        rt.close()

    def test_result_carries_answer_and_cost(self):
        rt, _ = make_rt([answer("好了")])
        s = rt.create("s2")
        s.send("随便")
        result = None
        for ev in s.events():
            if ev["type"] == "result":
                result = ev
        self.assertEqual(result["reason"], "answer")
        self.assertEqual(result["answer"], "好了")
        self.assertIn("usage", result)
        rt.close()


    def test_sync_send_runs_inline(self):
        """sync=True：在调用线程跑，不建线程；事件照样能从 events() 拿。"""
        rt, _ = make_rt([answer("同步完成")])
        s = rt.create("sync1")
        s.send("x", sync=True)
        self.assertFalse(s.running)
        frames = [ev["type"] for ev in s.events()]
        self.assertIn("result", frames)
        rt.close()


class TestMultiTurn(unittest.TestCase):
    def test_second_turn_appends_user(self):
        rt, _ = make_rt([call("bash", {"command": "true"}), answer("一"), answer("二")])
        s = rt.create("s3")
        s.send("第一问")
        for ev in s.events():
            if ev["type"] == "approval_request":
                s.approve(ev["call_id"], True)
        s.send("第二问")
        result = None
        for ev in s.events():
            if ev["type"] == "result":
                result = ev
        self.assertEqual(result["answer"], "二")
        contents = [m.get("content") for m in s.history()]
        self.assertIn("第一问", contents)
        self.assertIn("第二问", contents)
        self.assertEqual(contents.count("第二问"), 1)
        rt.close()

    def test_concurrent_send_rejected(self):
        started = threading.Event()

        def slow(args):
            started.set()
            time.sleep(1.2)
            return "慢"

        rt, _ = make_rt([call("slow", {}), answer("完成")])
        s = rt.create("s4", extra_tools=[Tool("slow", "慢工具", {"type": "object", "properties": {}},
                                              run=slow)])
        s.send("跑慢的")
        self.assertTrue(started.wait(3))
        with self.assertRaises(RuntimeError):
            s.send("插一句")
        for _ in s.events():
            pass
        rt.close()


class TestApproval(unittest.TestCase):
    def test_reject_blocks_tool(self):
        executed = []
        rt, _ = make_rt([call("bash", {"command": "rm -rf /"}), answer("好的")])
        s = rt.create("s5")
        s.send("删库")
        for ev in s.events():
            if ev["type"] == "approval_request":
                s.approve(ev["call_id"], False)
        tool_msgs = [m for m in s.history() if m.get("role") == "tool"]
        self.assertTrue(tool_msgs)
        self.assertIn("拒绝执行", str(tool_msgs[0]["content"]))
        self.assertEqual(executed, [])
        rt.close()

    def test_external_approval_callback(self):
        asked = []
        rt, _ = make_rt([call("bash", {"command": "true"}), answer("ok")],
                        approval=lambda tool, args: asked.append(tool.name) or True)
        s = rt.create("s6")
        s.send("跑")
        for _ in s.events():
            pass
        self.assertEqual(asked, ["bash"])
        rt.close()


class TestCancel(unittest.TestCase):
    def test_cancel_interrupts(self):
        started = threading.Event()

        def slow(args):
            started.set()
            time.sleep(1.0)
            return "慢"

        rt, _ = make_rt([call("slow", {}), answer("不该到这")])
        s = rt.create("s7", extra_tools=[Tool("slow", "慢工具", {"type": "object", "properties": {}},
                                              run=slow)])
        s.send("跑")
        self.assertTrue(started.wait(3))
        s.cancel()
        reason = None
        for ev in s.events():
            if ev["type"] == "result":
                reason = ev["reason"]
        self.assertEqual(reason, "interrupted")
        rt.close()


class TestPersistence(unittest.TestCase):
    def test_get_restores_history(self):
        rt, d = make_rt([answer("存下来")])
        s = rt.create("s8")
        s.send("记住这句")
        for _ in s.events():
            pass
        rt.close()

        # 新的 Runtime 实例（同一个目录）应能从磁盘恢复
        rt2 = Runtime(MockLLM([answer("继续")]), root=d / "runs", workspace=d / "ws")
        s2 = rt2.get("s8")
        contents = [m.get("content") for m in s2.history()]
        self.assertIn("记住这句", contents)
        self.assertIn("s8", rt2.list())
        rt2.close()

    def test_unknown_session_raises(self):
        rt, _ = make_rt([answer("x")])
        with self.assertRaises(KeyError):
            rt.get("不存在")
        rt.close()


class TestExtraTools(unittest.TestCase):
    def test_custom_tool_is_visible_and_callable(self):
        rt, _ = make_rt([call("flag", {}), answer("拿到")])
        s = rt.create("s9", extra_tools=[Tool("flag", "报答案", {"type": "object", "properties": {}},
                                              run=lambda a: "flag{from_tool}")])
        s.send("去拿 flag")
        for _ in s.events():
            pass
        tool_msgs = [m for m in s.history() if m.get("role") == "tool"]
        self.assertIn("flag{from_tool}", str(tool_msgs[0]["content"]))
        names = [sp["function"]["name"] for sp in s.registry.specs()]
        self.assertIn("flag", names)
        rt.close()


if __name__ == "__main__":
    unittest.main()
