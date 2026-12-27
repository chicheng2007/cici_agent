"""cici_sandbox 单测：纯函数（不依赖 Docker）+ 用 mock 的编排；真 Docker 集成用例自动 skip。"""
from __future__ import annotations

import base64
import shutil
import unittest
from pathlib import Path
from unittest import mock

from cici_sandbox import engine, paths, runner
from cici_sandbox.command import build_argv, check_timeout
from cici_sandbox.engine import DockerConfig
from cici_sandbox.limits import COMMAND_BYTES, MAX_SECONDS, MIN_SECONDS
from cici_sandbox.paths import names_for, relative_name
from cici_sandbox.runner import SandboxResult, output_dir, run_once


class TestCommand(unittest.TestCase):
    def test_shell_and_python_argv(self):
        self.assertEqual(build_argv("echo hi"), ["/bin/sh", "-c", "echo hi"])
        self.assertEqual(build_argv("a/b.py", language="python"),
                         ["/usr/local/bin/python", "-I", "-B", "-u", "/work/a/b.py"])

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            build_argv("   ")
        with self.assertRaises(ValueError):
            build_argv("x", language="ruby")
        with self.assertRaises(ValueError):
            build_argv("x" * (COMMAND_BYTES + 1))
        with self.assertRaises(ValueError):
            build_argv("../evil.py", language="python")

    def test_timeout_bounds(self):
        self.assertEqual(check_timeout(0.1), 0.1)
        self.assertEqual(check_timeout(MAX_SECONDS), 60.0)
        for bad in (0, MIN_SECONDS - 0.01, MAX_SECONDS + 1, "abc", None):
            with self.assertRaises(ValueError):
                check_timeout(bad)  # type: ignore[arg-type]


class TestPaths(unittest.TestCase):
    def test_relative_name_ok_and_bad(self):
        self.assertEqual(relative_name("a/b.txt", what="t"), "a/b.txt")
        self.assertEqual(relative_name("a\\b.txt", what="t"), "a/b.txt")
        for bad in ("", "/etc/passwd", "../x", "a/../b", "a//b", "con", "x.", "x "):
            with self.assertRaises(ValueError, msg=repr(bad)):
                relative_name(bad, what="t")

    def test_names_for_duplicates_and_conflicts(self):
        self.assertEqual(names_for(None, "t"), [])
        with self.assertRaises(ValueError):
            names_for(["a", "A"], "t")            # 大小写重复
        with self.assertRaises(ValueError):
            names_for(["d", "d/x"], "t")          # 文件/目录冲突
        with self.assertRaises(ValueError):
            names_for("not-a-list", "t")          # type: ignore[arg-type]


class TestEngineArgv(unittest.TestCase):
    def test_docker_argv_has_isolation_flags(self):
        argv = engine._run_argv(DockerConfig(), "name1")
        joined = " ".join(argv)
        for flag in ("--rm", "--interactive", "--network=none", "--read-only",
                     "--cap-drop=ALL", "--security-opt=no-new-privileges",
                     "--pids-limit=64", "--memory=512m", "--memory-swap=512m",
                     "--cpus=1", "--pull=never", "--user=65534:65534", "--log-driver=local",
                     "--log-opt=max-size=1m", "--log-opt=max-file=1", "--init",
                     "--tmpfs=/work:rw,noexec,nosuid,nodev", "--tmpfs=/tmp:rw,noexec,nosuid,nodev"):
            self.assertIn(flag, joined)
        self.assertIn("--ulimit=nofile=64:64", joined)
        self.assertNotIn("type=bind", joined)        # 不挂宿主目录
        self.assertNotIn("-v", argv)
        for key in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy",
                    "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy"):
            self.assertIn(f"--env={key}=", argv)

    def test_run_job_requires_image(self):
        cfg = DockerConfig()
        with mock.patch.object(engine, "image_exists", return_value=False):
            with self.assertRaises(RuntimeError) as cm:
                engine.run_job(cfg, {"argv": ["x"]}, timeout=1)
        self.assertIn("--build", str(cm.exception))

    def test_docker_config_rejects_unsafe_tags_and_limits(self):
        for image in ('--privileged', '/tmp/image', 'repo/../../name', 'repo:latest:tag'):
            with self.subTest(image=image), self.assertRaises(ValueError):
                DockerConfig(image=image)
        with self.assertRaises(ValueError):
            DockerConfig(memory='99999g')
        with self.assertRaises(ValueError):
            DockerConfig(work_bytes=-1)


