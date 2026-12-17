"""v0.5.6 深 fuzz 轮（第三轮）的回归：HTTP 边界、截断可见、并发。

来源：
  - scripts/fuzz_http.py 在 v0.5.6 上跑出 58 次逃逸（非 UTF-8 / 顶层 null / message null /
    IncompleteRead）——见 test_http_robustness.py
  - finish_reason=length 之前完全不可见（answer 是半句也没有痕迹）
  - 多个 Kernel 并行（多题同跑）不能互相踩
"""
import json
import tempfile
import threading
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call, load_state, verify_pairing


def make(script, **kw):
    events = []

    def dispatch(name, args):
        return args.get("text", "") if name == "echo" else f"ok:{name}"

    k = Kernel(llm=MockLLM(script), dispatch=dispatch, on_event=events.append,
               tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
               retry_base=0, **kw)
    return k, events


class TestFinishReason(unittest.TestCase):
    def test_length_is_recorded(self):
        """A：provider 截断（finish_reason=length）必须留痕。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k, events = make([{"role": "assistant", "content": "半句话",
                                   "_finish_reason": "length",
                                   "_usage": {"prompt_tokens": 10, "completion_tokens": 5}}])
                k.recorder = rec
                r = k.run(Task(instruction="x", budget=Budget(steps=2)))
            self.assertEqual(r.reason, "answer")
            self.assertTrue(any(e.kind == "llm_truncated" for e in events))
            rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertTrue(any(r["kind"] == "llm_truncated" for r in rows))

    def test_stop_is_silent(self):
        k, events = make([{"role": "assistant", "content": "完整回答",
                           "_finish_reason": "stop",
                           "_usage": {"prompt_tokens": 10, "completion_tokens": 5}}])
        k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertFalse(any(e.kind == "llm_truncated" for e in events))

    def test_llm_carries_finish_reason(self):
        """A2：OpenAILLM 要把 finish_reason 带出来。"""
        import gzip  # noqa: F401  (确保 http 测试的依赖顺序无关)
        from tests.core.test_http_robustness import serve
        llm, srv = serve("ok")
        try:
            msg = llm.chat([{"role": "user", "content": "hi"}], [])
            self.assertEqual(msg["_finish_reason"], "stop")
        finally:
            srv.shutdown()
            srv.server_close()


class TestConcurrentKernels(unittest.TestCase):
    def test_parallel_runs_do_not_interfere(self):
        """B：多题并行（4 个 Kernel 各跑 3 次）—— 历史、记录、判据互不污染。"""
        results = []
        errors = []

        def worker(idx):
            try:
                with tempfile.TemporaryDirectory() as d:
                    for n in range(3):
                        path = Path(d) / f"r{idx}-{n}.jsonl"
                        with Recorder(path) as rec:
                            k, _ = make([call("echo", {"text": f"t{idx}-{n}"}),
                                         answer(f"done-{idx}-{n}")])
                            k.recorder = rec
                            r = k.run(Task(instruction=f"题 {idx}-{n}",
                                           budget=Budget(steps=4),
                                           success=lambda tail: any("flag{" in str(m) for m in tail)))
                        if verify_pairing(r.messages) is not None:
                            errors.append(f"{idx}: 配对坏了")
                        results.append((idx, r.reason, len(r.messages)))
                        if load_state(path)["messages"] != r.messages:
                            errors.append(f"{idx}-{n}: 记录重建不一致")
            except Exception as e:      # noqa: BLE001 - 测试里要看到任何异常
                errors.append(f"{idx}: {type(e).__name__}: {e}")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 12)
        self.assertTrue(all(reason == "answer" for _, reason, _ in results))


if __name__ == "__main__":
    unittest.main()
