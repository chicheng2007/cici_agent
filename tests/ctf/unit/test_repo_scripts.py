"""仓库脚本：必需文件存在、无 UTF-8 BOM（irm|iex 与 bash 都会炸）。"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class TestRepoScripts(unittest.TestCase):
    def test_required_scripts_exist(self):
        scripts = ROOT / "scripts"
        for name in ("install.ps1", "install.sh", "setup.ps1", "setup.sh", "start-tui.ps1"):
            self.assertTrue((scripts / name).is_file(), f"缺 scripts/{name}")

    def test_scripts_utf8_without_bom(self):
        paths = sorted((ROOT / "scripts").glob("*.ps1")) + sorted((ROOT / "scripts").glob("*.sh"))
        fk_scripts = ROOT / "forensics-kit" / "scripts"
        if fk_scripts.is_dir():
            paths += sorted(fk_scripts.glob("*.ps1"))
        self.assertTrue(paths, "没找到任何脚本")
        for p in paths:
            raw = p.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{p} 带 UTF-8 BOM")
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError as e:
                self.fail(f"{p} 不是合法 UTF-8：{e}")
