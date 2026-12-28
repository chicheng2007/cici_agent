"""通用沙箱宿主 API / 路径 / Docker 参数单测；不需要 Docker daemon。"""
from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cici_sandbox import runner
from cici_sandbox.command import build_argv, check_timeout
from cici_sandbox.engine import DockerConfig, _run_argv
from cici_sandbox.paths import names_for, publish, relative_name


class TestPathValidation(unittest.TestCase):
    def test_accepts_nested_relative_names(self):
        self.assertEqual(relative_name('reports/summary.txt', what='输入'),
                         'reports/summary.txt')
        self.assertEqual(names_for(['reports/summary.txt'], '导出'),
                         ['reports/summary.txt'])

    def test_rejects_absolute_traversal_and_special_names(self):
        for name in ('../secret', 'a/../../secret', '/tmp/x', r'C:\secret',
                     'folder/../x', 'NUL.txt', 'a//b', 'trailing.'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                relative_name(name, what='输入')

    def test_rejects_duplicate_and_parent_child_collisions(self):
        with self.assertRaises(ValueError):
            names_for(['data.txt', 'DATA.txt'], '输入')
        with self.assertRaises(ValueError):
            names_for(['result', 'result/file.txt'], '导出')

    def test_rejects_symlink_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / 'source.txt'
            source.write_text('data', encoding='utf-8')
            link = folder / 'link.txt'
            try:
                link.symlink_to(source)
            except (OSError, NotImplementedError):
                self.skipTest('当前系统不支持创建 symlink')
            from cici_sandbox import paths
            with mock.patch.object(paths, 'INPUT', folder):
                self.assertEqual(paths.read_inputs(['source.txt']), {'source.txt': b'data'})
                # POSIX 的 O_NOFOLLOW 在打开链接时直接报 OSError；Windows 在 lstat 时拒绝。
                with self.assertRaises((ValueError, OSError)):
                    paths.read_inputs(['link.txt'])


class TestCommandValidation(unittest.TestCase):
    def test_shell_is_passed_as_container_argv(self):
        cmd = 'printf "%s" "$HOME"; echo $(whoami)'
        self.assertEqual(build_argv(cmd), ['/bin/sh', '-c', cmd])

    def test_python_requires_relative_script(self):
        self.assertEqual(build_argv('folder/main.py', 'python'), [
            '/usr/local/bin/python', '-I', '-B', '-u', '/work/folder/main.py'])
        for name in ('../main.py', '/tmp/main.py', r'C:\main.py'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                build_argv(name, 'python')

    def test_timeout_is_bounded_and_rejects_nonfinite(self):
        self.assertEqual(check_timeout(0.5), 0.5)
        for value in (0, -1, 60.1, float('inf'), float('nan'), True, '1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check_timeout(value)


class TestRunnerProtocol(unittest.TestCase):
    def test_python_script_must_be_explicit_input(self):
        with self.assertRaisesRegex(ValueError, '显式指定'):
            runner.run_once('main.py', language='python')

    def test_success_publishes_only_requested_files(self):
        raw = {'exit_code': 0, 'timed_out': False, 'truncated': False,
               'stdout': 'done', 'stderr': '',
               'files': {'result.txt': base64.b64encode(b'ok').decode('ascii')}}
        with mock.patch.object(runner, 'read_inputs', return_value={}) as read, \
             mock.patch.object(runner, 'run_job', return_value=raw) as run, \
             mock.patch.object(runner, 'publish') as publish_file:
            result = runner.run_once('echo done', exports=['result.txt'])
        self.assertTrue(result.ok)
        self.assertEqual(result.stdout, 'done')
        self.assertEqual(result.exports, ('result.txt',))
        read.assert_called_once_with([])
        self.assertEqual(run.call_args.kwargs['timeout'], 30)
        publish_file.assert_called_once()
        self.assertEqual(publish_file.call_args.args[1], {'result.txt': b'ok'})

    def test_failed_task_never_publishes_files(self):
        raw = {'exit_code': 2, 'timed_out': False, 'truncated': False,
               'stdout': '', 'stderr': 'bad', 'files': {}}
        with mock.patch.object(runner, 'read_inputs', return_value={}), \
             mock.patch.object(runner, 'run_job', return_value=raw), \
             mock.patch.object(runner, 'publish') as publish_file:
            result = runner.run_once('false', exports=['result.txt'])
        self.assertFalse(result.ok)
        self.assertEqual(result.exports, ())
        publish_file.assert_not_called()

    def test_rejects_unrequested_or_missing_export(self):
        unrequested = {'exit_code': 0, 'timed_out': False, 'truncated': False,
                       'stdout': '', 'stderr': '', 'files': {'extra': 'eA=='}}
        with mock.patch.object(runner, 'read_inputs', return_value={}), \
             mock.patch.object(runner, 'run_job', return_value=unrequested):
            with self.assertRaisesRegex(RuntimeError, '未请求'):
                runner.run_once('true')
        missing = {**unrequested, 'files': {}}
        with mock.patch.object(runner, 'read_inputs', return_value={}), \
             mock.patch.object(runner, 'run_job', return_value=missing):
            result = runner.run_once('true', exports=['expected.txt'])
        self.assertFalse(result.ok)
        self.assertIn('缺失', result.error)

    def test_docker_argv_has_isolation_and_no_host_bind_mount(self):
        argv = _run_argv(DockerConfig(), 'cici-sbox-test')
        self.assertIn('--network=none', argv)
        self.assertIn('--read-only', argv)
        self.assertIn('--cap-drop=ALL', argv)
        self.assertIn('--pull=never', argv)
        self.assertTrue(any(x.startswith('--tmpfs=/work:') for x in argv))
        self.assertFalse(any(x.startswith('-v') or x == '--privileged' for x in argv))
        self.assertEqual(argv[-3:], [DockerConfig.image, '-u', '/sandbox/v3/worker.py'])

    def test_publish_keeps_runs_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'output'
            out.mkdir()
            from cici_sandbox import paths
            with mock.patch.object(paths, 'OUTPUT', out):
                publish('a' * 32, {'nested/result.txt': b'first'})
                publish('b' * 32, {'nested/result.txt': b'second'})
            self.assertEqual((out / ('a' * 32) / 'nested/result.txt').read_bytes(), b'first')
            self.assertEqual((out / ('b' * 32) / 'nested/result.txt').read_bytes(), b'second')


if __name__ == '__main__':
    unittest.main()
