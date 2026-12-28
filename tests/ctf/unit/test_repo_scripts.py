"""仓库脚本：必需文件存在、无 UTF-8 BOM（irm|iex 与 bash 都会炸）。"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class TestRepoScripts(unittest.TestCase):
    def test_required_scripts_exist(self):
        scripts = ROOT / "scripts"
        for name in ("install.ps1", "install.sh", "setup.ps1", "setup.sh",
                     "start-tui.ps1", "start-lite.ps1", "start-hub.ps1"):
            self.assertTrue((scripts / name).is_file(), f"缺 scripts/{name}")
        sh_install = (scripts / "install.sh").read_text(encoding="utf-8")
        ps_install = (scripts / "install.ps1").read_text(encoding="utf-8")
        # 精简默认 = ctf + cici_agentui + scripts；组件自选参数齐全
        self.assertIn('DEFAULT_SEL=("ctf" "cici_agentui" "scripts")', sh_install)
        for flag in ("--with", "--only", "--full", "--with-core"):
            self.assertIn(flag, sh_install)
        self.assertIn("$Default = @('ctf','cici_agentui','scripts')", ps_install)
        for flag in ("$With", "$Only", "$Full", "$WithCore"):
            self.assertIn(flag, ps_install)
        # 交互式编号菜单
        self.assertIn("可选组件：", sh_install)
        self.assertIn("$Optional", ps_install)
        # 右键「使用 PowerShell 运行」停窗（父进程 explorer）+ -NoPause；快捷方式按组件建
        for name in ("install.ps1", "setup.ps1", "start-tui.ps1", "start-lite.ps1", "start-hub.ps1"):
            text = (scripts / name).read_text(encoding="utf-8")
            self.assertIn("function Wait-IfExplorer", text, f"{name} 缺 Wait-IfExplorer")
            self.assertIn("$NoPause", text, f"{name} 缺 -NoPause")
        for label in ("Cici TUI", "Cici Lite", "Cici Hub"):
            self.assertIn(label, (scripts / "setup.ps1").read_text(encoding="utf-8"))
        # --test 按已装组件跑：四个子项目 + ctf tests/
        sh_setup = (scripts / "setup.sh").read_text(encoding="utf-8")
        for proj in ("cici_agentui", "cici_lite", "cici_hub", "cici_sandbox"):
            self.assertIn(proj, sh_setup)
        self.assertIn("tests/ctf/legacy", sh_setup)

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
