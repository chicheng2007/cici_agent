"""仓库技能：ctf/skills/ 下全部技能可加载、名称唯一、正文不超限。"""
from __future__ import annotations

import unittest
from pathlib import Path

from cici.skills import MAX_BODY, load_skills


TAG_VOCAB = {
    "misc", "crypto", "web", "pwn", "reverse", "forensics",
    "elf", "riscv", "xor", "rsa", "stego", "png", "zip", "trap",
    "rop", "heap", "sql", "ssrf", "disk", "memory", "network",
}


class TestRepoSkills(unittest.TestCase):
    def _skills(self):
        root = Path(__file__).resolve().parents[3] / "ctf" / "skills"
        return load_skills(root)

    def test_repo_skills_all_load(self):
        skills = self._skills()
        names = [s.name for s in skills]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(names), 9)
        self.assertLessEqual({"ctf-web", "ctf-forensics", "ctf-pwn"}, set(names))
        for s in skills:
            self.assertTrue(s.body.strip(), s.name)
            self.assertLessEqual(len(s.body.encode("utf-8")), MAX_BODY, s.name)

    def test_repo_skills_no_relative_md_links(self):
        for s in self._skills():
            self.assertNotRegex(s.body, r"\]\([^)]+\.md\)", f"{s.name} 含相对 .md 链接")

    def test_repo_skills_tags_controlled_vocab(self):
        for s in self._skills():
            self.assertTrue(s.tags, s.name)
            for tag in s.tags:
                self.assertRegex(tag, r"^[a-z0-9-]+$", f"{s.name}: {tag}")
                self.assertIn(tag, TAG_VOCAB, f"{s.name}: {tag}")

    def test_repo_skills_when_nonempty(self):
        for s in self._skills():
            self.assertTrue(s.when.strip(), s.name)
