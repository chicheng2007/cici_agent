"""技能：解析、列举、取正文、坏文件不打断。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cici.skills import SkillBook, load_skill_file, load_skills


def write(dirpath: Path, name: str, text: str) -> Path:
    p = dirpath / name
    p.write_text(text, encoding="utf-8")
    return p


class TestParse(unittest.TestCase):
    def test_frontmatter(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            p = write(d, "a.md", "---\nname: rev\nwhen: 二进制\ntags: 逆向, elf\n---\n步骤一\n步骤二\n")
            s = load_skill_file(p)
        self.assertEqual(s.name, "rev")
        self.assertEqual(s.when, "二进制")
        self.assertEqual(s.tags, ["逆向", "elf"])
        self.assertIn("步骤一", s.body)

    def test_no_frontmatter_uses_filename(self):
        with tempfile.TemporaryDirectory() as td:
            p = write(Path(td), "plain.md", "就是一段说明\n")
            s = load_skill_file(p)
        self.assertEqual(s.name, "plain")
        self.assertEqual(s.when, "")
        self.assertEqual(s.body, "就是一段说明")

    def test_empty_body_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            p = write(Path(td), "empty.md", "---\nname: x\n---\n\n")
            self.assertIsNone(load_skill_file(p))

    def test_missing_file(self):
        self.assertIsNone(load_skill_file(Path("/definitely/not/here.md")))

    def test_chinese_comma_in_tags(self):
        with tempfile.TemporaryDirectory() as td:
            p = write(Path(td), "c.md", "---\nname: c\ntags: 取证，stego\n---\n正文\n")
            s = load_skill_file(p)
        self.assertEqual(s.tags, ["取证", "stego"])

    def test_body_is_capped(self):
        with tempfile.TemporaryDirectory() as td:
            big = "x" * 40000
            p = write(Path(td), "big.md", f"---\nname: big\n---\n{big}")
            s = load_skill_file(p)
        self.assertEqual(len(s.body), 32 * 1024)


class TestBook(unittest.TestCase):
    def book(self) -> SkillBook:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            write(d, "a.md", "---\nname: alpha\nwhen: 场景A\ntags: 一\n---\nA 的步骤\n")
            write(d, "b.md", "---\nname: beta\nwhen: 场景B\n---\nB 的步骤\n")
            write(d, "broken.md", "---\nname: bad\n---\n\n")   # 空正文，应被跳过
            return SkillBook(load_skills(d))

    def test_counts(self):
        b = self.book()
        self.assertEqual(len(b), 2)
        self.assertTrue(b)

    def test_listing_has_no_body(self):
        b = self.book()
        text = b.listing()
        self.assertIn("alpha", text)
        self.assertIn("场景A", text)
        self.assertNotIn("A 的步骤", text)      # 正文不给

    def test_get_returns_body(self):
        b = self.book()
        text = b.get("alpha")
        self.assertIn("# 技能：alpha", text)
        self.assertIn("场景A", text)
        self.assertIn("A 的步骤", text)

    def test_unknown_name_lists_available(self):
        b = self.book()
        text = b.get("nope")
        self.assertIn("没有这个技能", text)
        self.assertIn("alpha", text)

    def test_empty_book(self):
        b = SkillBook([])
        self.assertFalse(b)
        self.assertIn("没有可用的技能", b.listing())


class TestTools(unittest.TestCase):
    def test_tools_only_mounted_when_skills_present(self):
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            specs, _ = build(td)
            self.assertNotIn("use_skill", [s["function"]["name"] for s in specs])

            d = Path(td) / "skills"
            d.mkdir()
            write(d, "a.md", "---\nname: a\n---\n正文\n")
            specs2, dispatch = build(td, Path(td) / "art", skills=SkillBook(load_skills(d)))
            names = [s["function"]["name"] for s in specs2]
            self.assertIn("list_skills", names)
            self.assertIn("use_skill", names)
            self.assertIn("a", dispatch("list_skills", {}))
            self.assertIn("正文", dispatch("use_skill", {"name": "a"}))


if __name__ == "__main__":
    unittest.main()
