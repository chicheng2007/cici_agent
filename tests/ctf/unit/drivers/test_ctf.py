"""driver 的判据与 writeup。"""
import json
import tempfile
import unittest
from pathlib import Path

from cici.core import Result
from cici.drivers import annotate_tool_result, find_flag, make_check, make_escape, system_prompt, write_writeup


def msg(role, content):
    return {"role": role, "content": content}


class TestSystemPrompt(unittest.TestCase):
    def test_wsl_hint_on(self):
        text = system_prompt(Path("/tmp/ws"), wsl=True)
        self.assertIn("wsl=true", text)
        self.assertIn("py 工具仍跑在 Windows", text)

    def test_wsl_hint_off(self):
        text = system_prompt(Path("/tmp/ws"), wsl=False)
        self.assertNotIn("wsl=true", text)

    def test_cwd_alias_replaces_workspace(self):
        text = system_prompt(Path("/tmp/real-ws"), cwd_alias="/x/ctf_work")
        self.assertIn("<cwd>\n/x/ctf_work\n</cwd>", text)
        self.assertNotIn("/tmp/real-ws", text)

    def test_cwd_alias_default_keeps_workspace(self):
        text = system_prompt(Path("/tmp/real-ws"))
        self.assertIn("<cwd>\n/tmp/real-ws\n</cwd>", text)

    def test_disasm_guidance(self):
        # 反汇编指引改由工具自带的 GUIDELINES 提供（不再写死在 SYSTEM_PROMPT 里）
        specs = [{"type": "function", "function": {"name": "disasm", "description": "反汇编"}}]
        text = system_prompt(Path("/tmp/ws"), tools=specs, model="deepseek-flash", provider="deepseek")
        self.assertIn("- disasm:", text)
        self.assertIn("手写 capstone", text)
        # 零策略原则：提示里不再有手写的解题策略句
        self.assertNotIn("拿到真 flag 后直接回答", text)


class TestAnnotateToolResult(unittest.TestCase):
    def test_capstone_signature_appends_note(self):
        raw = "Traceback (most recent call last):\ncapstone.CsError: Misaligned instruction"
        out = annotate_tool_result("py", {}, raw)
        self.assertTrue(out.startswith(raw.rstrip()))
        self.assertIn("【系统】", out)
        self.assertIn("disasm", out)

    def test_idempotent(self):
        raw = "capstone returned 0 instructions"
        once = annotate_tool_result("py", {}, raw)
        twice = annotate_tool_result("py", {}, once)
        self.assertEqual(once, twice)
        self.assertEqual(once.count("【系统】"), 1)

    def test_normal_and_empty_unchanged(self):
        self.assertEqual(annotate_tool_result("exec", {}, "hello"), "hello")
        self.assertEqual(annotate_tool_result("exec", {}, ""), "")


class TestMakeEscape(unittest.TestCase):
    def test_repeat_cooldown_and_escalation(self):
        hook = make_escape("换 llvm-mc 或 disasm", after_steps=12)
        first = hook({"step": 12, "stuck": 0})
        self.assertEqual(first, "【提示】换 llvm-mc 或 disasm")
        self.assertIsNone(hook({"step": 13, "stuck": 0}))
        second = hook({"step": 20, "stuck": 0})
        self.assertIn("第 2 次", second)
        self.assertNotEqual(first, second)
        self.assertIn("换 llvm-mc 或 disasm", second)
        third = hook({"step": 28, "stuck": 0})
        self.assertIn("第 3 次", third)
        self.assertIn("最后一次", third)
        self.assertIsNone(hook({"step": 40, "stuck": 0}))
        self.assertIsNone(hook({"step": 100, "stuck": 99}))

    def test_not_hit_before_threshold_but_stuck_triggers(self):
        hook = make_escape("提示", after_steps=14, stuck_after=3)
        self.assertIsNone(hook({"step": 5, "stuck": 2}))
        self.assertEqual(hook({"step": 5, "stuck": 3}), "【提示】提示")

    def test_custom_max_times_and_cooldown(self):
        hook = make_escape("x", after_steps=12, max_times=2, cooldown=5)
        self.assertIn("【提示】", hook({"step": 12, "stuck": 0}))
        self.assertIsNone(hook({"step": 16, "stuck": 0}))
        second = hook({"step": 17, "stuck": 0})
        self.assertIn("第 2 次", second)
        self.assertIn("最后一次", second)
        self.assertIsNone(hook({"step": 30, "stuck": 0}))

    def test_behavior_feedback_tool_sequence(self):
        hook = make_escape("换 llvm-mc 或 disasm", after_steps=12)
        first = hook({"step": 12, "last_tool": "py"})
        self.assertEqual(first, "【提示】换 llvm-mc 或 disasm")
        self.assertIsNone(hook({"step": 13, "last_tool": "py"}))
        second = hook({"step": 20, "last_tool": "py"})
        self.assertIn("第 2 次", second)
        self.assertIn("还在用 py", second)
        third = hook({"step": 28, "last_tool": "py"})
        self.assertIn("第 3 次", third)
        self.assertIn("最后一次", third)
        self.assertIn("还在用 py", third)
        self.assertIsNone(hook({"step": 36, "last_tool": "py"}))

    def test_behavior_feedback_stops_when_tool_changes(self):
        hook = make_escape("换工具", after_steps=12)
        self.assertIn("【提示】", hook({"step": 12, "last_tool": "py"}))
        self.assertIsNone(hook({"step": 20, "last_tool": "disasm"}))
        self.assertIsNone(hook({"step": 28, "last_tool": "disasm"}))
        self.assertIsNone(hook({"step": 100, "last_tool": "py"}))

    def test_stuck_signal_with_last_tool(self):
        hook = make_escape("提示", after_steps=14, stuck_after=3)
        out = hook({"step": 3, "stuck": 5, "last_tool": "exec"})
        self.assertIn("【提示】", out)


