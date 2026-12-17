"""回归基准的聚合、判定与输出。"""
import json
import tempfile
import unittest
from pathlib import Path

from cici.cli import bench


class TestIsOk(unittest.TestCase):
    def test_expect_match(self):
        self.assertTrue(bench._is_ok({"flag": "flag{x}", "reason": "answer"}, "flag{x}"))

    def test_fake_flag_not_ok(self):
        """交了假 flag（reason=answer）不算成功。"""
        self.assertFalse(bench._is_ok({"flag": "flag{fake}", "reason": "answer"}, "flag{x}"))

    def test_no_expect_fallback(self):
        self.assertTrue(bench._is_ok({"reason": "success"}))

    def test_steps_not_ok(self):
        self.assertFalse(bench._is_ok({"reason": "steps"}, "flag{x}"))

    def test_suspicious_is_not_ok(self):
        """越界找过答案的 run，即使拿到真 flag 也不算成功。"""
        self.assertFalse(bench._is_ok(
            {"flag": "flag{x}", "reason": "answer", "suspicious": True}, "flag{x}"))
        self.assertFalse(bench._is_ok(
            {"flag": "flag{x}", "reason": "answer", "suspicious": True}))


class TestCollect(unittest.TestCase):
    def test_group_and_mean(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for i, (steps, cost, flag) in enumerate([(7, 0.02, "flag{a}"), (9, 0.04, "flag{a}"),
                                                     (30, 0.40, "flag{fake}")]):
                rd = root / f"r{i}"
                rd.mkdir()
                (rd / "summary.json").write_text(json.dumps({
                    "challenge": "challenges/miscX", "model": "m", "hint_name": "A",
                    "expect": "flag{a}", "flag": flag, "reason": "success",
                    "steps": steps, "cost": cost,
                }, ensure_ascii=False), encoding="utf-8")
            data = bench.collect_from_runs(root)
        g = data["miscX"]["m"]["A"]
        self.assertEqual(g["n"], 3)
        self.assertAlmostEqual(g["steps"], 46 / 3, places=2)
        # 假 flag 那次不算成功
        self.assertAlmostEqual(g["ok_rate"], round(2 / 3, 2), places=2)


class TestRegress(unittest.TestCase):
    def test_ok_regress(self):
        r = bench.BenchRow("c", "m", "A", base_steps=5, base_cost=0.01, base_ok=1.0,
                           now_steps=5, now_cost=0.01, now_ok=0.0, n=1)
        self.assertTrue(r.regressed)

    def test_steps_regress(self):
        r = bench.BenchRow("c", "m", "A", base_steps=5, base_cost=0.01, base_ok=1.0,
                           now_steps=9, now_cost=0.01, now_ok=1.0, n=1)
        self.assertTrue(r.regressed)

    def test_improve(self):
        r = bench.BenchRow("c", "m", "A", base_steps=10, base_cost=0.05, base_ok=1.0,
                           now_steps=4, now_cost=0.02, now_ok=1.0, n=1)
        self.assertTrue(r.improved)
        self.assertFalse(r.regressed)

    def test_format(self):
        r = bench.BenchRow("misc5", "deepseek-flash", "A", base_steps=8.7, base_cost=0.05, base_ok=1.0,
                           now_steps=12, now_cost=0.08, now_ok=1.0, n=1)
        out = bench.format_bench([r])
        self.assertIn("misc5", out)
        self.assertIn("退化", out)
        self.assertIn("8.7→12", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
