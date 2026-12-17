"""审批策略：哪些工具问、批准后记不记、会话之间是否串。

两层分开：`Tool.requires_approval` 决定进不进通道，`ApprovalPolicy.require` 决定问不问。
"""
import tempfile
import unittest
from pathlib import Path

from cici import MockLLM, answer, call
from cici.runtime import ApprovalPolicy, Runtime
from cici.tools import Tool


def risky_tool(calls):
    def run(args):
        calls.append(args)
        return "做完了"

    return Tool("risky", "危险操作", {"type": "object", "properties": {}},
                run=run, requires_approval=True)


def make_rt(script, **kw):
    d = Path(tempfile.mkdtemp())
    return Runtime(MockLLM(script), root=d / "runs", workspace=d / "ws", **kw)


class TestPolicy(unittest.TestCase):
    def test_not_in_policy_means_silent(self):
        calls = []
        rt = make_rt([call("risky", {}), answer("好")],
                     policy=ApprovalPolicy(require=set()))
        s = rt.create(extra_tools=[risky_tool(calls)])
        s.send("第一问")
        frames = []
        for ev in s.events():
            frames.append(ev["type"])
        self.assertNotIn("approval_request", frames)
        self.assertEqual(calls, [{}])
        rt.close()

    def test_in_policy_asks(self):
        calls = []
        rt = make_rt([call("risky", {}), answer("好")],
                     policy=ApprovalPolicy(require={"risky"}))
        s = rt.create(extra_tools=[risky_tool(calls)])
        s.send("第一问")
        asked = []
        for ev in s.events():
            if ev["type"] == "approval_request":
                asked.append(ev["name"])
                s.approve(ev["call_id"], True)
        self.assertEqual(asked, ["risky"])
        self.assertEqual(calls, [{}])
        rt.close()

    def test_remember_after_first_approval(self):
        calls = []
        rt = make_rt([call("risky", {}), answer("一"), call("risky", {}), answer("二")],
                     policy=ApprovalPolicy(require={"risky"}, remember=True))
        s = rt.create(extra_tools=[risky_tool(calls)])
        s.send("第一问")
        asked = []
        for ev in s.events():
            if ev["type"] == "approval_request":
                asked.append(ev["name"])
                s.approve(ev["call_id"], True)
        s.send("第二轮")
        for ev in s.events():
            if ev["type"] == "approval_request":
                asked.append(ev["name"])
                s.approve(ev["call_id"], True)
        self.assertEqual(asked, ["risky"])          # 第二轮没再问
        self.assertEqual(len(calls), 2)             # 但两次都执行了
        rt.close()

    def test_without_remember_asks_every_time(self):
        calls = []
        rt = make_rt([call("risky", {}), answer("一"), call("risky", {}), answer("二")],
                     policy=ApprovalPolicy(require={"risky"}, remember=False))
        s = rt.create(extra_tools=[risky_tool(calls)])
        s.send("第一问")
        asked = []
        for ev in s.events():
            if ev["type"] == "approval_request":
                asked.append(ev["name"])
                s.approve(ev["call_id"], True)
        s.send("第二轮")
        for ev in s.events():
            if ev["type"] == "approval_request":
                asked.append(ev["name"])
                s.approve(ev["call_id"], True)
        self.assertEqual(asked, ["risky", "risky"])
        rt.close()

    def test_approve_with_remember_flag(self):
        calls = []
        rt = make_rt([call("risky", {}), answer("一"), call("risky", {}), answer("二")],
                     policy=ApprovalPolicy(require={"risky"}, remember=False))
        s = rt.create(extra_tools=[risky_tool(calls)])
        s.send("第一问")
        asked = []
        for ev in s.events():
            if ev["type"] == "approval_request":
                asked.append(ev["name"])
                s.approve(ev["call_id"], True, remember=True)   # 显式记住
        s.send("第二轮")
        for ev in s.events():
            if ev["type"] == "approval_request":
                asked.append(ev["name"])
                s.approve(ev["call_id"], True)
        self.assertEqual(asked, ["risky"])
        rt.close()

    def test_policy_copy_is_per_session(self):
        calls = []
        rt = make_rt([call("risky", {}), answer("一"), call("risky", {}), answer("二")],
                     policy=ApprovalPolicy(require={"risky"}, remember=True))
        s1 = rt.create("p1", extra_tools=[risky_tool(calls)])
        s1.send("第一问")
        for ev in s1.events():
            if ev["type"] == "approval_request":
                s1.approve(ev["call_id"], True)
        # s1 已经记住了；新的会话仍要问
        s2 = rt.create("p2", extra_tools=[risky_tool(calls)])
        s2.send("另一个会话")
        frames = []
        for ev in s2.events():
            frames.append(ev["type"])
            if ev["type"] == "approval_request":
                s2.approve(ev["call_id"], True)
        self.assertIn("approval_request", frames)
        rt.close()

    def test_reject_still_blocks(self):
        calls = []
        rt = make_rt([call("risky", {}), answer("好")],
                     policy=ApprovalPolicy(require={"risky"}))
        s = rt.create(extra_tools=[risky_tool(calls)])
        s.send("第一问")
        for ev in s.events():
            if ev["type"] == "approval_request":
                s.approve(ev["call_id"], False)
        self.assertEqual(calls, [])
        rt.close()


if __name__ == "__main__":
    unittest.main()