class TestCheck(unittest.TestCase):
    def test_expect_is_exact(self):
        check = make_check("flag{real_one}")
        self.assertFalse(check([msg("tool", "flag{fake_one}")]))
        self.assertTrue(check([msg("tool", "结果: flag{real_one}")]))

    def test_loose_ignores_placeholder(self):
        check = make_check(None)
        self.assertFalse(check([msg("tool", "格式：flag{...}")]))
        self.assertTrue(check([msg("tool", "flag{abc123}")]))

    def test_loose_ignores_non_content(self):
        check = make_check(None)
        self.assertFalse(check([{"role": "assistant", "tool_calls": []}]))


class TestConsistency(unittest.TestCase):
    def test_check_and_find_agree(self):
        """判据与 writeup 用同一份提取逻辑：predicate 为真 ⟺ extract 非空。"""
        cases = [
            ([msg("tool", "flag{real_one}")], "flag{real_one}"),
            ([msg("tool", "格式：flag{...}")], None),
            ([msg("tool", "没有")], "flag{nope}"),
            ([msg("assistant", "flag{other}")], None),
        ]
        for tail, expect in cases:
            check = make_check(expect)
            r = Result(reason="x", answer=None, messages=tail)
            found = find_flag(r, expect)
            self.assertEqual(check(tail), found is not None,
                             f"判据与提取不一致: tail={tail} expect={expect} found={found}")


class TestFindFlag(unittest.TestCase):
    def test_from_history_by_expect(self):
        r = Result(reason="success", answer=None, messages=[
            msg("tool", "$ exec: cat\n═══\nflag{real_one}\n═══")])
        self.assertEqual(find_flag(r, "flag{real_one}"), "flag{real_one}")

    def test_from_answer(self):
        r = Result(reason="success", answer="拿到 flag{abcd}", messages=[])
        self.assertEqual(find_flag(r), "flag{abcd}")

    def test_missing(self):
        r = Result(reason="steps", answer=None, messages=[msg("tool", "没有")])
        self.assertIsNone(find_flag(r, "flag{nope}"))


class TestWriteup(unittest.TestCase):
    def test_generates_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            rows = [
                {"kind": "message", "step": 1, "data": {"role": "assistant", "tool_calls": [
                    {"id": "c1", "type": "function",
                     "function": {"name": "exec", "arguments": '{"command":"ls"}'}}]}},
                {"kind": "message", "step": 1, "data": {"role": "tool",
                                                       "tool_call_id": "c1",
                                                       "content": "$ exec: ls\n═══\na\nb\n═══"}},
                {"kind": "message", "step": 2, "data": {"role": "assistant",
                                                        "content": "flag{real_one}"}},
            ]
            (run / "transcript.jsonl").write_text(
                "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
            result = Result(reason="success", answer="flag{real_one}", steps=2,
                            cost=0.01, usage={"prompt_tokens": 10}, metrics={"elapsed_s": 1.2})
            p = write_writeup(run, result, challenge="challenges/misc1",
                              model="deepseek-flash", expect="flag{real_one}")
            text = p.read_text(encoding="utf-8")
        self.assertIn("# challenges/misc1", text)
        self.assertIn("flag{real_one}", text)
        self.assertIn("第 1 步 · `exec`", text)
        self.assertIn("deepseek-flash", text)


class TestHashCheck(unittest.TestCase):
    """expect_sha256：题目文件只存哈希，判据按哈希比。"""

    H = __import__("hashlib").sha256(b"flag{hidden}").hexdigest()

    def test_hit(self):
        check = make_check(expect_sha256=self.H)
        self.assertTrue(check([{"role": "assistant", "content": "答案 flag{hidden}"}]))

    def test_miss(self):
        check = make_check(expect_sha256=self.H)
        self.assertFalse(check([{"role": "assistant", "content": "flag{other}"}]))

    def test_plain_still_works(self):
        """同时给明文和哈希：任一命中即可。"""
        check = make_check("flag{plain}", self.H)
        self.assertTrue(check([{"role": "assistant", "content": "flag{plain}"}]))
        self.assertTrue(check([{"role": "assistant", "content": "flag{hidden}"}]))

    def test_no_expect_loose(self):
        """两个都不给 = 宽松模式（find_flag 语义），不能被 hash 分支搞坏。"""
        check = make_check()
        self.assertTrue(check([{"role": "assistant", "content": "flag{whatever}"}]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
