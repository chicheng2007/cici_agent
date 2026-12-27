"""v0.52.3 通用工作区会话：general 提示词 / 回答标记判据 / 新旧会话区分。"""
from __future__ import annotations

import unittest
from pathlib import Path

from cici.core import Kernel, MockLLM, Task
from cici.drivers import ctf as ctf_drv
from cici.drivers import general


class TestSystemPrompt(unittest.TestCase):
    def test_prompt_marker_and_cwd(self):
        p = general.system_prompt("/tmp/ws")
        self.assertTrue(p.startswith(general.GENERAL_PROMPT_MARKER + "\n"))
        self.assertIn("<cwd>\n/tmp/ws\n</cwd>", p)
        self.assertIn("简单问题直接回答", p)
        self.assertTrue(general.is_general_prompt(p))

    def test_wsl_note_only_when_windows_and_exec_present(self):
        exec_spec = [{"type": "function", "function": {"name": "exec"}}]
        py_only = [{"type": "function", "function": {"name": "py"}}]
        self.assertIn("Windows 环境", general.system_prompt(".", tools=exec_spec, wsl=True))
        self.assertNotIn("Windows 环境", general.system_prompt(".", tools=py_only, wsl=True))
        self.assertNotIn("Windows 环境", general.system_prompt(".", tools=exec_spec, wsl=False))

    def test_is_general_prompt_detects_ctf_prompt_and_none(self):
        self.assertFalse(general.is_general_prompt(ctf_drv.SYSTEM_PROMPT))
        self.assertFalse(general.is_general_prompt(None))
        self.assertFalse(general.is_general_prompt(""))
        # CTF 的 system_prompt（run 路径）必须不是通用会话
        ctf_p = ctf_drv.system_prompt("/tmp/ws")
        self.assertFalse(general.is_general_prompt(ctf_p))


class TestAnswerCheck(unittest.TestCase):
    def _tail(self, role, content, **kw):
        m = {"role": role, "content": content}
        m.update(kw)
        return [{"role": "user", "content": "题面 FLAG{user}"}, m]

    def test_none_or_blank_marker_means_no_check(self):
        self.assertIsNone(general.answer_check(None))
        self.assertIsNone(general.answer_check(""))
        self.assertIsNone(general.answer_check("   "))

    def test_matches_final_assistant_answer(self):
        chk = general.answer_check("FLAG{ok}")
        self.assertTrue(chk(self._tail("assistant", "答案是 FLAG{ok}")))
        self.assertFalse(chk(self._tail("assistant", "答案是别的")))

    def test_does_not_match_user_input_or_tool_output(self):
        chk = general.answer_check("FLAG{user}")
        # 标记只出现在用户题面 → 不算
        self.assertFalse(chk([{"role": "user", "content": "FLAG{user} 请解"}]))
        # 最后一条是 tool 结果（工具输出里有标记）→ 不算
        self.assertFalse(chk([{"role": "user", "content": "hi"},
                              {"role": "tool", "tool_call_id": "c1",
                               "name": "exec", "content": "FLAG{user}"}]))
        # 助手带 tool_calls 的消息即使 content 有标记也不算
        self.assertFalse(chk([{"role": "assistant", "content": "FLAG{user}",
                               "tool_calls": [{"id": "c1", "type": "function",
                                               "function": {"name": "exec",
                                                            "arguments": "{}"}}]}]))
        # 上一轮助手答对过，但这一轮最后是用户消息 → 不算
        self.assertFalse(chk([{"role": "assistant", "content": "FLAG{user}"},
                              {"role": "user", "content": "再来"}]))
        # 空 / 非字符串 content
        self.assertFalse(chk([]))
        self.assertFalse(chk([{"role": "assistant", "content": None}]))
        self.assertFalse(chk([{"role": "assistant", "content": ["FLAG{user}"]}]))


class TestKernelSuccessWithAnswerCheck(unittest.TestCase):
    def _run(self, reply: str, instruction: str = "请回答"):
        evs = []
        k = Kernel(llm=MockLLM([{"role": "assistant", "content": reply,
                                 "_usage": {"prompt_tokens": 1, "completion_tokens": 1}}]),
                   dispatch=lambda n, a: "", tools=[], system="SYS",
                   on_event=evs.append, retry_base=0)
        res = k.run(Task(instruction=instruction, workspace=".",
                         success=general.answer_check("DONE-MARK")))
        return res, evs

    def test_success_only_when_answer_contains_marker(self):
        res, evs = self._run("完成 DONE-MARK")
        self.assertTrue(res.ok)
        self.assertTrue(any(getattr(e, "kind", "") == "solved" for e in evs))
        res2, evs2 = self._run("还没做到")
        self.assertFalse(res2.ok)

    def test_marker_in_user_instruction_alone_does_not_solve(self):
        res, _ = self._run("做不到", instruction="只要回答里出现 DONE-MARK 就算过")
        self.assertFalse(res.ok)


class TestSummaryPrompt(unittest.TestCase):
    def test_summary_prompt_keeps_user_constraints_and_verification(self):
        s = general.SUMMARY_PROMPT
        self.assertIn("用户目标", s)
        self.assertIn("已验证", s)
        self.assertIn("未验证", s)
        self.assertIn("只输出摘要正文", s)


if __name__ == "__main__":
    unittest.main(verbosity=2)
