"""工具层独立测试：不经 Kernel，直接调 dispatch。"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from cici.tools import TOOL_NAMES, build
from cici.tools.files import PathError, resolve
from cici.tools.output import clean_env, is_binary, render
from cici.tools.shell import win_to_wsl


class ToolCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.work = self.root / "work"
        self.art = self.work / ".cici-artifacts"
        self.work.mkdir()
        self.specs, self.dispatch = build(self.work, self.art, tools=["files"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def ex(self, command: str, timeout: int = 30) -> str:
        return self.dispatch("exec", {"command": command, "timeout": timeout})


class TestSpecs(ToolCase):
    def test_four_tools(self):
        self.assertEqual(set(TOOL_NAMES), {"exec"})
        names = {s["function"]["name"] for s in self.specs}
        self.assertEqual(names, {"exec", "read_file", "write_file", "edit_file", "list_dir"})
        for s in self.specs:
            fn = s["function"]
            self.assertIn("description", fn)
            self.assertIn("parameters", fn)
            self.assertEqual(s["type"], "function")

    def test_descriptions_are_chinese(self):
        for s in self.specs:
            desc = s["function"]["description"]
            self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in desc), desc)

    def test_exec_schema_has_wsl(self):
        spec = next(s for s in self.specs if s["function"]["name"] == "exec")
        props = spec["function"]["parameters"]["properties"]
        self.assertEqual(props["wsl"]["type"], "boolean")
        self.assertIn("wsl: true", spec["function"]["description"])


class TestWinToWsl(unittest.TestCase):
    def test_drive_path(self):
        self.assertEqual(win_to_wsl("D:\\a\\b"), "/mnt/d/a/b")

    def test_drive_root(self):
        self.assertEqual(win_to_wsl("C:\\"), "/mnt/c/")

    def test_relative_unchanged(self):
        self.assertEqual(win_to_wsl("abc"), "abc")
        self.assertEqual(win_to_wsl("a/b"), "a/b")


class TestExec(ToolCase):
    def test_success(self):
        out = self.ex("echo hi")
        self.assertIn("exit=0", out)
        self.assertIn("hi", out)
        self.assertIn("$ exec: echo hi", out)

    def test_nonzero_exit_is_not_exception(self):
        out = self.ex("exit 3")
        self.assertIn("exit=3", out)

    def test_stderr_is_merged(self):
        self.assertIn("oops", self.ex("echo oops >&2"))

    def test_no_output(self):
        self.assertIn("无输出", self.ex("true"))

    def test_truncation_keeps_head_and_tail(self):
        out = self.ex("seq 1 200000")
        self.assertIn("已截断", out)
        self.assertIn("1\n2", out)
        self.assertIn("200000", out)
        arts = list(self.art.glob("*-exec.txt"))
        self.assertEqual(len(arts), 1)
        self.assertIn(arts[0].name, out)
        self.assertGreater(arts[0].stat().st_size, 100000)

    def test_artifact_hint_is_relative_path(self):
        """I4：提示里给相对路径，不泄漏主机目录结构。"""
        out = self.ex("seq 1 200000")
        self.assertIn("0001-exec.txt", out)
        self.assertNotIn(str(self.root), out)

    def test_hard_cap_50kb_chars(self):
        """[PI-ALIGN] 进历史的输出硬上限 50KB，全量落 artifact。"""
        out = self.ex("seq 1 20000")
        self.assertLess(len(out), 70 * 1024)
        self.assertIn("已截断", out)
        arts = list(self.art.glob("*-exec.txt"))
        self.assertEqual(len(arts), 1)
        self.assertIn(arts[0].name, out)
        full = arts[0].read_text(encoding="utf-8")
        self.assertGreater(len(full), 10000)
        self.assertTrue(full.startswith("1\n2\n"))
        self.assertIn("5000\n", full)

    def test_env_override_truncation_limits(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {
            "CICI_TOOL_HEAD_CHARS": "300",
            "CICI_TOOL_TAIL_CHARS": "100",
        }):
            out = self.ex("seq 1 5000")
        self.assertIn("已截断", out)
        self.assertLess(len(out), 1000)
        self.assertIn("1\n2", out)
        self.assertIn("5000", out)

    def test_invalid_env_truncation_falls_back(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {
            "CICI_TOOL_HEAD_CHARS": "abc",
            "CICI_TOOL_TAIL_CHARS": "-5",
        }):
            out = self.ex("seq 1 20000")
        self.assertIn("已截断", out)  # 回退到默认 50KB 上限
        self.assertLess(len(out), 70 * 1024)

    def test_binary_output_hexdumped(self):
        # 用当前解释器，不假设 PATH 里有 python3（Windows 上那是 Store 存根）
        out = self.ex(f'"{sys.executable}" -c "import sys;sys.stdout.buffer.write(b\'\\x00\\x01\\xffELF\')"')
        self.assertIn("二进制", out)
        self.assertIn("00000000", out)
        self.assertIn("|...ELF|", out)

    def test_timeout_kills(self):
        out = self.ex("sleep 5", timeout=1)
        self.assertIn("超时 1s", out)

    def test_overflow_kills_fast(self):
        """T1：输出超限要**立刻**杀，不能等满 timeout。"""
        started = time.monotonic()
        out = self.ex("yes ABCDEFGHIJKLMNOP | head -c 5000000", timeout=10)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 4.0, f"溢出后没有立即 kill，耗时 {elapsed:.1f}s")
        self.assertIn("超过 2 MB", out)
        self.assertIn("已被杀", out)

    def test_cwd_is_workspace(self):
        (self.work / "marker.txt").write_text("x", encoding="utf-8")
        self.assertIn("marker.txt", self.ex("ls"))

    def test_env_is_scrubbed(self):
        os.environ["CICI_API_KEY"] = "sk-should-not-leak"
        os.environ["AWS_ACCESS_KEY_ID"] = "AKIA-SHOULD-NOT-LEAK"
        os.environ["DATABASE_URL"] = "postgres://user:pw@host/db"
        os.environ["SSH_PRIVATE_KEY_DATA"] = "-----BEGIN KEY-----"
        os.environ["PAYLOAD_DIR"] = "visible-ok"
        try:
            out = self.ex("env")
        finally:
            for k in ("CICI_API_KEY", "AWS_ACCESS_KEY_ID", "DATABASE_URL",
                      "SSH_PRIVATE_KEY_DATA", "PAYLOAD_DIR"):
                os.environ.pop(k, None)
        self.assertNotIn("sk-should-not-leak", out)
        self.assertNotIn("AKIA-SHOULD-NOT-LEAK", out)
        self.assertNotIn("postgres://", out)
        self.assertNotIn("BEGIN KEY", out)
        self.assertIn("PATH=", out)          # 白名单变量保留

    @unittest.skipIf(os.name == "nt", "仅在非 Windows 测试环境验证")
    def test_wsl_true_on_non_windows(self):
        out = self.dispatch("exec", {"command": "uname -a", "wsl": True})
        self.assertIn("exit=1", out)
        self.assertIn("只在 Windows 上有意义", out)

    def test_wsl_argv_and_missing_exe(self):
        """Windows 分支：直接 list 调 wsl.exe（不套 cmd），找不到 exe 返回可读错误。"""
        from unittest import mock

        with mock.patch("cici.tools.shell.os.name", "nt"), \
             mock.patch("cici.tools.shell.subprocess.Popen") as popen:
            popen.side_effect = FileNotFoundError("wsl.exe")
            out = self.dispatch("exec", {"command": "uname -a", "wsl": True})
        argv = popen.call_args[0][0]
        self.assertEqual(argv, ["wsl.exe", "--cd", win_to_wsl(str(self.work)),
                                "-e", "sh", "-lc", "uname -a"])
        self.assertIn("exit=1", out)
        self.assertIn("找不到 wsl.exe", out)


class TestFiles(ToolCase):
    def test_write_then_read(self):
        self.dispatch("write_file", {"path": "a/b.txt", "content": "line1\nline2\n"})
        out = self.dispatch("read_file", {"path": "a/b.txt"})
        self.assertIn("1 | line1", out)
        self.assertIn("2 | line2", out)

    def test_append_mode(self):
        self.dispatch("write_file", {"path": "x.txt", "content": "a\n"})
        self.dispatch("write_file", {"path": "x.txt", "content": "b\n", "mode": "a"})
        self.assertEqual((self.work / "x.txt").read_text(encoding="utf-8"), "a\nb\n")

    def test_invalid_mode_rejected(self):
        """T10：非法 mode 不能静默当覆盖。"""
        out = self.dispatch("write_file", {"path": "x.txt", "content": "a", "mode": "overwrite"})
        self.assertIn("非法 mode", out)
        self.assertFalse((self.work / "x.txt").exists())

    def test_paging(self):
        self.dispatch("write_file", {"path": "n.txt",
                                     "content": "\n".join(str(i) for i in range(1, 51))})
        out = self.dispatch("read_file", {"path": "n.txt", "start_line": 10, "limit": 5})
        self.assertIn("10 | 10", out)
        self.assertIn("14 | 14", out)
        self.assertIn("继续", out)

    def test_missing_file(self):
        out = self.dispatch("read_file", {"path": "nope.txt"})
        self.assertIn("exit=1", out)
        self.assertIn("不存在", out)

    def test_path_escape_rejected(self):
        out = self.dispatch("read_file", {"path": "../../etc/passwd"})
        self.assertIn("路径越界", out)
        with self.assertRaises(PathError):
            resolve(self.work, "/etc/passwd")

    def test_symlink_escape_rejected(self):
        link = self.work / "esc"
        try:
            link.symlink_to("/etc")
        except OSError:
            self.skipTest("无法创建符号链接")
        out = self.dispatch("read_file", {"path": "esc/passwd"})
        self.assertIn("路径越界", out)

    def test_deny_secret_files(self):
        """T3：workspace 里的 .env / id_rsa 不能被读。"""
        (self.work / ".env").write_text("API_KEY=secret", encoding="utf-8")
        (self.work / "id_rsa").write_text("-----BEGIN", encoding="utf-8")
        for name in (".env", "id_rsa"):
            out = self.dispatch("read_file", {"path": name})
            self.assertIn("拒绝", out)
            self.assertNotIn("secret", out)
        out = self.dispatch("write_file", {"path": ".env", "content": "x"})
        self.assertIn("拒绝", out)

    def test_read_file_binary_uses_hexdump(self):
        """T6：二进制不能 decode 成 U+FFFD。"""
        (self.work / "img.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
        out = self.dispatch("read_file", {"path": "img.bin"})
        self.assertIn("二进制", out)
        self.assertIn("00000000", out)
        self.assertNotIn("\ufffd", out)

    def test_read_file_oversize_rejected(self):
        """T4：大文件不整读进内存。"""
        big = self.work / "huge.bin"
        with big.open("wb") as fh:
            fh.truncate(25 * 1024 * 1024)
        out = self.dispatch("read_file", {"path": "huge.bin"})
        self.assertIn("文件太大", out)
        self.assertIn("sed -n", out)

    def test_list_dir(self):
        (self.work / "d").mkdir()
        (self.work / "f.txt").write_text("12345", encoding="utf-8")
        out = self.dispatch("list_dir", {})
        self.assertIn("DIR   d/", out)
        self.assertIn("FILE  f.txt", out)
        self.assertIn("5 字节", out)

    def test_list_dir_big_writes_artifact(self):
        """T5：大目录被截断时必须给回溯路径。"""
        d = self.work / "many"
        d.mkdir()
        for i in range(6000):
            (d / f"f{i:04d}.txt").write_text("", encoding="utf-8")
        out = self.dispatch("list_dir", {"path": "many"})
        self.assertIn("已截断", out)
        self.assertIn("全量见", out)
        self.assertTrue(list(self.art.glob("*-list_dir.txt")))

    def test_unknown_tool(self):
        self.assertIn("未知工具", self.dispatch("nope", {}))


class TestGetHint(unittest.TestCase):
    def test_tool_registered_only_with_hints(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d) / "ws"
            ws.mkdir()
            specs_plain, _ = build(ws, Path(d) / "a")
            self.assertNotIn("get_hint", [x["function"]["name"] for x in specs_plain])
            specs_hint, dispatch = build(ws, Path(d) / "b",
                                         hints={"cipher": "试试单字节 XOR"}, hint_budget=1)
            self.assertIn("get_hint", [x["function"]["name"] for x in specs_hint])
            out = dispatch("get_hint", {"scope": "cipher"})
            self.assertIn("试试单字节 XOR", out)
            out2 = dispatch("get_hint", {"scope": "cipher"})
            self.assertIn("预算已用完", out2)

    def test_unknown_scope_lists_available(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d) / "ws"
            ws.mkdir()
            _, dispatch = build(ws, Path(d) / "a", hints={"cipher": "x", "format": "y"})
            out = dispatch("get_hint", {"scope": "nope"})
        self.assertIn("未知 scope", out)
        self.assertIn("cipher", out)
        self.assertIn("format", out)


class TestBuildState(ToolCase):
    def test_seq_continues_across_builds(self):
        """T11：同一 workspace 再 build 一次，不能覆盖旧 artifact。"""
        self.ex("seq 1 200000")
        first = sorted(self.art.glob("*-exec.txt"))
        self.specs2, dispatch2 = build(self.work, self.art)
        dispatch2("exec", {"command": "seq 1 200000", "timeout": 30})
        files_now = sorted(self.art.glob("*-exec.txt"))
        self.assertEqual(len(files_now), 2)
        self.assertNotEqual(first[0].name, files_now[1].name)

    def test_env_passthrough(self):
        os.environ["CICI_ENV_PASSTHROUGH"] = "1"
        os.environ["DATABASE_URL"] = "postgres://user:pw@host/db"
        try:
            out = self.ex("env")
        finally:
            os.environ.pop("CICI_ENV_PASSTHROUGH", None)
            os.environ.pop("DATABASE_URL", None)
        self.assertIn("postgres://", out)


class TestOutputHelpers(unittest.TestCase):
    def test_clean_env_whitelist(self):
        env = {"CICI_API_KEY": "x", "OPENAI_API_KEY": "y", "MY_TOKEN": "z",
               "DATABASE_URL": "d", "AWS_ACCESS_KEY_ID": "a",
               "http_proxy": "http://127.0.0.1:8080", "PATH": "/bin", "HOME": "/root"}
        cleaned = clean_env(env)
        self.assertNotIn("CICI_API_KEY", cleaned)
        self.assertNotIn("OPENAI_API_KEY", cleaned)
        self.assertNotIn("MY_TOKEN", cleaned)
        self.assertNotIn("DATABASE_URL", cleaned)
        self.assertNotIn("AWS_ACCESS_KEY_ID", cleaned)
        self.assertIn("http_proxy", cleaned)
        self.assertIn("PATH", cleaned)
        self.assertIn("HOME", cleaned)

    def test_clean_env_passthrough(self):
        env = {"DATABASE_URL": "d", "PATH": "/bin"}
        cleaned = clean_env(env, passthrough=True)
        self.assertIn("DATABASE_URL", cleaned)

    def test_is_binary(self):
        self.assertFalse(is_binary(b"hello"))
        self.assertTrue(is_binary(b"\x00\x01"))
        self.assertTrue(is_binary("中文".encode("gbk")))

    def test_render_shape(self):
        out = render(tool="exec", call="ls", data=b"a\nb\n", exit_code=0, elapsed_ms=3)
        lines = out.splitlines()
        self.assertEqual(lines[0], "$ exec: ls")
        self.assertIn("exit=0", lines[1])
        self.assertEqual(lines[2], "═══ end ═══")
        self.assertEqual(lines[-1], "═══ end ═══")

    def test_render_art_sink_called_on_overflow(self):
        calls = []

        def sink(label, body):
            calls.append((label, len(body)))
            return f"artifacts/x-{label}.txt"

        out = render(tool="list_dir", call=".", data=b"a" * (70 * 1024), art_sink=sink)
        self.assertEqual(calls, [("list_dir", 70 * 1024)])
        self.assertIn("artifacts/x-list_dir.txt", out)


class TestDenySegments(ToolCase):
    """N-A：拒绝清单要按路径段匹配，目录型密钥包不能绕过。"""

    def test_read_denies_dotenv_directory(self):
        d = self.work / ".env"
        d.mkdir()
        (d / "creds.txt").write_text("SECRET_FROM_DIR", encoding="utf-8")
        out = self.dispatch("read_file", {"path": ".env/creds.txt"})
        self.assertIn("拒绝", out)
        self.assertNotIn("SECRET_FROM_DIR", out)

    def test_read_denies_aws_credentials(self):
        d = self.work / ".aws"
        d.mkdir()
        (d / "credentials").write_text("[default]\naws_secret_access_key=x", encoding="utf-8")
        out = self.dispatch("read_file", {"path": ".aws/credentials"})
        self.assertIn("拒绝", out)

    def test_secrets_segment_blocked_only_when_asked(self):
        """N4：默认不拦泛词 secrets（题目常叫这个），显式 deny 才拦。"""
        d = self.work / "secrets"
        d.mkdir()
        (d / "db.txt").write_text("pw", encoding="utf-8")
        self.assertIn("pw", self.dispatch("read_file", {"path": "secrets/db.txt"}))

        from cici.tools.files import DEFAULT_DENY
        _, strict = build(self.work, self.art, tools=["files"],
                          deny=DEFAULT_DENY + ("secrets",))
        self.assertIn("拒绝", strict("read_file", {"path": "secrets/db.txt"}))

    def test_deny_is_case_insensitive(self):
        """N2：fnmatch 在 Linux 大小写敏感，.ENV / Secrets 不能绕过。"""
        for d, f in ((".ENV", "creds.txt"), ("Credentials", "x.txt")):
            (self.work / d).mkdir(exist_ok=True)
            (self.work / d / f).write_text("SECRET", encoding="utf-8")
        self.assertIn("拒绝", self.dispatch("read_file", {"path": ".ENV/creds.txt"}))
        self.assertIn("拒绝", self.dispatch("read_file", {"path": "Credentials/x.txt"}))

    def test_write_file_size_cap(self):
        out = self.dispatch("write_file", {"path": "big.txt",
                                           "content": "a" * (21 * 1024 * 1024)})
        self.assertIn("内容太大", out)
        self.assertFalse((self.work / "big.txt").exists())

    def test_list_dir_denies_dotenv(self):
        d = self.work / ".env"
        d.mkdir()
        (d / "creds.txt").write_text("x", encoding="utf-8")
        out = self.dispatch("list_dir", {"path": ".env"})
        self.assertIn("拒绝", out)

    def test_normal_paths_still_work(self):
        (self.work / "src").mkdir()
        (self.work / "src" / "app.py").write_text("print(1)", encoding="utf-8")
        out = self.dispatch("read_file", {"path": "src/app.py"})
        self.assertIn("print(1)", out)
        self.assertIn("exit=0", out)

    def test_build_deny_can_be_relaxed(self):
        """N-D：build(deny=()) 之后 .env 也能读——证明参数真的生效。"""
        _, dispatch = build(self.work, self.art, tools=["files"], deny=())
        (self.work / ".env").write_text("ALLOWED=1", encoding="utf-8")
        out = dispatch("read_file", {"path": ".env"})
        self.assertIn("ALLOWED=1", out)


class TestArtifactReachability(ToolCase):
    def test_inside_workspace_is_readable(self):
        self.ex("seq 1 200000")
        out = self.ex("seq 1 200000")
        # 分隔符跟平台：Windows 反斜杠、POSIX 正杠
        self.assertTrue(".cici-artifacts/" in out or ".cici-artifacts\\" in out, out[:200])
        name = out.split("全量见 ")[1].split("]")[0].strip()
        back = self.dispatch("read_file", {"path": name, "start_line": 1, "limit": 2})
        self.assertIn("exit=0", back)
        self.assertIn("1 | 1", back)

    def test_outside_workspace_says_use_exec(self):
        """N-B：artifacts 在 workspace 外时，提示必须说清怎么读。"""
        outside = self.root / "out"
        _, dispatch = build(self.work, outside)
        out = dispatch("exec", {"command": "seq 1 200000", "timeout": 30})
        self.assertIn("工作区外", out)
        self.assertIn("exec: cat", out)
        self.assertNotIn("拿不回", out)


class TestSeqRegex(ToolCase):
    def test_seq_beyond_9999(self):
        """N-E：序号超过 4 位仍能续号，不覆盖。"""
        self.art.mkdir(parents=True, exist_ok=True)
        (self.art / "10000-exec.txt").write_text("old", encoding="utf-8")
        self.specs3, dispatch3 = build(self.work, self.art)
        dispatch3("exec", {"command": "seq 1 200000", "timeout": 30})
        names = {p.name for p in self.art.glob("*-exec.txt")}
        self.assertIn("10001-exec.txt", names)
        self.assertEqual((self.art / "10000-exec.txt").read_text(encoding="utf-8"), "old")


if __name__ == "__main__":
    unittest.main(verbosity=2)
