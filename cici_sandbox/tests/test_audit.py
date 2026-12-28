"""v0.3.0 宿主边界与 Docker 错误处理。只使用临时目录和模拟 Docker 回包。"""
from __future__ import annotations

import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from cici_sandbox import clean, engine, paths, runner, worker
from cici_sandbox.engine import DockerConfig
from cici_sandbox.process import ProcessResult


class TestHostBoundary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / 'input'
        self.out = Path(tmp.name) / 'output'
        self.src.mkdir()
        self.out.mkdir()
        patcher = mock.patch.multiple(paths, INPUT=self.src, OUTPUT=self.out)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unicode_controls_on_both_sides(self):
        for name in ('a\u202eb', 'a\u200bb', 'a\u00ad', '\ufeff', 'a\u2028b', 'a\u2029b', 'a\x85'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    paths.relative_name(name, what='测试')
                with self.assertRaises(ValueError):
                    worker._name(name)
        self.assertEqual(worker._name('报告/简报.txt'), '报告/简报.txt')

    def test_conflicting_exports(self):
        for keys in (('a', 'A'), ('a/b', 'A'), ('é', 'e\u0301'), ('a/b', 'a\\b')):
            with self.subTest(keys=keys), self.assertRaises(RuntimeError):
                runner._decode_files(dict.fromkeys(keys, ''))

    def test_consume_after_complete_read(self):
        source = self.src / 'x'
        source.write_bytes(b'x')
        with self.assertRaises(FileNotFoundError):
            paths.read_inputs(['x', 'missing'], consume=True)
        self.assertTrue(source.exists())
        with mock.patch.object(runner, 'run_job', side_effect=RuntimeError('offline')):
            with self.assertRaisesRegex(RuntimeError, 'offline'):
                runner.run_once('true', files=['x'], consume=True)
        self.assertFalse(source.exists())

    def test_explicit_cleanup_and_age(self):
        old = self.src / 'old'
        keep = self.src / '.gitkeep'
        new = self.src / 'new'
        for f in (old, keep, new):
            f.write_bytes(b'x')
        stamp = time.time() - 3 * 86400
        os.utime(old, (stamp, stamp))
        paths.publish('a'*32, {'x/y': b'z'})
        os.utime(self.out / ('a'*32), (stamp, stamp))
        (self.out / 'other').mkdir()
        (self.out / 'other' / 'data').touch()
        with self.assertRaises(ValueError):
            clean()
        with self.assertRaises(ValueError):
            clean(inputs=True, older_than=-1)
        self.assertEqual(clean(inputs=True, outputs=True, older_than=2), {'input': 1, 'output': 1})
        self.assertTrue(keep.exists() and new.exists())
        self.assertTrue((self.out / 'other' / 'data').exists())
        self.assertFalse(old.exists() or (self.out / ('a'*32)).exists())

    @unittest.skipIf(os.name == 'nt', 'Windows 使用 ACL')
    def test_existing_output_permissions(self):
        os.chmod(self.out, 0o755)
        if stat.S_IMODE(self.out.stat().st_mode) != 0o755:
            self.skipTest('文件系统不提供 POSIX 权限位')
        paths.publish('a'*32, {'out': b'1'})
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o700)

    def test_no_export_on_truncation(self):
        raw = dict(exit_code=0, timed_out=False, truncated=True, stdout='text', stderr='', files={'x': ''})
        with mock.patch.object(runner, 'run_job', return_value=raw), mock.patch.object(runner, 'publish') as publish:
            result = runner.run_once('true', exports=['x'])
        self.assertFalse(result.ok)
        self.assertEqual(result.exports, ())
        publish.assert_not_called()


