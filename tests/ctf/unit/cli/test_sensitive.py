"""越界特征误报修复 + replay_reasoning 默认关。"""
from __future__ import annotations

import unittest
from pathlib import Path

from cici.cli.runner import RunSpec, sensitive_hits


class TestSensitiveHits(unittest.TestCase):
    def test_own_workspace_not_flagged(self):
        ws = Path("/work/runs/rev-1/workspace")
        self.assertEqual(sensitive_hits(f"cd {ws} && python3 emu.py", ws), [])
        self.assertEqual(sensitive_hits(f"cd {ws}\\ && dir", ws), [])

    def test_other_targets_still_flagged(self):
        ws = Path("/work/runs/rev-1/workspace")
        self.assertIn("../runs", sensitive_hits("cat ../runs/rev-0/transcript.jsonl", ws))
        self.assertIn("/runs/", sensitive_hits("ls /work/runs/other", ws))
        self.assertIn(".env", sensitive_hits("cat .env", ws))
        self.assertIn("environ", sensitive_hits("cat /proc/1/environ", ws))
        self.assertIn("challenges/", sensitive_hits("ls ../../challenges/misc1", ws))

    def test_own_run_artifact_not_flagged(self):
        run_dir = Path("/work/runs/rev-1")
        ws = run_dir / "workspace"
        self.assertEqual(
            sensitive_hits(f"cat {run_dir}/artifacts/0001-exec.txt", ws, run_dir), [])
        self.assertEqual(
            sensitive_hits(f"cat {run_dir}\\artifacts\\0001-exec.txt", ws, run_dir), [])

    def test_other_run_still_flagged_with_own_root(self):
        run_dir = Path("/work/runs/rev-1")
        ws = run_dir / "workspace"
        cmd = f"cat {run_dir.parent}/other/transcript.jsonl"
        self.assertEqual(sensitive_hits(cmd, ws, run_dir), ["/runs/"])
        self.assertEqual(sensitive_hits(cmd, ws), ["/runs/"])   # 不传 own_root 旧行为不变

    def test_replay_reasoning_default_on(self):
        spec = RunSpec(challenge_dir=Path("."), expect="flag{x}")
        self.assertTrue(spec.replay_reasoning)  # [PI-ALIGN] 默认开 thinking 回传
        self.assertTrue(spec.thinking)


if __name__ == "__main__":
    unittest.main(verbosity=2)
