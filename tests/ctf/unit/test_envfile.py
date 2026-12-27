"""ctf/cici/envfile.py：.env 行替换/追加/原子写/读取。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cici import envfile


class TestEnvfile(unittest.TestCase):
    def test_set_var_replace_append_and_preserve_comments_order(self):
        text = "# head\nDEEPSEEK_API_KEY=sk-old\n\n# mid\nCICI_MODEL=deepseek-flash\n"
        out = envfile.set_var(text, "DEEPSEEK_API_KEY", "sk-new")
        self.assertEqual(
            out,
            "# head\nDEEPSEEK_API_KEY=sk-new\n\n# mid\nCICI_MODEL=deepseek-flash\n")
        out = envfile.set_var(out, "CICI_BASE_URL", "https://x/v1\r\n")
        self.assertEqual(
            out,
            "# head\nDEEPSEEK_API_KEY=sk-new\n\n# mid\nCICI_MODEL=deepseek-flash\n"
            "CICI_BASE_URL=https://x/v1\n")
        lines = out.splitlines()
        self.assertEqual(lines[0], "# head")
        self.assertEqual(lines[3], "# mid")
        self.assertLess(lines.index("CICI_MODEL=deepseek-flash"),
                        lines.index("CICI_BASE_URL=https://x/v1"))

    def test_write_var_atomic_and_read_configured(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".env"
            envfile.write_var("DEEPSEEK_API_KEY", "sk-abc", p)
            envfile.write_var("CICI_MODEL", "deepseek-flash", p)
            self.assertEqual(envfile.read_configured(p), {
                "DEEPSEEK_API_KEY": "sk-abc", "CICI_MODEL": "deepseek-flash"})
            self.assertIn("# ctf/.env", p.read_text(encoding="utf-8"))
            self.assertEqual(list(Path(td).glob("*.tmp")), [])

    def test_default_path_uses_root_and_missing_returns_empty(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(envfile, "ROOT", root):
                self.assertEqual(envfile.read_configured(), {})
                p = envfile.write_var("CICI_MODEL", "m1")
                self.assertEqual(p, root / ".env")
                self.assertEqual(envfile.read_configured()["CICI_MODEL"], "m1")
                self.assertEqual(envfile.parse("A=1\n# c\nB=2\n"), {"A": "1", "B": "2"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
