"""仓库技能：ctf/skills/ 下全部技能可加载、名称唯一、正文不超限。"""
from __future__ import annotations

import unittest
from pathlib import Path

from cici.skills import MAX_BODY, load_skills


class TestRepoSkills(unittest.TestCase):
    def test_repo_skills_all_load(self):
        root = Path(__file__).resolve().parents[3] / "ctf" / "skills"
        skills = load_skills(root)
        names = [s.name for s in skills]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(names), 9)
        self.assertLessEqual({"ctf-web", "ctf-forensics", "ctf-pwn"}, set(names))
        for s in skills:
            self.assertTrue(s.body.strip(), s.name)
            self.assertLessEqual(len(s.body.encode("utf-8")), MAX_BODY, s.name)
