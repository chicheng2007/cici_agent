"""#21 LLM 错误分类 + 溢出恢复；#20/#22 摘要校验 + 文件账本；#16 单行折叠。"""
from __future__ import annotations

import json
import unittest

from cici.core import kernel as kernel_mod
from cici.core.kernel import Kernel, Task, classify_llm_error, trim_for_overflow
from cici.core.llm import LLMError
from cici.drivers.compact import SUMMARY_MARKER, Compactor, touched_files
from cici.tools.output import fold_long_lines


class _ScriptLLM:
    """前 n 次抛指定 LLMError，之后返回文本答案。"""

    def __init__(self, errors, answer="最终答案"):
        self.errors = list(errors)
        self.answer = answer
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        if self.errors:
            raise LLMError(self.errors.pop(0))
        return {"content": self.answer, "_usage": {"prompt_tokens": 10, "completion_tokens": 2}}


class TestClassify(unittest.TestCase):
    def test_classes(self):
        c = classify_llm_error
        self.assertEqual(c("HTTP 400: This model's maximum context length is 32768 tokens"),
                         "overflow")
        self.assertEqual(c("prompt is too long: 90000 tokens"), "overflow")
        self.assertEqual(c("HTTP 401: invalid api key"), "auth")
        self.assertEqual(c("HTTP 403 permission denied"), "auth")
        self.assertEqual(c("HTTP 429: rate limit exceeded"), "rate_limit")
        self.assertEqual(c("HTTP 503 service unavailable"), "server")
        self.assertEqual(c("请求超时（180s）"), "timeout")
        self.assertEqual(c("boom something broke"), "other")


class TestOverflowRecovery(unittest.TestCase):
    def _msgs(self):
        m = [{"role": "system", "content": "sys"}, {"role": "user", "content": "题面"}]
        for i in range(6):
            m.append({"role": "assistant", "content": f"a{i}"})
            m.append({"role": "user", "content": f"u{i}"})
        return m

    def test_trim_at_user_boundary(self):
        m = self._msgs()
        n0 = len(m)
        dropped = trim_for_overflow(m, keep_tail=4)
        self.assertGreater(dropped, 0)
        self.assertEqual(m[0]["role"], "system")
        self.assertIn("超出模型上下文窗口", m[1]["content"])
        self.assertLess(len(m), n0)
        # 尾部 4 条原样保留
        self.assertEqual(m[-4:], [{"role": "assistant", "content": "a4"},
                                  {"role": "user", "content": "u4"},
                                  {"role": "assistant", "content": "a5"},
                                  {"role": "user", "content": "u5"}])
        # 太短不砍
        short = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
        self.assertEqual(trim_for_overflow(short), 0)

    def _tool_turns_then(self, tail):
        """前 4 步正常工具轮（攒够历史），之后按 tail 剧本走。"""
        calls = []

        def chat(messages, tools=None, _c=calls, _t=list(tail)):
            _c.append(1)
            if len(_c) <= 4:
                return {"content": f"step {len(_c)}",
                        "tool_calls": [{"id": f"c{len(_c)}", "type": "function",
                                        "function": {"name": "exec",
                                                     "arguments": "{\"command\": \"echo\"}"}}],
                        "_usage": {"prompt_tokens": 10, "completion_tokens": 2}}
            if _t:
                raise LLMError(_t.pop(0))
            return {"content": "最终答案", "_usage": {"prompt_tokens": 10, "completion_tokens": 2}}

        llm = type("L", (), {"chat": staticmethod(chat), "calls": property(lambda self: len(calls))})()
        return llm

    def test_kernel_recovers_once_and_continues(self):
        llm = self._tool_turns_then(["HTTP 400: maximum context length exceeded (32768)"])
        events = []
        k = Kernel(llm=llm, dispatch=lambda n, a: "ok", on_event=lambda e: events.append(e),
                   max_retries=4)
        res = k.run(Task(instruction="做题", workspace="/tmp"))
        self.assertEqual(res.reason, "answer")
        self.assertEqual(res.answer, "最终答案")
        self.assertEqual(llm.calls, 6)                     # 4 工具轮 + 溢出 1 + 恢复后 1
        kinds = [(getattr(e, "kind", ""), (e.data or {}).get("class"),
                  (e.data or {}).get("dropped")) for e in events]
        self.assertIn(("llm_error", "overflow", None), kinds)
        self.assertTrue(any(k == "context_trimmed" and d for k, _c, d in kinds))
        self.assertFalse(any(k == "retry" for k, _c, _d in kinds))

    def test_overflow_twice_raises_fatal(self):
        llm = self._tool_turns_then(["HTTP 400 maximum context length exceeded",
                                     "HTTP 400 maximum context length exceeded"])
        k = Kernel(llm=llm, dispatch=lambda n, a: "ok")
        res = k.run(Task(instruction="做题", workspace="/tmp"))
        self.assertEqual(res.reason, "fatal")
        self.assertEqual(llm.calls, 6)                     # 一次性恢复：只多试一次（不是 4 次退避）

    def test_auth_error_no_retry(self):
        llm = _ScriptLLM(["HTTP 401: invalid api key"])
        k = Kernel(llm=llm, dispatch=lambda n, a: "", max_retries=4)
        res = k.run(Task(instruction="hi", workspace="/tmp"))
        self.assertEqual(res.reason, "fatal")
        self.assertEqual(llm.calls, 1)                     # 401 不重试


