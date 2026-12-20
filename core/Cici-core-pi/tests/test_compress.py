"""内置压缩策略（`cici/compress.py`）：头部 + 最近 K 单元 + 末尾摘要。

断言的重点不是「摘要写得好」，而是**它输出的历史必须能被内核护栏接受**：
  - `check_rewrite` 通过（只删整单元 + 末尾追加一条全新 system）
  - `keep_last_units` 位置对齐（最近 K 个原样、且真的是最近那 K 个）
  - 压缩后 `verify_pairing` 为 None
  - 摘要失败 / 空内容 → 退化为「只删不追加」，仍然合法
"""
import unittest
from pathlib import Path
import tempfile

from cici import Budget, Compressor, Kernel, MockLLM, Recorder, Task, answer, call, load_state
from cici.compress import summary_header
from cici.core.invariants import check_rewrite, units_of, verify_pairing


def history(units=20, big=False):
    msgs = [{"role": "system", "content": "你是 CTF agent"},
            {"role": "user", "content": "找出 flag"}]
    for i in range(units):
        cid = f"c{i}"
        msgs.append({"role": "assistant", "content": None,
                     "tool_calls": [{"id": cid, "type": "function",
                                     "function": {"name": "exec", "arguments": "{}"}}]})
        body = f"结果 {i}" + ("x" * 5000 if big else "")
        msgs.append({"role": "tool", "tool_call_id": cid, "name": "exec", "content": body})
    return msgs


def summary_llm(text="已确认 /flag 可读，前缀是 flag{a", times=50, usage=True):
    """摘要模型脚本：多次压缩会反复调用，脚本要够长。"""
    script = [{"role": "assistant", "content": text} for _ in range(times)]
    return MockLLM(script, usage={"prompt_tokens": 900, "completion_tokens": 100}
                   if usage else None)


class TestShape(unittest.TestCase):
    def test_short_history_is_noop(self):
        comp = Compressor(summary_llm(), trigger_units=12)
        msgs = history(3)
        self.assertIs(comp(msgs), msgs)

    def test_trigger_keeps_head_and_tail(self):
        comp = Compressor(summary_llm(), keep_last_units=3, trigger_units=8)
        old = history(20)
        new = comp(old)
        old_units, new_units = units_of(old), units_of(new)
        self.assertEqual(new_units[:2], old_units[:2])              # 头部原样
        self.assertEqual(len(new_units), 2 + 3 + 1)                 # 头 + 尾 + 摘要
        self.assertEqual(new_units[2:5], old_units[-3:])            # 保留的正是最近 3 个
        summary = str(new_units[-1][0].get("content"))
        self.assertTrue(summary.startswith("[前情摘要 1] "))
        self.assertIn("flag{a", summary)

    def test_passes_rewrite_guard(self):
        comp = Compressor(summary_llm(), keep_last_units=3, trigger_units=8)
        old = history(20)
        new = comp(old)
        ok, how = check_rewrite(old, new, keep_last_units=3)
        self.assertTrue(ok, how)
        self.assertEqual(how, "prune+append")
        self.assertIsNone(verify_pairing(new))

    def test_no_tail_configured(self):
        comp = Compressor(summary_llm(), keep_last_units=0, trigger_units=4)
        old = history(10)
        new = comp(old)
        ok, how = check_rewrite(old, new, keep_last_units=0)
        self.assertTrue(ok, how)


class TestDegrade(unittest.TestCase):
    def test_summary_failure_is_prune_only(self):
        class Boom:
            model = "boom"

            def chat(self, messages, tools):
                from cici.core.llm import LLMError
                raise LLMError("HTTP 500")

        comp = Compressor(Boom(), keep_last_units=2, trigger_units=6)
        old = history(12)
        new = comp(old)
        ok, how = check_rewrite(old, new, keep_last_units=2)
        self.assertTrue(ok, how)
        self.assertEqual(how, "prune")                    # 没追加摘要
        self.assertIsNone(verify_pairing(new))

    def test_empty_summary_is_prune_only(self):
        comp = Compressor(summary_llm(text="   "), keep_last_units=2, trigger_units=6)
        old = history(12)
        new = comp(old)
        ok, how = check_rewrite(old, new, keep_last_units=2)
        self.assertTrue(ok, how)
        self.assertEqual(how, "prune")

    def test_usage_reported(self):
        seen = []
        comp = Compressor(summary_llm(), keep_last_units=2, trigger_units=6,
                          on_usage=lambda src, u: seen.append((src, u)))
        comp(history(12))
        self.assertEqual(seen[0][0], "compress")
        self.assertEqual(seen[0][1]["prompt_tokens"], 900)

    def test_summary_is_truncated(self):
        comp = Compressor(summary_llm(text="长" * 10000), keep_last_units=2,
                          trigger_units=6, max_summary_chars=200)
        new = comp(history(12))
        summary = new[-1]["content"]
        self.assertLessEqual(len(summary), len(summary_header(1)) + 200)


class TestKernelIntegration(unittest.TestCase):
    def test_long_run_compacts_and_records(self):
        """真内核跑 30 步：压缩触发、上下文收敛、摘要留在历史里、记录可重建。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            script = [call("exec", {"n": i}) for i in range(30)] + [answer("flag{done}")]
            comp = Compressor(summary_llm(), keep_last_units=3, trigger_units=8)
            with Recorder(path) as rec:
                k = Kernel(MockLLM(script), lambda n, a: f"输出 {a.get('n')}",
                           recorder=rec, retry_base=0)
                comp.attach(k)
                r = k.run(Task(instruction="找 flag", budget=Budget(steps=35, price_in=1.0, price_out=4.0),
                               success=lambda tail: any("flag{" in str(m.get("content"))
                                                        for m in tail)))
            self.assertEqual(r.reason, "success")
            self.assertLess(len(r.messages), 40)          # 没有一路涨到 60+ 条
            self.assertTrue(any(m.get("role") == "system" and "前情摘要" in str(m.get("content"))
                                for m in r.messages), "摘要没进历史")
            self.assertGreater(r.cost, 0)                  # 摘要的钱进了预算
            self.assertEqual(load_state(path)["messages"], r.messages)

    def test_repeated_calls_stay_legal(self):
        """第二次压缩时新摘要必须与上一版不同（头部带轮次），否则会被判成复制旧单元。"""
        comp = Compressor(summary_llm(), keep_last_units=2, trigger_units=4)
        old = history(20)
        new = comp(old)
        again = comp(new)
        ok, how = check_rewrite(new, again, keep_last_units=2)
        self.assertTrue(ok, how)
        self.assertIsNone(verify_pairing(again))
        self.assertTrue(str(again[-1].get("content")).startswith("[前情摘要 2] "))

    def test_big_tool_output_does_not_blow_prompt(self):
        comp = Compressor(summary_llm(), keep_last_units=2, trigger_units=6)
        old = history(10, big=True)
        new = comp(old)
        self.assertIsNone(verify_pairing(new))
        self.assertLessEqual(sum(len(str(m.get("content"))) for m in new), 100000)


if __name__ == "__main__":
    unittest.main()
