"""bridge 的 stdin 行翻译 + 每会话新建工作区。"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import queue
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cici import __version__ as cici_version
from cici.cli import bridge as bridge_mod

sess = bridge_mod.session
from cici.cli.bridge import _load_resume, _stdin_reader
from cici.core import Recorder
from cici.skills import MAX_BODY, SkillBook, load_skills


class TestStdinReader(unittest.TestCase):
    def _feed(self, text, on_cancel=None, on_budget=None, on_multi=None,
              on_resume=None, on_setting=None, on_tools=None, on_model=None,
              on_mcp=None, on_team=None, on_ctf=None):
        q: queue.Queue = queue.Queue()
        orig = sys.stdin
        sys.stdin = io.StringIO(text)
        try:
            _stdin_reader(q, on_cancel, on_budget, on_multi, on_resume,
                          on_setting, on_tools, on_model, on_mcp, on_team, on_ctf)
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

    def test_budget_calls_callback_and_keeps_reading(self):
        got = []
        items = self._feed('{"type":"budget","steps":60}\n{"type":"user","text":"hi"}\n',
                           on_budget=got.append)
        self.assertEqual(got, [{"type": "budget", "steps": 60}])
        self.assertEqual(items, ["hi", None])

    def test_multi_calls_callback_and_keeps_reading(self):
        got = []
        items = self._feed(
            '{"type":"multi","n":3}\n{"type":"multi","n":0}\n{"type":"user","text":"hi"}\n',
            on_multi=got.append)
        self.assertEqual(got, [3, 0])
        self.assertEqual(items, ["hi", None])

    def test_setting_and_tools_callbacks(self):
        settings, tools = [], []
        items = self._feed(
            '{"type":"setting","key":"self_tools","on":true}\n'
            '{"type":"tools","list":["py","disasm"]}\n'
            '{"type":"user","text":"hi"}\n',
            on_setting=lambda k, v: settings.append((k, v)),
            on_tools=tools.append)
        self.assertEqual(settings, [("self_tools", True)])
        self.assertEqual(tools, [["py", "disasm"]])
        self.assertEqual(items, ["hi", None])

    def test_model_calls_callback_and_keeps_reading(self):
        got = []
        items = self._feed(
            '{"type":"model","name":" X "}\n'
            '{"type":"model","name":""}\n'
            '{"type":"user","text":"hi"}\n',
            on_model=got.append)
        self.assertEqual(got, ["X", ""])
        self.assertEqual(items, ["hi", None])

    def test_team_calls_callback_and_old_args_compat(self):
        got = []
        items = self._feed(
            '{"type":"team","action":"status"}\n'
            '{"type":"user","text":"hi"}\n',
            on_team=got.append)
        self.assertEqual(got, [{"type": "team", "action": "status"}])
        self.assertEqual(items, ["hi", None])
        q: queue.Queue = queue.Queue()
        orig = sys.stdin
        sys.stdin = io.StringIO('{"type":"team","action":"status"}\n')
        try:
            _stdin_reader(q, None, None, None, None, None, None, None)
        finally:
            sys.stdin = orig
        self.assertEqual(q.get_nowait(), None)

    def test_ctf_calls_callback(self):
        got = []
        items = self._feed(
            '{"type":"ctf","on":true}\n'
            '{"type":"ctf","on":false}\n'
            '{"type":"ctf"}\n'
            '{"type":"user","text":"hi"}\n',
            on_ctf=got.append)
        self.assertEqual(got, [True, False, True])
        self.assertEqual(items, ["hi", None])
        # 老参数（不传 on_ctf）不炸
        q: queue.Queue = queue.Queue()
        orig = sys.stdin
        sys.stdin = io.StringIO('{"type":"ctf","on":true}\n')
        try:
            _stdin_reader(q, None, None, None, None, None, None, None)
        finally:
            sys.stdin = orig
        self.assertEqual(q.get_nowait(), None)

    def test_mcp_calls_callback_and_eight_arg_compat(self):
        got = []
        items = self._feed('{"type":"mcp"}\n{"type":"user","text":"hi"}\n',
                           on_mcp=lambda: got.append(1))
        self.assertEqual(got, [1])
        self.assertEqual(items, ["hi", None])
        # 只传 8 个位置参数（不带 on_mcp）也不炸
        q: queue.Queue = queue.Queue()
        orig = sys.stdin
        sys.stdin = io.StringIO('{"type":"mcp"}\n')
        try:
            _stdin_reader(q, None, None, None, None, None, None, None)
        finally:
            sys.stdin = orig
        self.assertEqual(q.get_nowait(), None)

    def test_resume_calls_callback_and_ignores_empty(self):
        got = []
        items = self._feed(
            '{"type":"resume","tag":"chat-x"}\n'
            '{"type":"resume","tag":""}\n'
            '{"type":"user","text":"hi"}\n',
            on_resume=got.append)
        self.assertEqual(got, ["chat-x"])
        self.assertEqual(items, ["hi", None])


class TestLoadResume(unittest.TestCase):
    def _make_run(self, root, tag="t1"):
        rd = root / "runs" / tag
        (rd / "workspace").mkdir(parents=True)
        tp = rd / "transcript.jsonl"
        with Recorder(tp, model="m") as rec:
            rec.append("message", 0, {"role": "system", "content": "SYS"})
            rec.append("message", 0, {"role": "user", "content": "hi"})
        (rd / "summary.json").write_text(json.dumps({
            "model": "m", "expect": "flag{x}", "hint": "H",
        }, ensure_ascii=False), encoding="utf-8")
        return rd, tp

    def test_load_resume_reads_state_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rd, tp = self._make_run(root)
            events = []
            with mock.patch.object(bridge_mod.runner, "ROOT", root), \
                 mock.patch.object(bridge_mod, "_emit", events.append):
                r = _load_resume("t1")
        self.assertIsNotNone(r)
        self.assertEqual(r["ws"], rd / "workspace")
        self.assertEqual(r["transcript"], tp)
        self.assertEqual(r["model"], "m")
        self.assertEqual(r["system"], "SYS")
        self.assertEqual(r["expect"], "flag{x}")
        self.assertEqual(r["hint"], "H")
        self.assertEqual(r["n_msgs"], 2)
        self.assertEqual(events, [])

    def test_load_resume_missing_emits_fatal(self):
        events = []
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(bridge_mod.runner, "ROOT", Path(td)), \
                 mock.patch.object(bridge_mod, "_emit", events.append):
                r = _load_resume("nope")
        self.assertIsNone(r)
        self.assertEqual(events[0]["kind"], "fatal")
        self.assertIn("没有 runs/nope/transcript.jsonl",
                      events[0]["data"]["error"])


def _spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name}}


class _ToolKernel:
    def __init__(self):
        self.tools: list[dict] = []
        self.tool_names: set[str] = set()


class TestToolRuntime(unittest.TestCase):
    SPECS = [_spec(n) for n in (
        "exec", "read_file", "write_file", "edit_file", "list_dir", "py", "elf_evidence",
        "disasm", "http", "session", "skill")]

    def _rt(self, self_tools=False):
        state = {"settings": {"self_tools": self_tools}, "tools": [], "kernel": None}
        events = []
        rt = bridge_mod._ToolRuntime(self.SPECS, lambda n, a: f"call:{n}",
                                     state, events.append)
        k = _ToolKernel()
        state["kernel"] = k
        return rt, state, k, events

    @staticmethod
    def _names(kernel):
        return {(s.get("function") or {}).get("name") for s in kernel.tools}

    def test_apply_tools_filters_syncs_and_emits(self):
        rt, state, k, events = self._rt()
        msg = rt.apply(["py", "disasm", "bogus", "py"], k)
        self.assertEqual(self._names(k), {"exec", "py", "disasm"})
        self.assertEqual(k.tool_names, {"exec", "py", "disasm"})
        self.assertEqual(state["tools"], ["py", "disasm"])
        self.assertIn("工具已切换", msg)
        self.assertIn("py", msg)
        self.assertEqual(events[-1], {"kind": "tools", "data": {"tools": ["py", "disasm"]}})

    def test_apply_notify_false_skips_tools_event(self):
        rt, state, k, events = self._rt()
        rt.apply(["py"], k, notify=False)
        self.assertEqual(state["tools"], ["py"])
        self.assertEqual(self._names(k), {"exec", "py"})
        self.assertEqual(events, [])

    def test_self_tools_adds_and_removes_update_tools(self):
        rt, state, k, _events = self._rt(self_tools=False)
        rt.apply(["py"], k)
        self.assertNotIn("update_tools", self._names(k))
        state["settings"]["self_tools"] = True
        rt.apply(["py"], k)
        self.assertIn("update_tools", self._names(k))
        self.assertIn("update_tools", k.tool_names)
        state["settings"]["self_tools"] = False
        rt.apply(["py"], k)
        self.assertNotIn("update_tools", self._names(k))

    def test_dispatch_update_tools_and_validation(self):
        rt, state, k, events = self._rt(self_tools=True)
        msg = rt.dispatch("update_tools", {"tools": ["py"]})
        self.assertIn("工具已切换", msg)
        self.assertEqual(self._names(k), {"exec", "py", "update_tools"})
        self.assertTrue(any(e.get("kind") == "status" for e in events))
        bad = rt.dispatch("update_tools", {"tools": "py"})
        self.assertIn("必须是字符串数组", bad)
        self.assertEqual(self._names(k), {"exec", "py", "update_tools"})
        self.assertEqual(rt.dispatch("exec", {}), "call:exec")
        state["kernel"] = None
        self.assertIn("当前会话未就绪", rt.dispatch("update_tools", {"tools": ["py"]}))

    def test_specs_for_save_skill_gating(self):
        rt, state, _k, _events = self._rt(self_tools=False)
        names = {s["function"]["name"] for s in rt.specs_for(["py", "skills"])[1]}
        self.assertNotIn("update_tools", names)
        self.assertNotIn("save_skill", names)
        state["settings"]["self_tools"] = True
        names = {s["function"]["name"] for s in rt.specs_for(["py", "skills"])[1]}
        self.assertIn("update_tools", names)
        self.assertIn("save_skill", names)
        names_py = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertIn("update_tools", names_py)
        self.assertNotIn("save_skill", names_py)

    def test_save_skill_writes_user_dir_frontmatter_and_reloads(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            builtin, user = base / "builtin", base / "user"
            builtin.mkdir(); user.mkdir()
            (builtin / "a.md").write_text("---\nname: a\n---\nA\n", encoding="utf-8")
            dirs = [builtin, user]
            book = SkillBook(load_skills(dirs), dirs=dirs)
            rt, state, k, events = self._rt(self_tools=True)
            rt.skill_book = book
            rt.skill_dir = user
            rt.apply(["py", "skills"], k)
            msg = rt.dispatch("save_skill", {
                "name": "my-skill", "when": "遇到 X", "tags": ["a", "b"],
                "body": "步骤一\n步骤二"})
            self.assertIn("已保存并生效", msg)
            p = user / "my-skill.md"
            self.assertTrue(p.exists())
            text = p.read_text(encoding="utf-8")
            self.assertIn("name: my-skill", text)
            self.assertIn("when: 遇到 X", text)
            self.assertIn("tags: a, b", text)
            self.assertIn("步骤一", text)
            self.assertNotIn(".tmp", " ".join(x.name for x in user.iterdir()))
            self.assertIn("my-skill", book.listing())
            self.assertIn("步骤一", book.get("my-skill"))

    def test_save_skill_rejects_bad_name_and_big_body(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            user = base / "user"
            user.mkdir()
            dirs = [user]
            book = SkillBook(load_skills(dirs), dirs=dirs)
            rt, _state, _k, _events = self._rt(self_tools=True)
            rt.skill_book = book
            rt.skill_dir = user
            for bad in ("../x", "", "a/b", "x" * 41, "名字"):
                msg = rt.dispatch("save_skill", {"name": bad, "body": "x"})
                self.assertIn("name", msg)
                self.assertTrue(any(x.name.endswith(".md") for x in user.iterdir()) is False)
            msg = rt.dispatch("save_skill", {"name": "ok", "body": "x" * (MAX_BODY + 1)})
            self.assertIn("超过", msg)
            self.assertFalse((user / "ok.md").exists())
            msg = rt.dispatch("save_skill", {"name": "ok", "body": "   "})
            self.assertIn("body", msg)
            self.assertFalse((user / "ok.md").exists())

    def test_clean_tools_accepts_mcp(self):
        self.assertEqual(bridge_mod._clean_tools(["mcp", "py", "nope"]), ["mcp", "py"])

    def test_specs_for_mcp_prefix_gating(self):
        specs = [_spec("mcp__echo__ping"), _spec("read_file"), _spec("py")]
        state = {"settings": {"self_tools": False}, "tools": [], "kernel": None}
        rt = bridge_mod._ToolRuntime(specs, lambda n, a: "", state)

        names_mcp = {s["function"]["name"] for s in rt.specs_for(["mcp"])[1]}
        self.assertIn("mcp__echo__ping", names_mcp)
        self.assertNotIn("read_file", names_mcp)

        names_py = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertIn("py", names_py)
        self.assertNotIn("mcp__echo__ping", names_py)

        names_none = {s["function"]["name"] for s in rt.specs_for([])[1]}
        self.assertNotIn("mcp__echo__ping", names_none)
        self.assertNotIn("read_file", names_none)

    def test_dispatch_mcp_tool_goes_to_dispatch_all(self):
        calls = []
        state = {"settings": {"self_tools": False}, "tools": [], "kernel": None}
        rt = bridge_mod._ToolRuntime(
            [], lambda n, a: calls.append((n, a)) or "ok", state)
        self.assertEqual(rt.dispatch("mcp__echo__ping", {"x": 1}), "ok")
        self.assertEqual(calls, [("mcp__echo__ping", {"x": 1})])

    def test_specs_for_team_tools_gating(self):
        state = {"settings": {"self_tools": False, "team": True}, "team_mode": True,
                 "tools": [], "kernel": None}
        rt = bridge_mod._ToolRuntime([], lambda n, a: "", state)
        names = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertIn("team_spawn", names)
        self.assertIn("team_status", names)

        state["team_mode"] = False
        names = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertNotIn("team_spawn", names)
        self.assertNotIn("team_status", names)

        state["team_mode"] = True
        state["settings"]["team"] = False
        names = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertNotIn("team_spawn", names)

        # computer_use 门控 window（从 specs_all 取；没挂 window spec 时安静跳过）
        state2 = {"settings": {"self_tools": False, "team": False,
                               "computer_use": False}, "tools": [], "kernel": None}
        rt2 = bridge_mod._ToolRuntime([_spec("window"), _spec("py")],
                                      lambda n, a: "", state2)
        names = {s["function"]["name"] for s in rt2.specs_for(["py"])[1]}
        self.assertNotIn("window", names)
        state2["settings"]["computer_use"] = True
        names = {s["function"]["name"] for s in rt2.specs_for(["py"])[1]}
        self.assertIn("window", names)
        rt_none = bridge_mod._ToolRuntime([_spec("py")], lambda n, a: "", state2)
        names = {s["function"]["name"] for s in rt_none.specs_for(["py"])[1]}
        self.assertNotIn("window", names)

    def test_team_prompt_is_proactive(self):
        from cici.cli.bridge.tools import SPEC_TEAM_SPAWN, TEAM_SYSTEM_RULES
        desc = SPEC_TEAM_SPAWN["function"]["description"]
        self.assertIn("主动", desc)
        self.assertIn("不必等用户", desc)
        self.assertIn("必须", TEAM_SYSTEM_RULES)
        self.assertIn("team_spawn", TEAM_SYSTEM_RULES)
        self.assertIn("verify", TEAM_SYSTEM_RULES)
        self.assertIn("没有开 agent", TEAM_SYSTEM_RULES)

    def test_specs_for_dev_gates_provider_and_handle_setting(self):
        state = {"settings": {"self_tools": False, "dev": False},
                 "tools": [], "kernel": None}
        rt = bridge_mod._ToolRuntime([], lambda n, a: "", state)
        names = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertNotIn("provider", names)
        applied = []
        events = []
        self.assertTrue(bridge_mod._handle_setting(
            state, "dev", True, lambda *a: applied.append(a), events.append))
        self.assertIs(state["settings"]["dev"], True)
        self.assertEqual(applied, [])
        self.assertEqual(events[-1]["data"]["text"], "dev = 开")
        names = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertIn("provider", names)
        self.assertTrue(bridge_mod._handle_setting(
            state, "dev", False, lambda *a: applied.append(a), events.append))
        self.assertEqual(events[-1]["data"]["text"], "dev = 关")
        names = {s["function"]["name"] for s in rt.specs_for(["py"])[1]}
        self.assertNotIn("provider", names)

    def test_dispatch_provider_uses_provider_fn(self):
        calls = []
        state = {"settings": {"dev": True}, "tools": [], "kernel": None,
                 "provider_fn": lambda a: calls.append(a) or "PROVIDER-OK"}
        rt = bridge_mod._ToolRuntime([], lambda n, a: "fallback", state)
        self.assertEqual(rt.dispatch("provider", {"action": "models"}), "PROVIDER-OK")
        self.assertEqual(calls, [{"action": "models"}])
        state.pop("provider_fn")
        self.assertIn("未就绪", rt.dispatch("provider", {"action": "models"}))

    def test_dispatch_team_tools(self):
        tm = mock.Mock()
        tm.status.return_value = "TEAM-STATUS"
        tm.spawn.return_value = "SPAWN-OUT"
        state = {"settings": {"self_tools": False, "team": True}, "team_mode": True,
                 "tools": [], "kernel": None, "team": tm}
        rt = bridge_mod._ToolRuntime([], lambda n, a: "", state)
        self.assertEqual(rt.dispatch("team_spawn", {"role": "recon", "task": "x"}),
                         "SPAWN-OUT")
        tm.spawn.assert_called_once_with("recon", "x", None)
        self.assertEqual(rt.dispatch("team_status", {}), "TEAM-STATUS")
        state["team"] = None
        self.assertIn("团队未就绪", rt.dispatch("team_status", {}))

    def test_handle_setting_team_toggles_without_applying_tools(self):
        rt, state, _k, events = self._rt()
        applied = []
        self.assertTrue(bridge_mod._handle_setting(
            state, "team", True, lambda *a: applied.append(a), events.append))
        self.assertIs(state["settings"]["team"], True)
        self.assertEqual(applied, [])
        self.assertEqual(events[-1]["data"]["text"], "team = 开")
        self.assertTrue(bridge_mod._handle_setting(
            state, "team", False, lambda *a: applied.append(a), events.append))
        self.assertIs(state["settings"]["team"], False)
        self.assertEqual(events[-1]["data"]["text"], "team = 关")
        # computer_use 同样只写 settings + 回显，不在这里重挂工具
        self.assertTrue(bridge_mod._handle_setting(
            state, "computer_use", True, lambda *a: applied.append(a), events.append))
        self.assertIs(state["settings"]["computer_use"], True)
        self.assertEqual(applied, [])
        self.assertEqual(events[-1]["data"]["text"], "computer_use = 开")
        self.assertTrue(bridge_mod._handle_setting(
            state, "computer_use", False, lambda *a: applied.append(a), events.append))
        self.assertEqual(events[-1]["data"]["text"], "computer_use = 关")
        self.assertFalse(bridge_mod._handle_setting(
            state, "nope", True, lambda *a: applied.append(a), events.append))

    def test_handle_setting_ignores_unknown_key(self):
        rt, state, k, events = self._rt()
        self.assertFalse(bridge_mod._handle_setting(
            state, "nope", True, rt.apply, events.append))
        self.assertEqual(state["settings"], {"self_tools": False})
        self.assertEqual(events, [])
        self.assertTrue(bridge_mod._handle_setting(
            state, "self_tools", True, rt.apply, events.append))
        self.assertTrue(state["settings"]["self_tools"])
        self.assertIn("update_tools", self._names(k))
        self.assertTrue(any("self_tools = 开" in str(e) for e in events))


class _FakeLLM:
    def __init__(self, **kw):
        self.kw = kw
        self.model = kw.get("model")
        self.base_url = kw.get("base_url")
        self.api_key = kw.get("api_key")


class _FakeKernel:
    def __init__(self, **kw):
        self.kw = kw
        self.rec = kw.get("recorder")
        self.llm = kw.get("llm")
        self.external_usage = []
        self._fail_counts = {}
        self._solved = False

    def report_external_usage(self, source, usage):
        self.external_usage.append((source, usage))

    def run(self, task):
        self.task = task
        return SimpleNamespace(reason="answer", steps=1, cost=0.0,
                               answer="ok", usage={})

    def request_stop(self):
        pass

    def close(self):
        if self.rec is not None:
            self.rec.close()


class TestBridgeModelSwitch(unittest.TestCase):
    def _run(self, stdin_text: str, env: dict, kernel_cls=_FakeKernel):
        main_mod = importlib.import_module("cici.cli.main")
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root = base / "root"
        root.mkdir()
        template = base / "template"
        template.mkdir()
        args = main_mod.build_parser().parse_args(
            ["bridge", "--workdir", str(template), "--tag", "t-model",
             "--model", "deepseek-flash"])
        llms, kernels = [], []

        def make_llm(**kw):
            x = _FakeLLM(**kw)
            llms.append(x)
            return x

        def make_kernel(**kw):
            x = kernel_cls(**kw)
            kernels.append(x)
            return x

        out = io.StringIO()
        with mock.patch.object(bridge_mod.runner, "ROOT", root), \
             mock.patch.object(bridge_mod.providers, "load_env", lambda: dict(env)), \
             mock.patch.object(sess, "OpenAILLM", make_llm), \
             mock.patch.object(bridge_mod.assemble, "Kernel", make_kernel), \
             mock.patch.object(sess, "load_skills", lambda *a: []), \
             mock.patch.object(sess, "system_prompt", lambda *a, **k: "SYS"), \
             mock.patch.object(sess, "build",
                               lambda ws, artifacts=None, **kw: ([], lambda n, a: "")), \
             mock.patch.object(sys, "stdin", io.StringIO(stdin_text)), \
             mock.patch.object(sys, "stdout", out):
            with contextlib.redirect_stdout(out):
                rc = bridge_mod.bridge(args)
        events = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        return rc, events, llms, kernels

    def test_model_switch_same_provider_mutates_llm_model(self):
        rc, events, llms, kernels = self._run(
            '{"type":"model","name":"deepseek-v4-pro"}\n'
            '{"type":"user","text":"hi"}\n{"type":"exit"}\n',
            {"DEEPSEEK_API_KEY": "fake"})
        self.assertEqual(rc, 0)
        self.assertEqual(len(llms), 1)
        self.assertEqual(llms[0].model, "deepseek-v4-pro")
        self.assertTrue(kernels and kernels[0].llm is llms[0])
        comp = kernels[0].kw.get("before_call")
        self.assertIsInstance(comp, bridge_mod.compact.Compactor)
        self.assertIs(comp.llm, llms[0])
        self.assertIs(comp.llm, kernels[0].llm)
        self.assertEqual(comp.context_tokens,
                         bridge_mod.runner.CONTEXT_TOKENS.get("deepseek-v4-pro", 128_000))
        status = [e["data"]["text"] for e in events if e.get("kind") == "status"]
        self.assertIn("模型已切换：（DeepSeek 官方）deepseek-v4-pro", status)

    def test_model_switch_cross_provider_rebuilds_llm(self):
        rc, events, llms, kernels = self._run(
            '{"type":"model","name":"qwen4-max"}\n'
            '{"type":"user","text":"hi"}\n{"type":"exit"}\n',
            {"DEEPSEEK_API_KEY": "fake", "QWEN_API_KEY": "qfake"})
        self.assertEqual(rc, 0)
        self.assertEqual(len(llms), 2)
        new = llms[1]
        self.assertEqual(new.model, "qwen4-max")
        self.assertEqual(new.base_url, bridge_mod.runner.BASES["bailian"])
        self.assertEqual(new.api_key, "qfake")
        self.assertTrue(kernels and kernels[0].llm is new)
        comp = kernels[0].kw.get("before_call")
        self.assertIsInstance(comp, bridge_mod.compact.Compactor)
        self.assertIs(comp.llm, new)
        status = [e["data"]["text"] for e in events if e.get("kind") == "status"]
        self.assertIn("模型已切换：（阿里云百炼）qwen4-max", status)

    def test_model_switch_missing_key_reports_status_keeps_model(self):
        rc, events, llms, kernels = self._run(
            '{"type":"model","name":"qwen4-max"}\n'
            '{"type":"user","text":"hi"}\n{"type":"exit"}\n',
            {"DEEPSEEK_API_KEY": "fake"})
        self.assertEqual(rc, 0)
        self.assertEqual(len(llms), 1)
        self.assertEqual(llms[0].model, "deepseek-flash")
        self.assertTrue(kernels and kernels[0].llm is llms[0])
        status = [e["data"]["text"] for e in events if e.get("kind") == "status"]
        self.assertIn("切换失败：bailian 没有 key（在 /login 里配）", status)
        self.assertFalse(any("模型已切换" in t for t in status))


    def test_model_switch_updates_compactor_context_tokens(self):
        rc, events, llms, kernels = self._run(
            '{"type":"model","name":"MiniMax-M4"}\n'
            '{"type":"user","text":"hi"}\n{"type":"exit"}\n',
            {"DEEPSEEK_API_KEY": "fake", "MINIMAX_API_KEY": "mfake"})
        self.assertEqual(rc, 0)
        self.assertEqual(len(llms), 2)
        comp = kernels[0].kw.get("before_call")
        self.assertIsInstance(comp, bridge_mod.compact.Compactor)
        self.assertIs(comp.llm, llms[1])
        self.assertIs(comp.llm, kernels[0].llm)
        self.assertEqual(comp.context_tokens, 200_000)
        self.assertEqual(llms[1].base_url, bridge_mod.runner.BASES["minimax"])


class _CompactingKernel(_FakeKernel):
    def run(self, task):
        self._fail_counts = {("exec", "x" * 100): 2}
        self._solved = True
        self.facts = self.kw["state_facts"](5)
        cb = self.kw.get("on_event")
        if cb is not None:
            cb(SimpleNamespace(kind="compacted", step=5,
                               data={"ok": True, "before": 12, "after": 4}))
            cb(SimpleNamespace(kind="compacted", step=6,
                               data={"ok": False, "error": "bad rewrite"}))
        return super().run(task)


class TestBridgeCompactor(unittest.TestCase):
    def test_kernel_compactor_state_facts_and_compacted_status(self):
        main_mod = importlib.import_module("cici.cli.main")
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root = base / "root"
        root.mkdir()
        template = base / "template"
        template.mkdir()
        args = main_mod.build_parser().parse_args(
            ["bridge", "--workdir", str(template), "--tag", "t-comp",
             "--model", "deepseek-flash"])
        kernels = []

        def make_kernel(**kw):
            x = _CompactingKernel(**kw)
            kernels.append(x)
            return x

        out = io.StringIO()
        with mock.patch.object(bridge_mod.runner, "ROOT", root), \
             mock.patch.object(bridge_mod.providers, "load_env",
                               lambda: {"DEEPSEEK_API_KEY": "fake"}), \
             mock.patch.object(sess, "OpenAILLM", _FakeLLM), \
             mock.patch.object(bridge_mod.assemble, "Kernel", make_kernel), \
             mock.patch.object(sess, "load_skills", lambda *a: []), \
             mock.patch.object(sess, "system_prompt", lambda *a, **k: "SYS"), \
             mock.patch.object(sess, "build",
                               lambda ws, artifacts=None, **kw: ([], lambda n, a: "")), \
             mock.patch.object(sys, "stdin", io.StringIO(
                 '{"type":"user","text":"hi"}\n{"type":"exit"}\n')), \
             mock.patch.object(sys, "stdout", out):
            with contextlib.redirect_stdout(out):
                rc = bridge_mod.bridge(args)
        self.assertEqual(rc, 0)
        k = kernels[0]
        comp = k.kw.get("before_call")
        self.assertIsInstance(comp, bridge_mod.compact.Compactor)
        self.assertTrue(callable(k.kw.get("state_facts")))
        self.assertEqual(comp.on_usage, k.report_external_usage)
        self.assertIs(getattr(comp.on_usage, "__self__", None), k)
        self.assertEqual(k.facts["step"], 5)
        self.assertTrue(k.facts["solved"])
        self.assertEqual(k.facts["failed_routes"][0]["tool"], "exec")
        self.assertEqual(len(k.facts["failed_routes"][0]["args"]), 80)
        events = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        self.assertFalse(any(e.get("kind") == "compacted" for e in events))
        status = [e["data"]["text"] for e in events if e.get("kind") == "status"]
        self.assertIn("上下文已压缩：12 → 4 条", status)
        self.assertIn("压缩未生效", status)


class TestBridgeWorkspace(unittest.TestCase):
    def _run(self, extra_args=()):
        main_mod = importlib.import_module("cici.cli.main")
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root = base / "root"
        root.mkdir()
        template = base / "template"
        template.mkdir()
        (template / "note.txt").write_text("hello", encoding="utf-8")
        tag = "t-ws"
        args = main_mod.build_parser().parse_args(
            ["bridge", "--workdir", str(template), "--tag", tag, *extra_args])
        built_ws = []
        out = io.StringIO()
        with mock.patch.object(bridge_mod.runner, "ROOT", root), \
             mock.patch.object(bridge_mod.providers, "load_env",
                               lambda: {"DEEPSEEK_API_KEY": "fake"}), \
             mock.patch.object(sess, "OpenAILLM", _FakeLLM), \
             mock.patch.object(bridge_mod.assemble, "Kernel", _FakeKernel), \
             mock.patch.object(sess, "load_skills", lambda *a: []), \
             mock.patch.object(sess, "system_prompt", lambda *a, **k: "SYS"), \
             mock.patch.object(sess, "build",
                               lambda ws, artifacts=None, **kw: (
                                   built_ws.append(ws) or [], lambda n, a: "")), \
             mock.patch.object(sys, "stdin",
                               io.StringIO('{"type":"user","text":"hi"}\n'
                                           '{"type":"exit"}\n')), \
             mock.patch.object(sys, "stdout", out):
            with contextlib.redirect_stdout(out):
                rc = bridge_mod.bridge(args)
        events = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        ready = next(e for e in events if e.get("kind") == "ready")
        return rc, ready, built_ws, template, root / "runs" / tag

    def test_default_copies_template_to_session_workspace(self):
        rc, ready, built_ws, template, run_dir = self._run()
        ws = run_dir / "workspace"
        self.assertEqual(rc, 0)
        self.assertEqual(ready["workspace"], str(ws))
        self.assertEqual(ready.get("engine"), "cici")
        self.assertEqual(ready.get("engine_version"), cici_version)
        self.assertEqual(ready.get("settings"), {"self_tools": False, "team": False,
                                                 "computer_use": False, "dev": False})
        self.assertEqual(ready.get("tools"), ["files", "py"])
        self.assertEqual((ws / "note.txt").read_text(encoding="utf-8"), "hello")
        self.assertEqual(built_ws[0], ws)
        # 模板目录保持原样（没被改）
        self.assertEqual((template / "note.txt").read_text(encoding="utf-8"), "hello")
        self.assertEqual({p.name for p in template.iterdir()}, {"note.txt"})

    def test_tools_arg_filters_ready_tools(self):
        rc, ready, _built_ws, _template, _run_dir = self._run(
            ("--tools", "py,disasm,bogus"))
        self.assertEqual(rc, 0)
        self.assertEqual(ready.get("tools"), ["py", "disasm"])

    def test_in_place_works_directly_in_workdir(self):
        rc, ready, built_ws, template, run_dir = self._run(("--in-place",))
        self.assertEqual(rc, 0)
        self.assertEqual(ready["workspace"], str(template.resolve()))
        self.assertEqual(built_ws[0], template.resolve())
        self.assertFalse((run_dir / "workspace").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
