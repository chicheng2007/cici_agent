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


class TestMultiDirAndReload(unittest.TestCase):
    def test_load_skills_multi_dir_user_overrides_builtin(self):
        from cici.skills import load_all_skills
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            builtin, user = base / "builtin", base / "user"
            builtin.mkdir(); user.mkdir()
            write(builtin, "alpha.md", "---\nname: alpha\n---\n内置 alpha\n")
            write(builtin, "shared.md", "---\nname: shared\n---\n内置版本\n")
            write(user, "shared.md", "---\nname: shared\n---\n用户版本\n")
            write(user, "beta.md", "---\nname: beta\n---\n用户 beta\n")
            skills = load_skills([builtin, user])
            by = {s.name: s for s in skills}
            names2 = [s.name for s in load_all_skills([builtin, user])]
        self.assertEqual([s.name for s in skills], ["alpha", "beta", "shared"])
        self.assertIn("内置 alpha", by["alpha"].body)
        self.assertIn("用户版本", by["shared"].body)
        self.assertNotIn("内置版本", by["shared"].body)
        self.assertIn("用户 beta", by["beta"].body)
        self.assertEqual(names2, ["alpha", "beta", "shared"])

    def test_skill_book_reload_sees_new_skill_and_tolerates_bad(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            builtin, user = base / "builtin", base / "user"
            builtin.mkdir(); user.mkdir()
            write(builtin, "a.md", "---\nname: a\n---\nA\n")
            dirs = [builtin, user]
            book = SkillBook(load_skills(dirs), dirs=dirs)
            self.assertNotIn("fresh", book.listing())
            write(user, "fresh.md", "---\nname: fresh\nwhen: 新场景\n---\n新步骤\n")
            book.reload()
            self.assertIn("fresh", book.listing())
            self.assertIn("新步骤", book.get("fresh"))
            write(user, "broken.md", "---\nname: bad\n---\n\n")
            book.reload()
            self.assertNotIn("bad", book.listing())

    def test_skill_tool_hot_reloads_each_call(self):
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            builtin, user = base / "builtin", base / "user"
            builtin.mkdir(); user.mkdir()
            write(builtin, "a.md", "---\nname: a\n---\nA\n")
            dirs = [builtin, user]
            book = SkillBook(load_skills(dirs), dirs=dirs)
            specs, dispatch = build(base, base / "art", skills=book)
            self.assertIn("skill", [s["function"]["name"] for s in specs])
            self.assertNotIn("later", dispatch("skill", {}))
            write(user, "later.md", "---\nname: later\n---\n后写的步骤\n")
            self.assertIn("later", dispatch("skill", {}))
            self.assertIn("后写的步骤", dispatch("skill", {"name": "later"}))

    def test_user_skills_dir_env_override(self):
        import os
        from unittest import mock
        from cici.cli import runner
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"CICI_USER_SKILLS": td}):
                self.assertEqual(runner.user_skills_dir(), Path(td))
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CICI_USER_SKILLS", None)
                self.assertEqual(runner.user_skills_dir(),
                                 Path.home() / ".cici" / "skills")


class TestTools(unittest.TestCase):
    def test_tools_only_mounted_when_skills_present(self):
        from cici.tools import build
        with tempfile.TemporaryDirectory() as td:
            specs, _ = build(td)
            self.assertNotIn("skill", [s["function"]["name"] for s in specs])

            d = Path(td) / "skills"
            d.mkdir()
            write(d, "a.md", "---\nname: a\n---\n正文\n")
            specs2, dispatch = build(td, Path(td) / "art", skills=SkillBook(load_skills(d)))
            names = [s["function"]["name"] for s in specs2]
            self.assertIn("skill", names)
            self.assertIn("a", dispatch("skill", {}))
            self.assertIn("正文", dispatch("skill", {"name": "a"}))


if __name__ == "__main__":
    unittest.main()
