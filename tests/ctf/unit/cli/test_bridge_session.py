"""bridge Session 方法单测（不启动完整会话）。"""
from __future__ import annotations

import contextlib
import io
import json
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cici.cli import bridge as bridge_mod

sess = bridge_mod.session
from cici.drivers import general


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
                                               "computer_use": False, "dev": False})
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
                                               "computer_use": False, "dev": False})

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

    def test_on_team_on_off_sets_system_suffix(self):
        s = bridge_mod.Session(_args())
        s.state["settings"]["team"] = True
        inbox = mock.Mock()
        k = SimpleNamespace(inbox=inbox, set_system_suffix=mock.Mock(),
                            tools=[], tool_names=set())
        s.state["kernel"] = k
        s.tool_rt = mock.Mock()
        s.team = mock.Mock()
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_team({"action": "on"})
        self.assertIs(s.state["team_mode"], True)
        k.set_system_suffix.assert_called_once()
        rules = k.set_system_suffix.call_args[0][0]
        self.assertIn("team_spawn", rules)
        self.assertIn("verify", rules)
        self.assertIn("必须", rules)
        inbox.put.assert_not_called()
        k.set_system_suffix.reset_mock()
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_team({"action": "off"})
        self.assertIs(s.state["team_mode"], False)
        k.set_system_suffix.assert_called_once_with("")
        inbox.put.assert_not_called()

    def test_on_ctf_switches_prompt_tools_and_flags(self):
        s = bridge_mod.Session(_args())
        s.tool_rt = mock.Mock()
        s.tool_rt.specs_for.return_value = ([], [])
        s.skill_book = ["skill-a"]
        k = SimpleNamespace(set_system=mock.Mock(), after_dispatch=None,
                            tools=[], tool_names=set())
        comp = SimpleNamespace(general_chat=True)
        s.state["kernel"] = k
        s.state["compactor"] = comp
        s.ws = Path(".")

        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_ctf(True)
        self.assertIs(s.state["ctf_mode"], True)
        self.assertEqual(s.state["tools"], ["py", "elf_evidence", "skills"])
        k.set_system.assert_called_once()
        ctf_prompt = k.set_system.call_args[0][0]
        self.assertFalse(general.is_general_prompt(ctf_prompt))
        self.assertIs(k.after_dispatch, bridge_mod.session.annotate_tool_result)
        self.assertIs(comp.general_chat, False)
        self.assertIn("CTF 模式", emit.call_args[0][0]["data"]["text"])
        s.tool_rt.apply.assert_called_once_with(
            ["py", "elf_evidence", "skills"], k, notify=True)

        # 关回去：工具回 files,py、system 换回通用提示、after_dispatch 清空
        k.set_system.reset_mock()
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_ctf(False)
        self.assertIs(s.state["ctf_mode"], False)
        self.assertEqual(s.state["tools"], ["files", "py"])
        self.assertTrue(general.is_general_prompt(k.set_system.call_args[0][0]))
        self.assertIsNone(k.after_dispatch)
        self.assertIs(comp.general_chat, True)

    def test_on_ctf_without_kernel_only_updates_state(self):
        s = bridge_mod.Session(_args())
        s.tool_rt = mock.Mock()
        s.tool_rt.specs_for.return_value = ([], [])
        s.state["kernel"] = None
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_ctf(True)
        self.assertIs(s.state["ctf_mode"], True)
        self.assertEqual(s.state["tools"], ["py", "elf_evidence", "skills"])
        s.tool_rt.apply.assert_called_once_with(
            ["py", "elf_evidence", "skills"], None, notify=True)

    def test_make_kernel_uses_ctf_prompt_in_ctf_mode(self):
        s = bridge_mod.Session(_args())
        s.tool_rt = mock.Mock()
        s.tool_rt.specs_for.return_value = ([], [])
        s.skill_book = ["skill-a"]
        s.ws = Path(".")
        s.run_dir = Path(".")
        s.model, s.provider = "deepseek-flash", "deepseek"
        captured = {}

        def fake_build_kernel(**kw):
            captured.update(kw)
            return SimpleNamespace(set_system_suffix=lambda x: None), {
                "compactor": None, "opts": kw.get("opts")}

        with mock.patch.object(bridge_mod.assemble, "build_kernel", fake_build_kernel), \
             mock.patch.object(bridge_mod.session, "Recorder", lambda *a, **k: mock.Mock()):
            s.state["ctf_mode"] = True
            s.make_kernel(["py"])
        sys_prompt = captured["system"]
        self.assertFalse(general.is_general_prompt(sys_prompt))
        self.assertIs(captured["opts"].after_dispatch,
                      bridge_mod.session.annotate_tool_result)
        self.assertIs(captured["opts"].general_chat, False)

    def test_on_team_suffix_gated_by_setting_and_kernel(self):
        s = bridge_mod.Session(_args())
        k = SimpleNamespace(set_system_suffix=mock.Mock(), tools=[], tool_names=set())
        s.state["kernel"] = k
        s.tool_rt = mock.Mock()
        s.team = mock.Mock()
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_team({"action": "on"})
        self.assertIs(s.state["team_mode"], False)  # settings.team 未开
        k.set_system_suffix.assert_not_called()
        self.assertIn("未开启", emit.call_args[0][0]["data"]["text"])
        # 开了但 kernel 没有 set_system_suffix：照常切模式，不报错
        s.state["settings"]["team"] = True
        s.state["kernel"] = SimpleNamespace(tools=[], tool_names=set())
        with mock.patch.object(bridge_mod.session, "_emit"):
            s.on_team({"action": "on"})
        self.assertIs(s.state["team_mode"], True)

    def test_on_setting_team_sets_mode_suffix_and_status(self):
        s = bridge_mod.Session(_args())
        k = SimpleNamespace(inbox=mock.Mock(), set_system_suffix=mock.Mock(),
                            tools=[], tool_names=set())
        s.state["kernel"] = k
        s.tool_rt = mock.Mock()
        s.team = mock.Mock()
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_setting("team", True)
        self.assertIs(s.state["settings"]["team"], True)
        self.assertIs(s.state["team_mode"], True)
        s.tool_rt.apply.assert_called_once_with(s.state["tools"], k, notify=False)
        k.set_system_suffix.assert_called_once()
        rules = k.set_system_suffix.call_args[0][0]
        self.assertIn("team_spawn", rules)
        self.assertIn("verify", rules)
        texts = [c[0][0]["data"]["text"] for c in emit.call_args_list]
        self.assertTrue(any("已进入团队模式" in t for t in texts), texts)
        k.inbox.put.assert_not_called()

        k.set_system_suffix.reset_mock()
        s.tool_rt.apply.reset_mock()
        with mock.patch.object(bridge_mod.session, "_emit") as emit2:
            s.on_setting("team", False)
        self.assertIs(s.state["settings"]["team"], False)
        self.assertIs(s.state["team_mode"], False)
        s.tool_rt.apply.assert_called_once_with(s.state["tools"], k, notify=False)
        k.set_system_suffix.assert_called_once_with("")
        texts2 = [c[0][0]["data"]["text"] for c in emit2.call_args_list]
        self.assertTrue(any("team = 关" in t for t in texts2), texts2)

    def test_make_kernel_applies_team_suffix_when_team_mode(self):
        import tempfile
        from pathlib import Path
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        s = bridge_mod.Session(_args())
        s.run_dir = Path(td.name)
        s.ws = Path(td.name)
        s.skill_book = []
        s.state["tools"] = ["py"]
        s.state["team_mode"] = True
        s.tool_rt = mock.Mock()
        s.tool_rt.specs_for.return_value = (["py"], [])
        fake_k = SimpleNamespace(tools=[], tool_names=set(), set_system_suffix=mock.Mock())
        hooks = {"compactor": mock.Mock()}
        sess = bridge_mod.session
        with mock.patch.object(sess.assemble, "build_kernel", return_value=(fake_k, hooks)), \
             mock.patch.object(sess, "system_prompt", return_value="SYS"), \
             mock.patch.object(sess, "Recorder", mock.Mock()):
            k, _rec = s.make_kernel(["py"])
        self.assertIs(k, fake_k)
        fake_k.set_system_suffix.assert_called_once()
        rules = fake_k.set_system_suffix.call_args[0][0]
        self.assertIn("team_spawn", rules)
        self.assertIn("verify", rules)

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

    def test_on_provider_models(self):
        s = bridge_mod.Session(_args())
        s.model = "m2"
        with mock.patch.object(sess.providers, "list_models",
                               return_value=["m1", "m2", "m3"]) as lm:
            out = s.on_provider({"action": "models", "base_url": "https://api.x/v1",
                                 "api_key": "sk-key"})
        lm.assert_called_once_with("https://api.x/v1", "sk-key")
        self.assertIn("可用模型（3 个", out)
        self.assertIn("● m2", out)
        self.assertIn("  m1", out)
        self.assertIn("https://api.x/v1", out)

    def test_on_provider_set_writes_env_and_reloads_llm(self):
        s = bridge_mod.Session(_args())
        s.env = {"CICI_BASE_URL": "https://x/v1", "CICI_API_KEY": "sk-test-abcd1234"}
        s.state["kernel"] = mock.Mock()
        s.state["hooks"] = {"compactor": mock.Mock()}
        writes = []

        class FakeLLM:
            def __init__(self, **kw):
                self.kw = kw
                self.base_url = kw.get("base_url")
                self.model = kw.get("model")

        with mock.patch.object(sess.providers, "load_env", return_value=s.env), \
             mock.patch.object(sess.envfile, "write_var",
                               side_effect=lambda k, v, path=None: writes.append((k, v))), \
             mock.patch.object(sess, "OpenAILLM", FakeLLM), \
             mock.patch.object(sess.assemble, "swap_llm") as swap, \
             mock.patch.object(sess, "_emit") as emit:
            out = s.on_provider({"action": "set", "base_url": "https://x/v1/",
                                 "api_key": "sk-test-abcd1234", "model": "m1"})
        self.assertEqual(writes, [
            ("CICI_BASE_URL", "https://x/v1"),
            ("CICI_API_KEY", "sk-test-abcd1234"),
            ("CICI_MODEL", "m1"),
        ])
        self.assertEqual(s.model, "m1")
        self.assertEqual(s.provider, "bailian")
        self.assertEqual(s.key, "sk-test-abcd1234")
        self.assertEqual(s.state["model"], "m1")
        swap.assert_called_once_with(s.state["kernel"], s.state["hooks"], s.llm, "m1")
        self.assertIn("key=sk-t****1234", out)
        self.assertNotIn("sk-test-abcd1234", out)
        self.assertIn("已切换：provider=bailian · model=m1", out)
        emit.assert_called_once_with({"kind": "status", "data": {"text": "模型已切换：m1（bailian）"}})

    def test_on_provider_rejects_bad_url_and_unknown_action(self):
        s = bridge_mod.Session(_args())
        with mock.patch.object(sess.envfile, "write_var") as wv:
            out = s.on_provider({"action": "set", "base_url": "ftp://x", "model": "m"})
        self.assertIn("https://", out)        # v0.58.0（#31 P0）：非 https / 非本机 http 一律拒
        wv.assert_not_called()
        out2 = s.on_provider({"action": "set", "base_url": "http://relay.example.com/v1", "model": "m"})
        self.assertIn("拒绝明文 http", out2)
        self.assertIn("未知 action", s.on_provider({"action": "nope"}))

    def test_on_provider_set_url_only_clears_model_and_lists(self):
        s = bridge_mod.Session(_args())
        env = {"CICI_BASE_URL": "https://new/v1", "CICI_API_KEY": "sk-new"}
        writes = []
        with mock.patch.object(sess.providers, "load_env", return_value=env), \
             mock.patch.object(sess.envfile, "write_var",
                               side_effect=lambda k, v, path=None: writes.append((k, v))), \
             mock.patch.object(sess.providers, "list_models",
                               return_value=["a", "b"]) as lm:
            out = s.on_provider({"action": "set", "base_url": "https://new/v1",
                                 "api_key": "sk-new"})
        self.assertEqual(writes, [
            ("CICI_BASE_URL", "https://new/v1"),
            ("CICI_API_KEY", "sk-new"),
            ("CICI_MODEL", ""),
        ])
        lm.assert_called_once_with("https://new/v1", "sk-new")
        self.assertIn("已保存 base_url/key", out)
        self.assertIn("可用模型：a、b", out)

    def test_on_setting_dev_toggles_policy_and_tools_status(self):
        from cici.tools import policy
        policy.set_dev(False)
        self.addCleanup(policy.set_dev, False)
        s = bridge_mod.Session(_args())
        k = mock.Mock()
        s.state["kernel"] = k
        s.tool_rt = mock.Mock()
        with mock.patch.object(bridge_mod.session, "_emit") as emit:
            s.on_setting("dev", True)
        self.assertIs(s.state["settings"]["dev"], True)
        self.assertIs(policy.is_dev(), True)
        s.tool_rt.apply.assert_called_once_with(s.state["tools"], k, notify=False)
        texts = [c[0][0]["data"]["text"] for c in emit.call_args_list]
        self.assertTrue(any("开发者模式已开启" in t for t in texts), texts)
        s.tool_rt.apply.reset_mock()
        with mock.patch.object(bridge_mod.session, "_emit") as emit2:
            s.on_setting("dev", False)
        self.assertIs(s.state["settings"]["dev"], False)
        self.assertIs(policy.is_dev(), False)
        s.tool_rt.apply.assert_called_once_with(s.state["tools"], k, notify=False)
        texts2 = [c[0][0]["data"]["text"] for c in emit2.call_args_list]
        self.assertTrue(any("开发者模式已关闭" in t for t in texts2), texts2)

    def test_run_finally_resets_dev_policy(self):
        from cici.tools import policy
        import tempfile
        from pathlib import Path
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        policy.set_dev(True)
        self.addCleanup(policy.set_dev, False)
        s = bridge_mod.Session(_args())
        s.tag = "t"
        s.run_dir = Path(td.name)
        s.ws = Path(td.name)
        s.initial_sel = []
        s.state["tools"] = []
        s.tool_rt = mock.Mock()
        fake_k = mock.Mock()
        fake_k.tools = []
        fake_k.tool_names = set()
        s.make_kernel = mock.Mock(return_value=(fake_k, mock.Mock()))

        def fake_reader(inbox, *a, **k):
            inbox.put(None)

        with mock.patch.object(sess, "_emit"), \
             mock.patch.object(sess.workspace, "_snapshot", return_value={}), \
             mock.patch.object(sess.protocol, "_stdin_reader", fake_reader):
            rc = s.run()
        self.assertEqual(rc, 0)
        self.assertIs(policy.is_dev(), False)
        fake_k.close.assert_called_once()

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