class _SumLLM:
    def __init__(self, resp):
        self.resp = resp

    def chat(self, messages, tools=None):
        return dict(self.resp)


def _msgs_with_paths():
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "题面"}]
    for i in range(8):
        msgs.append({"role": "assistant", "content": f"a{i} " + "x" * 200,
                     "tool_calls": [{"id": f"c{i}", "type": "function",
                                     "function": {"name": "read_file",
                                                  "arguments": json.dumps({"path": f"dir/f{i}.txt"})}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "name": "read_file",
                     "content": "y" * 200})
    msgs.append({"role": "assistant", "content": "end"})
    return msgs


class TestCompactValidateAndLedger(unittest.TestCase):
    def _comp(self, resp, events=None):
        c = Compactor(_SumLLM(resp), context_tokens=1000, reserve=100, keep_recent=300)
        if events is not None:
            c.on_event = lambda kind, step, **kw: events.append((kind, kw))
        return c

    def test_rejects_tool_call_summary(self):
        events = []
        msgs = _msgs_with_paths()
        out = self._comp({"content": "摘要", "tool_calls": [{"id": "x"}]}, events)(msgs)
        self.assertIs(out, msgs)                            # 原样返回（历史不变）
        self.assertEqual(events[-1][0], "compact_rejected")
        self.assertEqual(events[-1][1].get("reason"), "summary has tool_calls")

    def test_rejects_length_and_empty(self):
        events = []
        msgs = _msgs_with_paths()
        out = self._comp({"content": "摘要", "_finish_reason": "length"}, events)(msgs)
        self.assertIs(out, msgs)
        self.assertEqual(events[-1][1].get("reason"), "finish_reason=length")
        out2 = self._comp({"content": "   "}, events)(msgs)
        self.assertIs(out2, msgs)
        self.assertEqual(events[-1][1].get("reason"), "empty summary")

    def test_ledger_appended_and_inherited(self):
        msgs = _msgs_with_paths()
        out = self._comp({"content": "压缩摘要正文"})(msgs)
        self.assertIsNotNone(out)
        summary = [m for m in out if m.get("role") == "user"
                   and isinstance(m.get("content"), str)
                   and SUMMARY_MARKER in m["content"]][-1]["content"]
        self.assertIn("## 触碰过的文件", summary)
        self.assertIn("- dir/f0.txt", summary)
        # 继承：上一份摘要里的文件也留
        got = touched_files([], "## 摘要\nxx\n\n## 触碰过的文件\n- keep/a.py\n- dir/f9.txt\n## 别的")
        self.assertEqual(got, ["keep/a.py", "dir/f9.txt"])
        self.assertLessEqual(len(touched_files([], "## 触碰过的文件\n" + "\n".join(
            f"- f{i}" for i in range(50)))), 20)


class TestFoldLongLines(unittest.TestCase):
    def test_normal_long_line_and_blob(self):
        line = "abcde " * 1000                       # 5000 字符，带空白 → 不是 blob
        out = fold_long_lines(line)
        self.assertIn("单行过长省略", out)
        self.assertTrue(out.startswith(line[:1000]))
        self.assertTrue(out.endswith(line[-1000:]))
        blob = "QUFB" * 1000                         # 4000 字符无空白 → base64 样
        out2 = fold_long_lines(blob)
        self.assertIn("单行过长省略", out2)
        self.assertTrue(out2.startswith(blob[:512]))
        # 短行不动
        self.assertEqual(fold_long_lines("short\nlines"), "short\nlines")

    def test_render_folds_without_truncation(self):
        from cici.tools.output import render
        data = ("A" * 3000 + "\n").encode()
        out = render(tool="exec", call="cat one-line", data=data)
        self.assertIn("单行过长省略", out)
        self.assertLess(len(out), 3000)


if __name__ == "__main__":
    unittest.main()