class TestRunnerValidation(unittest.TestCase):
    def test_validation_before_docker(self):
        with self.assertRaises(ValueError):
            run_once("x", language="ruby")
        with self.assertRaises(ValueError):
            run_once("x", timeout=999)
        with self.assertRaises(ValueError):
            run_once("s.py", language="python", files=[])       # 脚本必须显式列出
        with self.assertRaises((ValueError, OSError)):
            run_once("echo", files=["definitely-missing.txt"])

    def _patched(self, job_result: dict, inputs=None, publish=None):
        patches = [
            mock.patch.object(runner, "run_job", return_value=job_result),
            mock.patch.object(runner, "read_inputs", return_value=inputs or {}),
            mock.patch.object(runner, "publish", publish or (lambda *a: None)),
        ]
        return patches

    def test_ok_result_and_exports(self):
        published = []
        payload = {"exit_code": 0, "timed_out": False, "truncated": False,
                   "stdout": "hi\n", "stderr": "",
                   "files": {"r.txt": base64.b64encode(b"hello").decode()}}
        ps = self._patched(payload, publish=lambda rid, files: published.append((rid, files)))
        for p in ps:
            p.start()
        try:
            res = run_once("echo hi > r.txt", exports=["r.txt"])
        finally:
            for p in ps:
                p.stop()
        self.assertTrue(res.ok)
        self.assertEqual(res.stdout, "hi\n")
        self.assertEqual(res.exports, ("r.txt",))
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0][1]["r.txt"], b"hello")

    def test_timed_out_and_missing_export(self):
        payload = {"exit_code": 1, "timed_out": True, "truncated": False,
                   "stdout": "", "stderr": "timeout", "files": {}}
        ps = self._patched(payload)
        for p in ps:
            p.start()
        try:
            res = run_once("sleep 99", exports=["r.txt"])
        finally:
            for p in ps:
                p.stop()
        self.assertFalse(res.ok)
        self.assertTrue(res.timed_out)
        self.assertEqual(res.exports, ())        # 超时/非零不发布导出

        payload2 = {"exit_code": 0, "timed_out": False, "truncated": False,
                    "stdout": "", "stderr": "", "files": {}}
        ps = self._patched(payload2)
        for p in ps:
            p.start()
        try:
            res2 = run_once("true", exports=["r.txt"])
        finally:
            for p in ps:
                p.stop()
        self.assertFalse(res2.ok)
        self.assertIn("缺失", res2.error or "")

    def test_extra_export_or_bad_payload_raises(self):
        payload = {"exit_code": 0, "timed_out": False, "truncated": False,
                   "stdout": "", "stderr": "", "files": {"not-requested": ""}}
        ps = self._patched(payload)
        for p in ps:
            p.start()
        try:
            with self.assertRaises(RuntimeError):
                run_once("true", exports=[])
        finally:
            for p in ps:
                p.stop()
        ps = self._patched({"exit_code": "0"})
        for p in ps:
            p.start()
        try:
            with self.assertRaises(RuntimeError):
                run_once("true")
        finally:
            for p in ps:
                p.stop()

    def test_output_dir_none_without_exports(self):
        r = SandboxResult("x", 0, False, False, "", "", ())
        self.assertIsNone(output_dir(r))


@unittest.skipUnless(shutil.which("docker"), "需要 Docker")
class TestDockerIntegration(unittest.TestCase):
    def test_build_and_run_echo(self):
        cfg = DockerConfig()
        engine.build_image(cfg)
        res = run_once("echo sandbox-ok", config=cfg, timeout=30)
        self.assertTrue(res.ok, res)
        self.assertIn("sandbox-ok", res.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
