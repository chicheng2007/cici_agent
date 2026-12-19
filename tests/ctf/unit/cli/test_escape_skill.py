"""escape_skill：配置解析与 compose_escape 拼接/限额。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cici.cli import config, runner
from cici.skills import SkillBook, load_skills


def _write_skill(d: Path, name: str, body: str) -> None:
    (d / f"{name}.md").write_text(
        f"---\nname: {name}\nwhen: 测试\ntags: t\n---\n{body}\n", encoding="utf-8")


class TestConfigEscapeSkill(unittest.TestCase):
    def test_parse_and_default(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "t1"
            d.mkdir()
            (d / "challenge.yaml").write_text(
                "name: t1\nexpect: flag{x}\nescape_skill: packed-riscv-re\n",
                encoding="utf-8")
            ch = config.load(d)
            self.assertEqual(ch.escape_skill, "packed-riscv-re")
            (d / "challenge.yaml").write_text("name: t2\nexpect: flag{x}\n", encoding="utf-8")
            ch2 = config.load(d)
            self.assertEqual(ch2.escape_skill, "")


class TestComposeEscape(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        _write_skill(self.dir, "small", "步骤一\n步骤二")
        _write_skill(self.dir, "big", "A" * 3000)
        self.book = SkillBook(load_skills(self.dir))

    def tearDown(self):
        self._tmp.cleanup()

    def test_hint_plus_skill(self):
        out = runner.compose_escape("先换工具", "small", self.book)
        self.assertIn("先换工具", out)
        self.assertIn("【技能：small】", out)
        self.assertIn("步骤一\n步骤二", out)

    def test_empty_hint_still_composes(self):
        out = runner.compose_escape("", "small", self.book)
        self.assertTrue(out.startswith("【技能：small】\n"))
        self.assertIn("步骤一", out)
        self.assertNotIn("\n\n【技能", out)

    def test_missing_skill_raises(self):
        with self.assertRaises(runner.RunnerError) as cm:
            runner.compose_escape("h", "nope", self.book)
        self.assertIn("不存在", str(cm.exception))
        self.assertIn("small", str(cm.exception))

    def test_too_big_skill_raises(self):
        with self.assertRaises(runner.RunnerError) as cm:
            runner.compose_escape("h", "big", self.book)
        msg = str(cm.exception)
        self.assertIn("2048", msg)
        self.assertIn("3000B", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
