"""本地子进程的有界输出、stdin 和超时回收测试。"""
from __future__ import annotations

import sys
import unittest

from cici_sandbox.process import run_bounded


class TestRunBounded(unittest.TestCase):
    def test_captures_both_streams_under_limits(self):
        result = run_bounded(
            [sys.executable, '-c',
             'import sys; print("out"); print("err", file=sys.stderr)'],
            timeout=5, stdout_limit=1024, stderr_limit=1024)
        self.assertEqual(result.returncode, 0)
        self.assertIn('out', result.stdout)
        self.assertIn('err', result.stderr)
        self.assertFalse(result.stdout_truncated)
        self.assertFalse(result.stderr_truncated)

    def test_drains_oversized_output_and_reports_truncation(self):
        script = 'import sys; sys.stdout.write("x" * 1000000); sys.stderr.write("e" * 700000)'
        result = run_bounded([sys.executable, '-c', script], timeout=5,
                             stdout_limit=4096, stderr_limit=2048)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(result.stdout.encode()), 4096)
        self.assertEqual(len(result.stderr.encode()), 2048)
        self.assertTrue(result.stdout_truncated)
        self.assertTrue(result.stderr_truncated)

    def test_writes_stdin_without_deadlock(self):
        result = run_bounded(
            [sys.executable, '-c', 'import sys; print(sys.stdin.read())'],
            input_text='hello', timeout=5, stdout_limit=100, stderr_limit=100)
        self.assertIn('hello', result.stdout)
        self.assertEqual(result.returncode, 0)

    def test_times_out_and_terminates_process(self):
        result = run_bounded([sys.executable, '-c', 'import time; time.sleep(2)'],
                             timeout=0.1, stdout_limit=100, stderr_limit=100)
        self.assertTrue(result.timed_out)
        self.assertNotEqual(result.returncode, 0)

    def test_requires_positive_limits(self):
        with self.assertRaises(ValueError):
            run_bounded([sys.executable, '-c', 'pass'], timeout=1,
                        stdout_limit=0, stderr_limit=10)


if __name__ == '__main__':
    unittest.main()
