"""v0.5.3 审核的工具层回归：进程树 kill、跨平台环境白名单、fd、artifact 不覆盖。"""
import os
import subprocess
import tempfile
import unittest
import warnings
from pathlib import Path

from cici.tools import build, files, shell
from cici.tools.output import clean_env


def _strays(marker: str) -> list[str]:
    """列出 args 恰好是 marker 的进程（不匹配命令行里带这个字符串的测试自身）。"""
    out = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True, text=True).stdout
    hits = []
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[1] == marker:
            hits.append(parts[0])
    return hits


class TestProcessTreeKill(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "ps/killpg 是 POSIX 语义")
    def test_timeout_kills_grandchildren(self):
        """A：kill(sh) 不够，`sleep 41` 这类孙子进程必须一起死。"""
        marker = "sleep 41"
        with tempfile.TemporaryDirectory() as d:
            shell.run_command(f"{marker}; echo never", workspace=Path(d), timeout=1)
        import time
        time.sleep(0.2)
        strays = _strays(marker)
        for pid in strays:
            try:
                os.kill(int(pid), 9)
            except Exception:
                pass
        self.assertEqual(strays, [], f"超时后仍有子进程存活: {strays}")

    @unittest.skipIf(os.name == "nt", "ps/killpg 是 POSIX 语义")
    def test_overflow_kills_grandchildren(self):
        """A2：输出溢出走的是另一条 kill 分支，同样要杀进程组。"""
        marker = "sleep 42"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "big.txt"
            p.write_text("x" * (3 * 1024 * 1024))
            shell.run_command(f"cat big.txt; {marker}", workspace=Path(d), timeout=5)
        import time
        time.sleep(0.2)
        strays = _strays(marker)
        for pid in strays:
            try:
                os.kill(int(pid), 9)
            except Exception:
                pass
        self.assertEqual(strays, [], f"溢出后仍有子进程存活: {strays}")


class TestWindowsEnv(unittest.TestCase):
    def test_windows_core_vars_survive(self):
        """B：缺 SystemRoot/COMSPEC 时 cmd.exe 展不开 %SystemRoot%\\system32。"""
        env = {"PATH": r"C:\Windows\system32", "SystemRoot": r"C:\Windows",
               "SYSTEMDRIVE": "C:", "WINDIR": r"C:\Windows",
               "COMSPEC": r"C:\Windows\system32\cmd.exe", "PATHEXT": ".COM;.EXE",
               "APPDATA": r"C:\Users\x\AppData\Roaming",
               "LOCALAPPDATA": r"C:\Users\x\AppData\Local",
               "USERPROFILE": r"C:\Users\x"}
        kept = clean_env(env)
        for k in env:
            self.assertIn(k, kept, f"{k} 被白名单误删了")

    def test_secret_vars_still_scrubbed(self):
        """B2：加白名单不能把脱敏一起放开。"""
        env = {"PATH": "/usr/bin", "AWS_ACCESS_KEY_ID": "AKIA", "DATABASE_URL": "postgres://u:p@h/db",
               "SSH_PRIVATE_KEY_DATA": "-----BEGIN-----", "GITHUB_TOKEN": "ghp_x"}
        kept = clean_env(env)
        self.assertEqual(set(kept), {"PATH"})


class TestReadFileFd(unittest.TestCase):
    def test_empty_chunk_does_not_leak_fd(self):
        """C：空段落分支原来第二次全读且不关文件。"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "big.txt"
            p.write_text("\n".join(f"line{i}" for i in range(20000)), encoding="utf-8")
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", ResourceWarning)
                out = files.read_file("big.txt", start_line=999999, workspace=Path(d))
            leaks = [w for w in caught if issubclass(w.category, ResourceWarning)]
            self.assertIn("没有内容", out)
            self.assertEqual(leaks, [], f"文件句柄泄漏: {[str(w.message) for w in leaks]}")


class TestArtifactNoClobber(unittest.TestCase):
    def test_two_builds_share_artifacts_dir(self):
        """D：两个 build() 绑同一个 artifacts_dir，不许互相覆盖。"""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            art = ws / "art"
            _, d1 = build(ws, art)
            _, d2 = build(ws, art)
            big = "y" * (60 * 1024)
            d1("bash", {"command": f"printf '%s' {big}"})
            d2("bash", {"command": f"printf '%s' {big}"})
            names = sorted(p.name for p in art.iterdir())
            self.assertEqual(len(names), 2, f"artifact 被覆盖了: {names}")


if __name__ == "__main__":
    unittest.main()
