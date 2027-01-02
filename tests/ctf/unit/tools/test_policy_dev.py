"""开发者模式（tools/policy.py）：env 白名单、files 边界/拒绝名单全部放开。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cici.tools import files, policy
from cici.tools.output import clean_env


class TestDevPolicy(unittest.TestCase):
    def setUp(self):
        policy.set_dev(False)
        self.addCleanup(policy.set_dev, False)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir()
        (self.base / "x.txt").write_text("OUTSIDE\n", encoding="utf-8")
        (self.ws / ".env").write_text("DEEPSEEK_API_KEY=sk-secret\n", encoding="utf-8")

    def test_clean_env_passthrough_only_in_dev(self):
        # v0.58.0（#31 P0）：dev 放行全部变量，但密钥类名字（API_KEY / TOKEN / …）仍剔除，
        # 需要的话用 CICI_ENV_EXTRA 显式放行。
        env = {"PATH": "/bin", "DEEPSEEK_API_KEY": "k", "CICI_API_KEY": "x", "CICI_MODEL": "m"}
        policy.set_dev(False)
        self.assertEqual(clean_env(env), {"PATH": "/bin"})
        policy.set_dev(True)
        self.assertEqual(clean_env(env), {"PATH": "/bin", "CICI_MODEL": "m"})
        self.assertEqual(clean_env({**env, "CICI_ENV_EXTRA": "DEEPSEEK_API_KEY"}),
                         {"PATH": "/bin", "CICI_MODEL": "m", "DEEPSEEK_API_KEY": "k"})
        policy.set_dev(False)
        self.assertEqual(clean_env(env), {"PATH": "/bin"})

    def test_resolve_allows_parent_and_absolute_in_dev(self):
        with self.assertRaises(files.PathError):
            files.resolve(self.ws, "../x.txt")
        policy.set_dev(True)
        p = files.resolve(self.ws, "../x.txt")
        self.assertEqual(p, (self.base / "x.txt").resolve())
        self.assertEqual(files.resolve(self.ws, str(self.base / "x.txt")),
                         (self.base / "x.txt").resolve())

    def test_resolve_allows_denied_env_in_dev(self):
        with self.assertRaises(files.PathError):
            files.resolve(self.ws, ".env")
        policy.set_dev(True)
        self.assertEqual(files.resolve(self.ws, ".env"), (self.ws / ".env").resolve())

    def test_write_file_outside_workspace_absolute_in_dev(self):
        policy.set_dev(True)
        out = self.base / "sub" / "w.txt"
        msg = files.write_file(str(out), "hello", workspace=self.ws)
        self.assertIn("已写入", msg)
        self.assertIn(str(out.resolve()), msg)
        self.assertEqual(out.read_text(encoding="utf-8"), "hello")

    def test_read_file_outside_workspace_in_dev(self):
        policy.set_dev(True)
        out = files.read_file(str(self.base / "x.txt"), workspace=self.ws)
        self.assertIn("OUTSIDE", out)

    def test_dev_off_restores_restrictions(self):
        policy.set_dev(True)
        self.assertEqual(files.resolve(self.ws, "../x.txt"), (self.base / "x.txt").resolve())
        policy.set_dev(False)
        with self.assertRaises(files.PathError):
            files.resolve(self.ws, "../x.txt")
        with self.assertRaises(files.PathError):
            files.resolve(self.ws, ".env")
        with self.assertRaises(files.PathError):
            files.write_file(str(self.base / "z.txt"), "x", workspace=self.ws)
        with self.assertRaises(files.PathError):
            files.read_file(str(self.base / "x.txt"), workspace=self.ws)
        self.assertFalse((self.base / "z.txt").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