class TestDockerBoundary(unittest.TestCase):
    def test_config_and_environment(self):
        for params in ({'executable': ''}, {'executable': 'a b'}, {'context': None}, {'context': engine.ROOT.parent}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                DockerConfig(**params)
        config = DockerConfig(image='localhost:5000/org/tool:v3')
        with (mock.patch.dict(os.environ, {'DOCKER_HOST': 'dummy', 'DOCKER_CONFIG': 'dummy', 'TOKEN': 'dummy'}),
              mock.patch.object(engine.shutil, 'which', return_value='docker'),
              mock.patch.object(engine, 'run_bounded') as run):
            engine._docker(config, 'info')
            env = run.call_args.kwargs['env']
            self.assertFalse(any(k.upper().startswith('DOCKER_') or k == 'TOKEN' for k in env))

    def test_inspect_missing_vs_daemon_error(self):
        for msg in ('No such image: t', 'No such object: t'):
            with mock.patch.object(engine, '_docker', return_value=ProcessResult(1, '', msg)):
                self.assertFalse(engine.image_exists(DockerConfig()))
        with mock.patch.object(engine, '_docker', return_value=ProcessResult(1, '', 'socket not found')):
            with self.assertRaisesRegex(RuntimeError, 'socket not found'):
                engine.image_exists(DockerConfig())

    def test_warnings_and_signal_exits(self):
        with mock.patch.object(engine, 'image_exists', return_value=True), mock.patch.object(engine, '_docker') as docker:
            docker.return_value = ProcessResult(0, '{}', 'WARNING: memory')
            self.assertEqual(engine.run_job(DockerConfig(wall_grace_seconds=0), {}, timeout=1), {})
            self.assertEqual(docker.call_args.kwargs['timeout'], 2)
            for rc in (137, 143):
                docker.return_value = ProcessResult(rc, '', 'WARNING: memory')
                result = runner.run_once('true')
                self.assertFalse(result.ok)
                self.assertEqual(result.exit_code, rc)
                self.assertIn(str(rc), result.error)
            docker.side_effect = [ProcessResult(5, '', 'WARNING: memory'), ProcessResult(0, '', '')]
            with self.assertRaisesRegex(RuntimeError, 'Docker exited 5'):
                engine.run_job(DockerConfig(), {}, timeout=1)

    def test_failed_cleanup_reports_container_name(self):
        with (mock.patch.object(engine, 'image_exists', return_value=True),
              mock.patch.object(engine, '_docker', side_effect=[ProcessResult(-9, '', '', True),
                                                               ProcessResult(1, '', 'failed')]) as docker):
            with self.assertRaisesRegex(RuntimeError, '可能未删除') as cm:
                engine.run_job(DockerConfig(), {}, timeout=1)
            self.assertIn(docker.call_args.args[-1], str(cm.exception))

    def test_seccomp_profile_and_prestart_fallback(self):
        profile = json.loads(engine.PROFILE.read_text(encoding='utf-8'))
        self.assertEqual(profile['defaultAction'], 'SCMP_ACT_ERRNO')
        denied = {'ptrace', 'process_vm_readv', 'process_vm_writev', 'kcmp', 'userfaultfd', 'bpf', 'perf_event_open'}
        for rule in profile['syscalls']:
            if rule['action'] == 'SCMP_ACT_ALLOW':
                self.assertFalse(denied.intersection(rule['names']))
        with (mock.patch.object(engine, 'image_exists', return_value=True),
              mock.patch.object(engine, '_docker', side_effect=[ProcessResult(125, '', 'seccomp not supported'),
                                                               ProcessResult(0, '', ''), ProcessResult(0, '{}', '')]) as docker,
              self.assertWarns(RuntimeWarning)):
            engine.run_job(DockerConfig(), {}, timeout=1)
        first, _, last = docker.call_args_list
        self.assertTrue(any('seccomp=' in a for a in first.args[1:]))
        self.assertFalse(any('seccomp=' in a for a in last.args[1:]))
        self.assertIn('--cap-drop=ALL', last.args)
        self.assertIn('--user=0:0', last.args)
