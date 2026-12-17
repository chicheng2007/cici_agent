"""工具注册表（`cici/tools/tool.py`）：注册、启停、schema、分派、审批。

`build()` 的行为必须原样不变——这条用现有的 50 条工具测试兜底；
这里补的是「可插拔」那一面的契约。
"""
import json
import tempfile
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Task, answer, call
from cici.tools import Registry, Tool, build, make_registry


def make_ws():
    d = Path(tempfile.mkdtemp())
    (d / "ok.txt").write_text("hello\n", encoding="utf-8")
    return d


class TestRegistry(unittest.TestCase):
    def test_register_and_specs(self):
        reg = Registry()
        reg.register(Tool("look", "看一眼", {"type": "object", "properties": {}},
                          run=lambda a: "看到了"))
        self.assertIn("look", reg.names)
        self.assertEqual([s["function"]["name"] for s in reg.specs()], ["look"])
        spec = reg.specs()[0]
        self.assertEqual(spec["type"], "function")
        self.assertEqual(spec["function"]["description"], "看一眼")

    def test_duplicate_requires_replace(self):
        reg = Registry([Tool("a", "x", run=lambda a: "1")])
        with self.assertRaises(ValueError):
            reg.register(Tool("a", "y", run=lambda a: "2"))
        reg.register(Tool("a", "y", run=lambda a: "2"), replace=True)
        self.assertEqual(reg.dispatch("a", {}), "2")

    def test_disable_hides_from_specs_and_blocks(self):
        reg = Registry([Tool("a", "x", run=lambda a: "ok")])
        reg.enable("a", False)
        self.assertEqual(reg.specs(), [])
        # 显式要全量时仍在
        self.assertEqual(len(reg.specs(enabled_only=False)), 1)
        self.assertIn("未知工具", reg.dispatch("a", {}))

    def test_non_str_result_is_jsonified(self):
        reg = Registry([Tool("d", "x", run=lambda a: {"k": 1})])
        self.assertEqual(json.loads(reg.dispatch("d", {})), {"k": 1})

    def test_exception_is_fed_back(self):
        def boom(args):
            raise RuntimeError("炸了")
        reg = Registry([Tool("b", "x", run=boom)])
        out = reg.dispatch("b", {})
        self.assertIn("工具执行失败", out)
        self.assertIn("RuntimeError", out)

    def test_bad_args_rejected(self):
        reg = Registry([Tool("a", "x", run=lambda a: "ok")])
        self.assertIn("参数必须是 JSON 对象", reg.dispatch("a", "不是对象"))

    def test_approval_reject(self):
        seen = []
        reg = Registry([Tool("rm", "删", run=lambda a: "删了", requires_approval=True)],
                       approval=lambda tool, args: seen.append(tool.name) or False)
        out = reg.dispatch("rm", {})
        self.assertIn("拒绝执行", out)
        self.assertEqual(seen, ["rm"])

    def test_approval_accept(self):
        reg = Registry([Tool("rm", "删", run=lambda a: "删了", requires_approval=True)],
                       approval=lambda tool, args: True)
        self.assertEqual(reg.dispatch("rm", {}), "删了")

    def test_approval_exception_counts_as_reject(self):
        def boom(tool, args):
            raise RuntimeError("前端挂了")
        reg = Registry([Tool("rm", "删", run=lambda a: "删了", requires_approval=True)],
                       approval=boom)
        self.assertIn("拒绝执行", reg.dispatch("rm", {}))

    def test_no_approval_callback_means_allow(self):
        reg = Registry([Tool("rm", "删", run=lambda a: "删了", requires_approval=True)])
        self.assertEqual(reg.dispatch("rm", {}), "删了")


class TestBuildUnchanged(unittest.TestCase):
    def test_build_still_four_tools(self):
        ws = make_ws()
        specs, dispatch = build(ws)
        self.assertEqual([s["function"]["name"] for s in specs],
                         ["exec", "read_file", "write_file", "list_dir"])
        self.assertIn("hello", dispatch("read_file", {"path": "ok.txt"}))
        self.assertIn("ok.txt", dispatch("list_dir", {"path": "."}))

    def test_make_registry_optional_approval(self):
        ws = make_ws()
        asked = []
        reg = make_registry(ws, approval=lambda tool, args: asked.append(tool.name) or True)
        self.assertIn("参数必须是 JSON 对象", reg.dispatch("exec", "bad"))
        reg.dispatch("exec", {"command": "true"})
        self.assertEqual(asked, ["exec"])       # build() 不审批，make_registry 才审批


class TestKernelIntegration(unittest.TestCase):
    def test_kernel_with_registry(self):
        ws = make_ws()
        reg = make_registry(ws)
        reg.register(Tool("flag", "报答案", {"type": "object", "properties": {}},
                          run=lambda a: "flag{from_custom_tool}"))
        seen = []
        k = Kernel(MockLLM([call("flag", {}), answer("拿到")]), reg.dispatch,
                   tools=reg.specs(), retry_base=0)
        k.on_event = seen.append
        r = k.run(Task(instruction="x", budget=Budget(steps=4)))
        self.assertEqual(r.reason, "answer")
        tool_msgs = [m for m in r.messages if m.get("role") == "tool"]
        self.assertIn("flag{from_custom_tool}", str(tool_msgs[0]["content"]))


if __name__ == "__main__":
    unittest.main()
