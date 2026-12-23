"""文档防回归：版本号 / 过时标记 / docs 索引计数与实际文件一致。"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

from cici import __version__ as cici_version

ROOT = Path(__file__).resolve().parents[3]


class TestRepoDocs(unittest.TestCase):
    def test_root_readme_ctf_version_matches_cici_version(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        row = next((line for line in readme.splitlines()
                    if line.startswith("| `ctf/`")), "")
        self.assertIn(f"**v{cici_version}**", row,
                      f"根 README 的 ctf 版本应与 cici.__version__={cici_version} 一致")

    def test_ctf_readme_not_stuck_at_old_version(self):
        text = (ROOT / "ctf" / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("当前版本 v0.10.0", text)
        self.assertIn(f"v{cici_version}", text)

    def test_kernel_md_uses_current_test_paths(self):
        text = (ROOT / "docs" / "ctf" / "KERNEL.md").read_text(encoding="utf-8")
        self.assertNotIn("tests/core/", text)
        self.assertNotIn("89 用例", text)
        self.assertIn("tests/ctf/unit/core/", text)

    def test_docs_readme_observation_and_review_counts_match_files(self):
        text = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
        ctf_docs = ROOT / "docs" / "ctf"
        actual_obs = sum(1 for p in (ctf_docs / "observations").rglob("*") if p.is_file())
        actual_rev = sum(1 for p in (ctf_docs / "reviews").rglob("*") if p.is_file())
        m_obs = re.search(r"`observations/`.*?(\d+)\s*篇", text)
        m_rev = re.search(r"`reviews/`.*?(\d+)\s*份", text)
        self.assertIsNotNone(m_obs)
        self.assertIsNotNone(m_rev)
        self.assertEqual(int(m_obs.group(1)), actual_obs)
        self.assertEqual(int(m_rev.group(1)), actual_rev)


if __name__ == "__main__":
    unittest.main(verbosity=2)
