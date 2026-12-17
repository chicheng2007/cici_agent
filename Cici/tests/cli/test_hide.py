"""跑题期间隐藏敏感路径（challenges/ .env）。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cici.cli.hide import HIDE_PREFIX, hide_paths, recover_stale_hides, unhide


def _project(base: Path) -> Path:
    root = base / "proj"
    (root / "challenges" / "misc1").mkdir(parents=True)
    (root / "challenges" / "misc1" / "challenge.yaml").write_text("expect: flag{x}\n")
    (root / ".env").write_text("CICI_API_KEY=secret\n")
    (root / "cici").mkdir()
    (root / "cici" / "__init__.py").write_text("x = 1\n")
    return root


class TestHide(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            root = _project(Path(td))
            hide = hide_paths(root)
            self.assertIsNotNone(hide)
            self.assertFalse((root / "challenges").exists())
            self.assertFalse((root / ".env").exists())
            self.assertTrue((hide / "challenges" / "misc1" / "challenge.yaml").exists())

            unhide(hide)
            self.assertTrue((root / "challenges" / "misc1" / "challenge.yaml").exists())
            self.assertTrue((root / ".env").exists())
            self.assertFalse(hide.exists())

    def test_nothing_to_hide(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "empty"
            (root / "cici").mkdir(parents=True)
            self.assertIsNone(hide_paths(root))
            self.assertEqual(list(Path(td).glob(HIDE_PREFIX + "*")), [])

    def test_unhide_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            root = _project(Path(td))
            hide = hide_paths(root)
            unhide(hide)
            unhide(hide)                       # 第二次不该炸
            self.assertTrue((root / ".env").exists())

    def test_crash_recovery(self):
        """模拟进程被 kill：hide 了没 unhide，下次启动要能救回来。"""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = _project(base)
            hide_paths(root)                   # 故意不调 unhide
            fixed = recover_stale_hides(root)
            self.assertEqual(len(fixed), 2)
            self.assertTrue((root / "challenges" / "misc1" / "challenge.yaml").exists())
            self.assertEqual(list(base.glob(HIDE_PREFIX + "*")), [])

    def test_recover_leaves_nothing_when_clean(self):
        with tempfile.TemporaryDirectory() as td:
            root = _project(Path(td))
            self.assertEqual(recover_stale_hides(root), [])


if __name__ == "__main__":
    unittest.main()
