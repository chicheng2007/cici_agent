"""bridge Session 方法单测（不启动完整会话）。"""
from __future__ import annotations

import contextlib
import io
import json
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from cici.cli import bridge as bridge_mod


def _args(**kw):
    base = {
        "workdir": ".",
        "model": "deepseek-flash",
        "multi": 0,
        "tag": None,
        "task": "",
        "steps": None,
        "cost": None,
        "seconds": None,
        "check": None,
        "tools": None,
        "in_place": False,
    }
    base.update(kw)
    return SimpleNamespace(**base)


class TestBridgeSession(unittest.TestCase):
    def test_state_initial_and_on_multi_stops_single(self):
        s = bridge_mod.Session(_args(model="deepseek-flash"))
        self.assertEqual(s.state["multi"], 0)
        self.assertFalse(s.state["cancel"].is_set())
        self.assertIsNone(s.state["kernel"])
        self.assertIsNone(s.state["pending_resume"])
        self.assertEqual(s.state["tools"], [])
        self.assertEqual(s.state["settings"], {"self_tools": False, "team": False,
                                               "computer_use": False})
        self.assertEqual(s.state["model"], "deepseek-flash")

        s.kernel = mock.Mock()
        s.on_multi(3)
        self.assertEqual(s.state["multi"], 3)
        s.kernel.request_stop.assert_called_once()

        s.kernel.reset_mock()
        s.on_multi(1)
        self.assertEqual(s.state["multi"], 1)
        self.assertLess(s.state["multi"], 2)
        s.kernel.request_stop.assert_not_called()

    def test_on_cancel_and_on_resume(self):
        s = bridge_mod.Session(_args())
        s.kernel = mock.Mock()

        s.on_cancel()
        self.assertTrue(s.state["cancel"].is_set())
        s.kernel.request_stop.assert_called_once()

        s.state["cancel"].clear()
        s.kernel.reset_mock()
        s.on_resume("  t1  ")
        self.assertEqual(s.state["pending_resume"], "t1")
        self.assertTrue(s.state["cancel"].is_set())
        s.kernel.request_stop.assert_called_once()

        s.state["pending_resume"] = None
        s.state["cancel"].clear()
        s.kernel.reset_mock()
        s.on_resume("   ")
        self.assertIsNone(s.state["pending_resume"])
        self.assertFalse(s.state["cancel"].is_set())
        s.kernel.request_stop.assert_not_called()

    def test_on_setting_updates_state_and_applies_tools(self):
        s = bridge_mod.Session(_args())
        s.state["kernel"] = mock.Mock()
        s.tool_rt = SimpleNamespace(apply=mock.Mock(return_value="工具已切换：exec（1 个）"))

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            s.on_setting("self_tools", True)
        self.assertIs(s.state["settings"]["self_tools"], True)
        s.tool_rt.apply.assert_called_once_with(s.state["tools"], s.state["kernel"])
        self.assertIn("self_tools = 开", out.getvalue())
        self.assertIn("工具已切换", out.getvalue())

        s.state["kernel"] = None
        with contextlib.redirect_stdout(io.StringIO()):
            s.on_setting("self_tools", False)
        self.assertIs(s.state["settings"]["self_tools"], False)
        self.assertEqual(s.tool_rt.apply.call_count, 1)

    def test_forward_event_compacted_and_pending_resume_suppresses_done(self):
        s = bridge_mod.Session(_args())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            s.forward_event(SimpleNamespace(
                kind="compacted", step=3,
                data={"ok": True, "before": 9, "after": 3}))
        row = json.loads(out.getvalue().strip())
        self.assertEqual(row, {
            "kind": "status", "step": 3,
            "data": {"text": "上下文已压缩：9 → 3 条"},
        })

        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            s.forward_event(SimpleNamespace(
                kind="compacted", step=4, data={"ok": False}))
        row2 = json.loads(out2.getvalue().strip())
        self.assertEqual(row2["data"]["text"], "压缩未生效")

        s.state["pending_resume"] = "t1"
        out3 = io.StringIO()
        with contextlib.redirect_stdout(out3):
            s.forward_event(SimpleNamespace(
                kind="done", step=5, data={"reason": "answer"}))
        self.assertEqual(out3.getvalue(), "")

        s.state["pending_resume"] = None
        out4 = io.StringIO()
        with contextlib.redirect_stdout(out4):
            s.forward_event(SimpleNamespace(
                kind="done", step=5, data={"reason": "answer"}))
        row4 = json.loads(out4.getvalue().strip())
        self.assertEqual(row4["kind"], "done")
        self.assertEqual(row4["step"], 5)

    def test_default_settings_include_team_false(self):
        s = bridge_mod.Session(_args())
        self.assertEqual(s.state["settings"], {"self_tools": False, "team": False,
                                               "computer_use": False})

    def test_on_team_requires_team_setting(self):
        s = bridge_mod.Session(_args())
        s.team = mock.Mock()
        s.team.status.return_value = "TEAM-ON"
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "status"})
            self.assertEqual(emit.call_count, 1)
            obj = emit.call_args[0][0]
            self.assertEqual(obj["kind"], "status")
            self.assertIn("未开启", obj["data"]["text"])
        s.team.status.assert_not_called()
        s.team.spawn.assert_not_called()

        s.state["settings"]["team"] = True
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "status"})
            self.assertEqual(emit.call_args[0][0]["data"]["text"], "TEAM-ON")
        s.team.status.assert_called_once()

    def test_on_team_status_off(self):
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        s.state["team_mode"] = True
        s.team = mock.Mock()
        s.team.status.return_value = "TEAM-STATUS"
        s.team.cancel_all.return_value = 2
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "status"})
            obj = emit.call_args[0][0]
            self.assertEqual(obj["kind"], "status")
            self.assertEqual(obj["data"]["text"], "TEAM-STATUS")
            s.on_team({"action": "off"})
            obj = emit.call_args[0][0]
            self.assertIn("已退出团队模式", obj["data"]["text"])
        self.assertIs(s.state["team_mode"], False)
        s.team.cancel_all.assert_called_once()

    def test_on_team_on_enters_team_mode(self):
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        s.state["kernel"] = mock.Mock()
        s.tool_rt = mock.Mock()
        s.team = mock.Mock()
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "on"})
        self.assertIs(s.state["team_mode"], True)
        self.assertIn("团队模式", emit.call_args[0][0]["data"]["text"])
        self.assertIn("自己分派", emit.call_args[0][0]["data"]["text"])
        s.tool_rt.apply.assert_called_once_with(
            s.state["tools"], s.state["kernel"], notify=False)

    def test_on_team_on_injects_leader_hint_once(self):
        import queue
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        inbox = queue.Queue()
        s.state["kernel"] = SimpleNamespace(inbox=inbox, tools=[], tool_names=set())
        s.tool_rt = mock.Mock()
        s.team = mock.Mock()
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_team({"action": "on"})
        self.assertIs(s.state["team_mode"], True)
        hint = inbox.get_nowait()
        self.assertIn("team_spawn", hint)
        self.assertIn("verify", hint)
        self.assertTrue(inbox.empty())
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_team({"action": "off"})
        self.assertIs(s.state["team_mode"], False)
        self.assertTrue(inbox.empty())              # off 不再注入

    def test_on_team_hint_gated_by_setting_and_kernel(self):
        import queue
        s = bridge_mod.Session(_args())
        inbox = queue.Queue()
        s.state["kernel"] = SimpleNamespace(inbox=inbox, tools=[], tool_names=set())
        s.tool_rt = mock.Mock()
        s.team = mock.Mock()
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "on"})
        self.assertIs(s.state["team_mode"], False)  # settings.team 未开
        self.assertTrue(inbox.empty())
        self.assertIn("未开启", emit.call_args[0][0]["data"]["text"])
        # 开了但 kernel 没有 inbox：照常切模式，不报错
        s.state["settings"]["team"] = True
        s.state["kernel"] = SimpleNamespace(inbox=None, tools=[], tool_names=set())
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_team({"action": "on"})
        self.assertIs(s.state["team_mode"], True)

    def test_on_team_off_exits_team_mode(self):
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        s.state["team_mode"] = True
        s.state["kernel"] = mock.Mock()
        s.tool_rt = mock.Mock()
        s.team = mock.Mock()
        s.team.cancel_all.return_value = 2
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "off"})
        self.assertIs(s.state["team_mode"], False)
        s.team.cancel_all.assert_called_once()
        self.assertIn("已退出团队模式", emit.call_args[0][0]["data"]["text"])
        s.tool_rt.apply.assert_called_once_with(
            s.state["tools"], s.state["kernel"], notify=False)

    def test_on_team_cancel_keeps_team_mode(self):
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        s.state["team_mode"] = True
        s.team = mock.Mock()
        s.team.cancel_all.return_value = 3
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "cancel"})
        self.assertIs(s.state["team_mode"], True)
        s.team.cancel_all.assert_called_once()
        text = emit.call_args[0][0]["data"]["text"]
        self.assertIn("已停止 3 个队友", text)
        self.assertIn("团队模式保持", text)

    def test_on_setting_team_off_resets_team_mode(self):
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        s.state["team_mode"] = True
        s.state["kernel"] = mock.Mock()
        s.tool_rt = mock.Mock()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            s.on_setting("team", False)
        self.assertIs(s.state["settings"]["team"], False)
        self.assertIs(s.state["team_mode"], False)
        s.tool_rt.apply.assert_called_once_with(
            s.state["tools"], s.state["kernel"], notify=False)
        self.assertIn("team = 关", out.getvalue())

    def test_on_team_spawn_runs_in_thread(self):
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        s.team = mock.Mock()
        s.team.spawn.return_value = "SPAWN-OUT"

        class SyncThread:
            def __init__(self, target=None, args=(), daemon=None, **kw):
                self._target = target
                self._args = args

            def start(self):
                self._target(*self._args)

        with mock.patch.object(threading, "Thread", SyncThread), \
             mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "spawn", "role": "recon", "task": "x"})
        s.team.spawn.assert_called_once_with("recon", "x")
        texts = [c[0][0]["data"]["text"] for c in emit.call_args_list]
        self.assertTrue(any("已派出" in t for t in texts))
        self.assertIn("SPAWN-OUT", texts)

    def test_stop_single_cancels_team(self):
        s = bridge_mod.Session(_args())
        s.team = mock.Mock()
        s.kernel = None
        s.stop_single()
        s.team.cancel_all.assert_called_once()

    def test_mcp_report_unconfigured(self):
        s = bridge_mod.Session(_args())
        text = s.mcp_report()
        self.assertIn("未配置", text)
        self.assertIn("--mcp-config", text)
        self.assertIn("mcp_servers.yaml", text)
        self.assertIn("update_tools", text)

    def test_mcp_report_hub_states(self):
        s = bridge_mod.Session(_args())
        tool = SimpleNamespace(full_name="mcp__echo__echo")
        hub = SimpleNamespace(
            servers=[SimpleNamespace(
                cfg=SimpleNamespace(name="echo", command="python"),
                tools=[tool])],
            errors=[],
            tools=lambda: [tool],
        )
        s.mcp_hub = hub
        s.state["tools"] = ["mcp"]
        text = s.mcp_report()
        self.assertIn("echo（python）", text)
        self.assertIn("mcp__echo__echo", text)
        self.assertIn("已挂 mcp", text)

        s.state["tools"] = []
        self.assertIn("未挂", s.mcp_report())

        hub.errors = ["boom"]
        self.assertIn("错误：boom", s.mcp_report())

    def test_on_mcp_emits_status(self):
        s = bridge_mod.Session(_args())
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_mcp()
        emit.assert_called_once()
        obj = emit.call_args[0][0]
        self.assertEqual(obj["kind"], "status")
        self.assertIn("MCP", obj["data"]["text"])

    def test_finished_interrupted(self):
        s = bridge_mod.Session(_args())
        s.tag = "chat-x"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = s.finished_interrupted()
        self.assertEqual(rc, 0)
        row = json.loads(out.getvalue().strip())
        self.assertEqual(row, {
            "kind": "finished",
            "data": {"reason": "interrupted", "steps": 0, "cost": 0.0,
                     "answer": None, "usage": {}, "run": "chat-x"},
        })


if __name__ == "__main__":
    unittest.main(verbosity=2)
