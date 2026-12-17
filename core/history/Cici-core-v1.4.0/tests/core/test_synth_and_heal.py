"""v0.4.2 代码审核（F1–F4）的回归测试：这三条恰好是上一轮 fix 的盲区形状。"""
import json
import unittest

from cici import Budget, Kernel, MockLLM, Task, answer
from cici.core.kernel import heal_orphan_tool_calls, verify_pairing

TOOLS = [{"type": "function", "function": {"name": "echo", "parameters": {}}}]


def disp(name, args):
    return args.get("text", "")


def kernel_with(script, **kw):
    return Kernel(MockLLM(script), disp, tools=TOOLS, retry_base=0, **kw)


def tool_arg_strings(msgs):
    out = []
    for m in msgs:
        for c in m.get("tool_calls") or []:
            out.append((c["id"], c["function"]["arguments"]))
    return out


class TestSyntheticIdDurability(unittest.TestCase):
    def test_ids_unique_across_runs(self):
        """F1：不同 run（等价于不同进程）的合成 id 不能撞。"""
        msg = {"role": "assistant", "content": '{"name": "echo", "arguments": {"text": "a"}}'}
        r1 = kernel_with([dict(msg), answer("d")]).run(Task(instruction="x"))
        r2 = kernel_with([dict(msg), answer("d")]).run(Task(instruction="x"))
        ids1 = [i for i, _ in tool_arg_strings(r1.messages)]
        ids2 = [i for i, _ in tool_arg_strings(r2.messages)]
        self.assertTrue(ids1 and ids2)
        self.assertFalse(set(ids1) & set(ids2), f"撞名: {ids1} / {ids2}")

    def test_ids_unique_after_resume(self):
        """F1：resume 进新的 Kernel 实例，也不能复用旧 id。"""
        import tempfile
        from pathlib import Path

        from cici import Recorder

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k1 = kernel_with([{"role": "assistant",
                                   "content": '{"name": "echo", "arguments": {"text": "a"}}'}])
                k1.recorder = rec
                r1 = k1.run(Task(instruction="题", budget=Budget(steps=1)))

            k2 = kernel_with([{"role": "assistant",
                               "content": '{"name": "echo", "arguments": {"text": "b"}}'},
                              answer("d")])
            r2 = k2.resume(path)
            k2.close()

        ids1 = [i for i, _ in tool_arg_strings(r1.messages)]
        # r2 的历史包含 r1 的部分，只看本次新增（resume 之后追加的那段）
        new_ids = [i for i, _ in tool_arg_strings(r2.messages[len(r1.messages):])]
        self.assertTrue(new_ids)
        self.assertFalse(set(ids1) & set(new_ids), f"撞名: {ids1} / {new_ids}")
        self.assertIsNone(verify_pairing(r2.messages))


class TestSyntheticArgsShape(unittest.TestCase):
    def test_text_call_tag_arguments_is_inner_json(self):
        """F2：`<tool_call>` 的 raw 是外层 envelope，回填必须是内层 arguments。"""
        content = '<tool_call>{"name": "echo", "arguments": {"text": "hi"}}</tool_call>'
        r = kernel_with([{"role": "assistant", "content": content}, answer("d")]).run(
            Task(instruction="x"))
        pairs = tool_arg_strings(r.messages)
        self.assertEqual(len(pairs), 1)
        parsed = json.loads(pairs[0][1])
        self.assertEqual(parsed, {"text": "hi"})
        self.assertNotIn("name", parsed)

    def test_action_line_arguments_has_no_leading_ws(self):
        """F2：Action 路径的 raw 带前导换行，回填要去掉。"""
        content = 'Action: echo\n{"text": "hi"}'
        r = kernel_with([{"role": "assistant", "content": content}, answer("d")]).run(
            Task(instruction="x"))
        pairs = tool_arg_strings(r.messages)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0][1], json.dumps({"text": "hi"}, ensure_ascii=False))

    def test_plain_json_path_unchanged(self):
        content = '{"name": "echo", "arguments": {"text": "hi"}}'
        r = kernel_with([{"role": "assistant", "content": content}, answer("d")]).run(
            Task(instruction="x"))
        parsed = json.loads(tool_arg_strings(r.messages)[0][1])
        self.assertEqual(parsed, {"text": "hi"})


class TestHealOrder(unittest.TestCase):
    def test_same_assistant_multiorphan_order(self):
        """F3：一个 assistant 多个孤儿，补出来的顺序必须与 tool_calls 一致。"""
        msgs = [
            {"role": "system", "content": "s"},
            {"role": "assistant", "tool_calls": [
                {"id": f"c{i}", "type": "function",
                 "function": {"name": "x", "arguments": "{}"}} for i in range(3)]},
        ]
        added = heal_orphan_tool_calls(msgs)
        ids = [m["tool_call_id"] for m in msgs if m.get("role") == "tool"]
        self.assertEqual(len(added), 3)
        self.assertEqual(ids, ["c0", "c1", "c2"])
        self.assertIsNone(verify_pairing(msgs))

    def test_multiple_assistants_order(self):
        msgs = [
            {"role": "system", "content": "s"},
            {"role": "assistant", "tool_calls": [
                {"id": "a1", "type": "function", "function": {"name": "x", "arguments": "{}"}},
                {"id": "a2", "type": "function", "function": {"name": "x", "arguments": "{}"}}]},
            {"role": "assistant", "tool_calls": [
                {"id": "b1", "type": "function", "function": {"name": "x", "arguments": "{}"}}]},
        ]
        heal_orphan_tool_calls(msgs)
        ids = [m["tool_call_id"] for m in msgs if m.get("role") == "tool"]
        self.assertEqual(ids, ["a1", "a2", "b1"])
        self.assertIsNone(verify_pairing(msgs))


class TestConstructorGuards(unittest.TestCase):
    def test_negative_stagnation_window(self):
        """F4：负数不应该在构造时抛 ValueError。"""
        k = kernel_with([answer("好")], stagnation_window=-1)
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
