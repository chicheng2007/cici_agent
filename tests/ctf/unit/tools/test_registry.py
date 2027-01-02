"""工具注册表：重名、spec 一致性、异常兜底、调用计数。

重构后 `tools/__init__.py` 只剩组装，真正的机制都在 Registry 里——
这层没测过就等于没验证。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cici.tools.registry import BuildContext, Registry


def ctx(tmp: Path) -> BuildContext:
    return BuildContext(
        workspace=tmp,
        artifacts_dir=tmp / "art",
        deny=(),
        dump=lambda label, body: f"{label}:{len(body)}",
        extras={},
    )


def spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


class TestRegistry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = Registry(ctx(Path(self.tmp.name)))

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_specs(self):
        self.reg.add("a", spec("a"), lambda _: "A")
        self.reg.add("b", spec("b"), lambda _: "B")
        self.assertEqual([s["function"]["name"] for s in self.reg.specs()], ["a", "b"])
        self.assertTrue(self.reg.has("a"))
        self.assertFalse(self.reg.has("zzz"))

    def test_duplicate_name_raises(self):
        self.reg.add("a", spec("a"), lambda _: "A")
        with self.assertRaises(ValueError):
            self.reg.add("a", spec("a"), lambda _: "again")

    def test_spec_name_must_match(self):
        with self.assertRaises(ValueError):
            self.reg.add("a", spec("b"), lambda _: "x")

    def test_dispatch_runs_handler(self):
        got: list[dict] = []

        def handler(args):
            got.append(args)
            return "ok"

        self.reg.add("a", spec("a"), handler)
        self.assertEqual(self.reg.dispatch("a", {"k": 1}), "ok")
        self.assertEqual(got, [{"k": 1}])

    def test_dispatch_unknown_returns_string(self):
        out = self.reg.dispatch("nope", {})
        self.assertIsInstance(out, str)
        self.assertIn("未知工具", out)

    def test_dispatch_tolerates_bad_args(self):
        self.reg.add("a", spec("a"), lambda args: str(type(args).__name__))
        # None / list 都当空字典
        self.assertIn("dict", self.reg.dispatch("a", None))
        self.assertIn("dict", self.reg.dispatch("a", ["x"]))  # type: ignore[arg-type]

    def test_handler_exception_is_contained(self):
        def boom(_args):
            raise RuntimeError("炸了")

        self.reg.add("b", spec("b"), boom)
        out = self.reg.dispatch("b", {})
        self.assertIsInstance(out, str)
        self.assertIn("工具内部错误", out)
        self.assertIn("RuntimeError", out)

    def test_calls_counter(self):
        self.reg.add("a", spec("a"), lambda _: "x")
        self.reg.dispatch("a", {})
        self.reg.dispatch("a", {})
        self.reg.dispatch("nope", {})
        self.assertEqual(self.reg.calls.get("a"), 2)
        self.assertIsNone(self.reg.calls.get("nope"))   # 未知工具不计数


class TestBuildAssembly(unittest.TestCase):
    """组装：哪些工具开、哪些不开。"""

    def test_base_tools_always(self):
        """不带 tools 参数时只挂 exec（对齐 Pi 的 bash）。"""
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            specs, dispatch = build(td)
            names = [s["function"]["name"] for s in specs]
        self.assertEqual(names, ["exec"])
        self.assertTrue(callable(getattr(dispatch, "cleanup", None)))

    def test_optional_tools_by_flag(self):
        """可选工具按 tools=[...] 启（按题型启用）；没写就不挂。"""
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            s1, _ = build(td, tools=["py"])
            n1 = [s["function"]["name"] for s in s1]
            self.assertIn("py", n1)
            self.assertNotIn("elf_evidence", n1)

            s2, _ = build(td, tools=["elf_evidence"])
            n2 = [s["function"]["name"] for s in s2]
            self.assertIn("elf_evidence", n2)
            self.assertNotIn("py", n2)

            s3, _ = build(td, tools=[])
            self.assertEqual([s["function"]["name"] for s in s3], ["exec"])

    def test_default_only_exec_and_files_optional(self):
        """默认只挂 exec；tools=["files"] 才挂 read_file/write_file/list_dir。"""
        from cici.tools import OPTIONAL_TOOLS, build
        self.assertIn("files", OPTIONAL_TOOLS)
        with tempfile.TemporaryDirectory() as td:
            default_specs, default_dispatch = build(td)
            self.assertEqual(
                [s["function"]["name"] for s in default_specs], ["exec"])
            self.assertIn("未知工具", default_dispatch("read_file", {"path": "x"}))

            for flag in ("files", "read_file", "write_file", "list_dir"):
                file_specs, _ = build(td, tools=[flag])
                self.assertEqual(
                    {s["function"]["name"] for s in file_specs},
                    {"exec", "read_file", "write_file", "edit_file", "list_dir"},
                    flag,
                )

    def test_hints_only_when_given(self):
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            s1, _ = build(td)
            self.assertNotIn("get_hint", [x["function"]["name"] for x in s1])

            s2, d2 = build(td, Path(td) / "art", hints={"cipher": "XOR"})
            self.assertIn("get_hint", [x["function"]["name"] for x in s2])
            self.assertIn("XOR", d2("get_hint", {"scope": "cipher"}))

    def test_skills_only_when_given(self):
        from cici.skills import SkillBook, Skill
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            book = SkillBook([Skill(name="alpha", when="场景", body="步骤")])
            specs, dispatch = build(td, Path(td) / "art", skills=book)
            names = [x["function"]["name"] for x in specs]
            self.assertIn("skill", names)
            self.assertIn("alpha", dispatch("skill", {}))
            self.assertIn("步骤", dispatch("skill", {"name": "alpha"}))

    def test_empty_book_does_not_mount(self):
        from cici.skills import SkillBook
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            specs, _ = build(td, Path(td) / "art", skills=SkillBook([]))
            self.assertNotIn("skill", [x["function"]["name"] for x in specs])

    def test_artifact_seq_continues_across_builds(self):
        """同一目录再 build 一次，artifact 序号接着往下，不覆盖旧的。"""
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            art = ws / "art"
            art.mkdir()
            (art / "0007-old.txt").write_text("x")      # 假装上次跑到 7

            _, d = build(ws, art)
            # 超长输出才会落 artifact
            d("exec", {"command": "seq 1 200000"})
            names = sorted(p.name for p in art.iterdir())
        self.assertIn("0008-", "".join(names), f"应从 8 续号，实际 {names}")


if __name__ == "__main__":
    unittest.main()
