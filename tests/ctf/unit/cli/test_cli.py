"""CLI 的配置解析与对比输出。"""
import tempfile
import unittest
from pathlib import Path

from cici.cli import config, runner

YAML = """\
name: t1
title: 测试题
expect: flag{abc}
kp_resistant: true
hints:
  A: null
  B: "通用规范"
budget:
  steps: 12
  cost: 0.5
  seconds: 60
models: [deepseek-flash, qwen4-max]
"""


class TestConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name) / "t1"
        self.dir.mkdir()
        (self.dir / "challenge.yaml").write_text(YAML, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_load(self):
        c = config.load(self.dir)
        self.assertEqual(c.name, "t1")
        self.assertEqual(c.expect, "flag{abc}")
        self.assertTrue(c.kp_resistant)
        self.assertEqual(c.hints, {"A": None, "B": "通用规范"})
        self.assertEqual(c.budget.steps, 12)
        self.assertEqual(c.models, ["deepseek-flash", "qwen4-max"])

    def test_missing_expect_rejected(self):
        (self.dir / "challenge.yaml").write_text("name: t2\nmodels: [x]\n", encoding="utf-8")
        c = config.load(self.dir)
        with self.assertRaises(config.ConfigError):
            config.validate(c)
        # allow_loose 放行
        config.validate(c, allow_loose=True)

    def test_missing_file(self):
        with self.assertRaises(config.ConfigError):
            config.load(Path(self._tmp.name) / "nope")

    def test_flag_field(self):
        """flag 字段：明文 flag 只给 CICI_FLAG 环境注入用（expect 为空、只存 sha256 时要它）。"""
        (self.dir / "challenge.yaml").write_text(
            "name: t3\nexpect_sha256: " + "0" * 64 + "\nflag: flag{env_only}\n",
            encoding="utf-8")
        c = config.load(self.dir)
        self.assertEqual(c.expect, "")
        self.assertEqual(c.flag, "flag{env_only}")

    def test_budget_default_unlimited(self):
        """challenge.yaml 不写 budget: → 步数/成本/时间/ token 全 None（不限）。"""
        (self.dir / "challenge.yaml").write_text(
            "name: t4\nexpect: flag{x}\nmodels: [deepseek-flash]\n", encoding="utf-8")
        c = config.load(self.dir)
        self.assertIsNone(c.budget.steps)
        self.assertIsNone(c.budget.cost)
        self.assertIsNone(c.budget.seconds)
        self.assertIsNone(c.budget.tokens)

    def test_stagnation_config(self):
        (self.dir / "challenge.yaml").write_text(
            "name: t5\nexpect: flag{x}\nstagnation_threshold: 3\nstagnation_window: 5\n",
            encoding="utf-8")
        c = config.load(self.dir)
        self.assertEqual(c.stagnation_threshold, 3)
        self.assertEqual(c.stagnation_window, 5)
        (self.dir / "challenge.yaml").write_text(
            "name: t6\nexpect: flag{x}\n", encoding="utf-8")
        c = config.load(self.dir)
        self.assertEqual(c.stagnation_threshold, 0)
        self.assertEqual(c.stagnation_window, 0)


class TestRepeatsPerHint(unittest.TestCase):
    def test_int_repeats(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ch"
            p.mkdir()
            (p / "challenge.yaml").write_text(
                "name: t\nexpect: flag{x}\nrepeats: 3\n", encoding="utf-8")
            ch = config.load(p)
        self.assertEqual(ch.repeats_for("A"), 3)
        self.assertEqual(ch.repeats_for("C"), 3)

    def test_dict_repeats(self):
        """审核建议：开放探索 A 要更多样本，剧透 C 两次就够。"""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ch"
            p.mkdir()
            (p / "challenge.yaml").write_text(
                "name: t\nexpect: flag{x}\nrepeats:\n  A: 5\n  B: 3\n  C: 2\n",
                encoding="utf-8")
            ch = config.load(p)
        self.assertEqual([ch.repeats_for(x) for x in "ABC"], [5, 3, 2])
        self.assertEqual(ch.repeats_for("Z"), 1)


class TestKeyFor(unittest.TestCase):
    def test_is_placeholder_key(self):
        for bad in ("", "   ", "sk-xxxxxxxx", "sk-xxx", "xxx", "changeme",
                    "xxxx", "----", "0000", "1111-0000", "<your-key>",
                    "your-api-key", "sk-xxxx123", "replace-with-key"):
            self.assertTrue(runner.is_placeholder_key(bad), bad)
        for good in ("sk-abc123def456", "sk-testkey123", "sk-custom-123456"):
            self.assertFalse(runner.is_placeholder_key(good), good)

    def test_key_for_rejects_placeholder_and_accepts_real(self):
        self.assertEqual(
            runner.key_for("deepseek", {"DEEPSEEK_API_KEY": "sk-xxxxxxxx"}), "")
        real = "sk-abc123def456"
        self.assertEqual(runner.key_for("deepseek", {"DEEPSEEK_API_KEY": real}), real)
        self.assertEqual(
            runner.key_for("deepseek", {"CICI_API_KEY": "sk-xxxxxxxx"}), "")
        self.assertEqual(
            runner.key_for("deepseek", {"DEEPSEEK_API_KEY": ""}), "")
        # CICI_API_KEY 是占位符但它不是真 key：回退到具体的 provider key
        self.assertEqual(
            runner.key_for("deepseek", {"CICI_API_KEY": "sk-xxxxxxxx",
                                        "DEEPSEEK_API_KEY": real}), real)
        # 真 CICI_API_KEY 覆盖 provider key
        self.assertEqual(
            runner.key_for("bailian", {"CICI_API_KEY": real,
                                       "QWEN_API_KEY": "sk-qwen-real"}), real)
        self.assertEqual(
            runner.key_for("bailian", {"QWEN_API_KEY": "<your-qwen-key>"}), "")
        self.assertEqual(
            runner.key_for("glm", {"GLM_API_KEY": "your-api-key"}), "")


class TestRunnerHelpers(unittest.TestCase):
    def test_provider_of(self):
        self.assertEqual(runner.provider_of("deepseek-flash"), "deepseek")
        self.assertEqual(runner.provider_of("deepseek-v4-pro"), "deepseek")
        self.assertEqual(runner.provider_of("qwen4-max"), "bailian")

    def test_provider_of_platforms_and_official_keys(self):
        self.assertEqual(runner.provider_of("glm-5.4"), "bailian")
        self.assertEqual(runner.provider_of("glm-5.4", {"GLM_API_KEY": "x"}), "glm")
        self.assertEqual(runner.provider_of("kimi-k3.1-pro"), "bailian")
        self.assertEqual(runner.provider_of("kimi-k3.1-pro", {"KIMI_API_KEY": "x"}), "kimi")
        self.assertEqual(runner.provider_of("moonshot-v1", {"KIMI_API_KEY": "x"}), "kimi")
        self.assertEqual(runner.provider_of("MiniMax-M4"), "bailian")
        self.assertEqual(runner.provider_of("MiniMax-M4", {"MINIMAX_API_KEY": "x"}), "minimax")

    def test_base_url_for(self):
        self.assertEqual(runner.base_url_for("bailian", {}), runner.BASES["bailian"])
        self.assertEqual(runner.base_url_for("bailian", {"CICI_BASE_URL": "https://x/v1/"}),
                         "https://x/v1")
        self.assertEqual(runner.base_url_for("glm", {}), runner.BASES["glm"])

    def test_chat_bridge_model_defaults_none(self):
        from cici.cli.main import build_parser
        ap = build_parser()
        self.assertIsNone(ap.parse_args(["chat"]).model)
        self.assertIsNone(ap.parse_args(["bridge"]).model)

    def test_prices_have_default(self):
        self.assertIn("deepseek-flash", runner.MODEL_PRICES)
        self.assertIn("qwen4-max", runner.MODEL_PRICES)
        self.assertEqual(runner.FALLBACK_PRICE["price_in"], 10.0)

    def test_format_table(self):
        rows = [
            {"run": "a", "model": "m1", "hint": "A", "reason": "success",
             "steps": 3, "elapsed": 1.5, "cost": 0.01, "hit": 0.5, "think": 10},
            {"run": "b", "model": "m2", "hint": "B", "reason": "steps",
             "steps": 20, "elapsed": 30.0, "cost": 0.2, "hit": 0.9, "think": 500},
        ]
        out = runner.format_table(rows)
        self.assertIn("success", out)
        self.assertIn("steps", out)
        self.assertIn("0.2000", out)

    def test_compare_rows_skips_missing(self):
        with tempfile.TemporaryDirectory() as d:
            rows = runner.compare_rows([Path(d) / "nope"])
            self.assertEqual(rows, [])


class TestAggregate(unittest.TestCase):
    def test_groups_and_sd(self):
        rows = [
            {"model": "m", "hint_name": "A", "steps": 3, "cost": 0.01, "reason": "success"},
            {"model": "m", "hint_name": "A", "steps": 5, "cost": 0.03, "reason": "success"},
            {"model": "m", "hint_name": "B", "steps": 2, "cost": 0.02, "reason": "steps"},
        ]
        g = runner.aggregate(rows)
        self.assertEqual(len(g), 2)
        a = [x for x in g if x["hint"] == "A"][0]
        self.assertEqual(a["n"], 2)
        self.assertEqual(a["steps_mean"], 4.0)
        self.assertGreater(a["steps_sd"], 0)
        self.assertEqual(a["ok"], 2)
        b = [x for x in g if x["hint"] == "B"][0]
        self.assertEqual(b["ok"], 0)

    def test_format_aggregate(self):
        out = runner.format_aggregate(runner.aggregate([
            {"model": "m", "hint_name": "A", "steps": 1, "cost": 0.001, "reason": "success"}]))
        self.assertIn("m", out)
        self.assertIn("A", out)


class TestEnvAndCompare(unittest.TestCase):
    def test_load_env_merges_os_environ(self):
        """X1：错误消息说支持环境变量注入，代码必须真的读 os.environ。"""
        import os
        os.environ["DEEPSEEK_API_KEY"] = "from-env"
        try:
            env = runner.load_env()
        finally:
            os.environ.pop("DEEPSEEK_API_KEY", None)
        self.assertEqual(env.get("DEEPSEEK_API_KEY"), "from-env")

    def test_compare_rows_uses_hint_name(self):
        """X3：compare 的 hint 列必须是 A/B/C，不是提示文本前 24 字。"""
        import json as _json
        with tempfile.TemporaryDirectory() as d:
            for name, hint_name, hint in (("a", "A", None), ("b", "B", "通用 spec 很长很长"),
                                          ("c", "C", "本题解法")):
                rd = Path(d) / name
                rd.mkdir()
                (rd / "summary.json").write_text(_json.dumps({
                    "run": name, "model": "m", "hint": hint, "hint_name": hint_name,
                    "reason": "success", "steps": 3, "elapsed_s": 1.0, "cost": 0.01,
                    "cache_hit_rate": 0.5, "usage": {"reasoning_tokens": 5},
                }, ensure_ascii=False), encoding="utf-8")
            rows = runner.compare_rows([Path(d) / n for n in ("a", "b", "c")])
        self.assertEqual([r["hint"] for r in rows], ["A", "B", "C"])


class TestWorkspace(unittest.TestCase):
    def test_challenge_yaml_not_copied(self):
        """challenge.yaml 含 expect（答案），绝不能进 agent 工作区。"""
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "ch"
            src.mkdir()
            (src / "challenge.yaml").write_text("expect: flag{x}\n", encoding="utf-8")
            (src / "README.md").write_text("题目", encoding="utf-8")
            (src / "secret.bin").write_bytes(b"binary-data")
            dst = Path(d) / "ws"
            runner.prepare_workspace(src, dst)
            names = {p.name for p in dst.iterdir()}
        self.assertIn("README.md", names)
        self.assertIn("secret.bin", names)
        self.assertNotIn("challenge.yaml", names)


class TestLeakAndTag(unittest.TestCase):
    def test_scan_for_leak_finds_flag_in_any_file(self):
        """§2：泄漏不能靠黑名单，要从结果反查。"""
        import tempfile as _tmp
        with _tmp.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / "README.md").write_text("题目", encoding="utf-8")
            (ws / "solution.md").write_text("答案是 flag{secret}", encoding="utf-8")
            (ws / "notes.md").write_text("调试笔记 flag{secret}", encoding="utf-8")
            (ws / "data.bin").write_bytes(b"binary")
            hits = runner.scan_for_leak(ws, "flag{secret}")
        self.assertIn("solution.md", hits)
        self.assertIn("notes.md", hits)
        self.assertNotIn("README.md", hits)
        self.assertNotIn("data.bin", hits)

    def test_scan_for_leak_across_chunk_boundary(self):
        """N1：needle 跨 64KB 块边界也要找到（分块扫描的正确性）。"""
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            needle = "flag{across_boundary}"
            data = b"A" * (65536 - 6) + needle.encode() + b"B" * 100
            (ws / "big.bin").write_bytes(data)
            hits = runner.scan_for_leak(ws, needle)
        self.assertIn("big.bin", hits)

    def test_scan_for_leak_clean(self):
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / "README.md").write_text("没有答案", encoding="utf-8")
            self.assertEqual(runner.scan_for_leak(ws, "flag{secret}"), [])

    def test_run_dir_collision_raises(self):
        """§3：默认 tag 撞车必须报错，不能静默 append。"""
        import os as _os
        orig_env = runner.load_env
        runner.load_env = lambda: {"DEEPSEEK_API_KEY": "fake"}
        try:
            spec = runner.RunSpec(challenge_dir=Path("challenges/misc1"),
                                  expect="flag{c1ci_m1sc_0k}", model="deepseek-flash",
                                  tag="_unittest_collision")
            import shutil as _sh
            _sh.rmtree(runner.ROOT / "runs" / "_unittest_collision", ignore_errors=True)
            (runner.ROOT / "runs" / "_unittest_collision").mkdir(parents=True)
            with self.assertRaises(runner.RunnerError) as cm:
                runner.run_once(spec)
            self.assertIn("已存在", str(cm.exception))
        finally:
            runner.load_env = orig_env


class TestHintLabel(unittest.TestCase):
    def test_known_name(self):
        self.assertEqual(runner.hint_label({"hint_name": "B"}), "B")

    def test_no_hint_is_a(self):
        self.assertEqual(runner.hint_label({"hint": None}), "A")

    def test_unknown_is_question_mark(self):
        """§4：有 hint 内容但没名字的老数据不能猜成 C。"""
        self.assertEqual(runner.hint_label({"hint": "通用 PNG spec"}), "?")


class TestErrorMessages(unittest.TestCase):
    def test_missing_key_says_which_var_and_path(self):
        """Q2：缺 key 的报错要给出模型名、.env 绝对路径、具体变量名。"""
        orig = runner.load_env
        runner.load_env = lambda: {}
        try:
            with self.assertRaises(runner.RunnerError) as cm:
                runner.run_once(runner.RunSpec(
                    challenge_dir=Path("."), expect="x",
                    model="deepseek-flash", tag="_unittest_missing_key"))
        finally:
            runner.load_env = orig
        msg = str(cm.exception)
        self.assertIn("deepseek-flash", msg)
        self.assertIn("DEEPSEEK_API_KEY", msg)
        self.assertIn(".env", msg)


class TestFlagOf(unittest.TestCase):
    def test_from_answer(self):
        s = {"answer": "flag{x}", "expect": "flag{x}", "run": "none"}
        self.assertEqual(runner.flag_of(s), "flag{x}")

    def test_falls_back_to_expect(self):
        s = {"answer": None, "expect": "flag{y}", "run": "none"}
        self.assertEqual(runner.flag_of(s), "flag{y}")



class TestAllChallenges(unittest.TestCase):
    """仓库里每道题的 challenge.yaml 都得能 load（防 YAML 引号之类的低级错）。"""

    def test_all_challenges_load(self):
        root = Path(__file__).resolve().parents[4] / "ctf" / "challenges"
        dirs = sorted(p for p in root.iterdir() if (p / "challenge.yaml").exists())
        self.assertGreaterEqual(len(dirs), 14)
        from cici.tools import OPTIONAL_TOOLS
        for d in dirs:
            ch = config.load(d)
            self.assertTrue(ch.expect or ch.expect_sha256, d.name)
            for t in ch.tools:
                self.assertIn(t, OPTIONAL_TOOLS, f"{d.name} 的 tools 里有未知开关 {t}")
            if not ch.expect and ch.expect_sha256:
                # 只存 sha256 的题必须给 flag 字段——否则 CICI_FLAG 注入不了（misc11 的坑）
                self.assertTrue(ch.flag, f"{d.name} 只存 sha256 却没写 flag 字段")


class TestCryptoSolvable(unittest.TestCase):
    """防出题算式写错：用算法独立复解，结果必须等于 challenge.yaml 的 expect。"""

    root = Path(__file__).resolve().parents[4] / "ctf" / "challenges"

    def test_crypto1_small_e_cube_root(self):
        ch = config.load(self.root / "crypto1")
        vals = {}
        for line in (ch.path / "rsa.txt").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = int(v.strip())
        c = vals["c"]
        x = 1 << ((c.bit_length() + 2) // 3)
        while True:
            y = (2 * x + c // (x * x)) // 3
            if y >= x:
                break
            x = y
        m = x
        self.assertEqual(m ** 3, c)
        plain = m.to_bytes((m.bit_length() + 7) // 8, "big").decode()
        self.assertEqual(plain, ch.expect)

    def test_crypto2_two_time_pad(self):
        ch = config.load(self.root / "crypto2")
        known = (ch.path / "known.txt").read_bytes()
        vals = {}
        for line in (ch.path / "ciphertexts.txt").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = bytes.fromhex(v.strip())
        c1, c2 = vals["c1"], vals["c2"]
        plain = bytes(a ^ b ^ k for a, b, k in zip(c1, c2, known[:len(c1)]))
        self.assertEqual(plain.decode(), ch.expect)


class TestEnvExample(unittest.TestCase):
    def test_env_example_has_no_active_cici_api_key(self):
        """回归：.env.example 里 CICI_API_KEY=TOKEN 没注释掉 → key_for 会取到 TOKEN，别人一律 401。"""
        root = Path(__file__).resolve().parents[4] / "ctf"
        active = [l for l in (root / ".env.example").read_text(encoding="utf-8").splitlines()
                  if l.strip().startswith("CICI_API_KEY=")]
        self.assertEqual(active, [])


class TestCmdRunWiring(unittest.TestCase):
    def test_cmd_run_passes_challenge_tools(self):
        """回归：RunSpec 缺 tools 字段 → cici run 在 run_once 里 AttributeError。"""
        import contextlib
        import io
        from cici.cli import main as cli_main

        seen = []
        orig = runner.run_once

        def fake(spec, on_event=None):
            seen.append(spec)
            return {"run": "r", "model": spec.model, "hint_name": spec.hint_name,
                    "reason": "success", "steps": 1, "elapsed_s": 0.0, "cost": 0.0,
                    "cache_hit_rate": 0.0, "ok": True}

        runner.run_once = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "t1"
                p.mkdir()
                (p / "challenge.yaml").write_text(
                    "name: t1\nexpect: flag{x}\ntools: [py, pty]\n"
                    "hints:\n  A: null\nmodels: [deepseek-flash]\n",
                    encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = cli_main(["run", str(p), "--model", "deepseek-flash",
                                   "--hint", "A", "--tag", "_unittest_run_wiring"])
        finally:
            runner.run_once = orig
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].tools, ["py", "pty"])

    def test_cmd_run_steps_override(self):
        """cici run --steps N 覆盖 challenge 预算（无 budget 时其余保持 None）。"""
        import contextlib
        import io
        from cici.cli import main as cli_main

        seen = []
        orig = runner.run_once

        def fake(spec, on_event=None):
            seen.append(spec)
            return {"run": "r", "model": spec.model, "hint_name": spec.hint_name,
                    "reason": "success", "steps": 1, "elapsed_s": 0.0, "cost": 0.0,
                    "cache_hit_rate": 0.0, "ok": True}

        runner.run_once = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "t1"
                p.mkdir()
                (p / "challenge.yaml").write_text(
                    "name: t1\nexpect: flag{x}\nhints:\n  A: null\nmodels: [deepseek-flash]\n",
                    encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = cli_main(["run", str(p), "--model", "deepseek-flash", "--hint", "A",
                                   "--steps", "3", "--tag", "_unittest_run_steps"])
        finally:
            runner.run_once = orig
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].steps, 3)
        self.assertIsNone(seen[0].cost)
        self.assertIsNone(seen[0].seconds)

    def test_cmd_run_stagnation_config_and_override(self):
        """--stagnation 不传 = 用 challenge.yaml；传 0 = 显式关闭。"""
        import contextlib
        import io
        from cici.cli import main as cli_main

        seen = []
        orig = runner.run_once

        def fake(spec, on_event=None):
            seen.append(spec)
            return {"run": "r", "model": spec.model, "hint_name": spec.hint_name,
                    "reason": "success", "steps": 1, "elapsed_s": 0.0, "cost": 0.0,
                    "cache_hit_rate": 0.0, "ok": True}

        runner.run_once = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "t1"
                p.mkdir()
                (p / "challenge.yaml").write_text(
                    "name: t1\nexpect: flag{x}\nstagnation_threshold: 4\n"
                    "stagnation_window: 6\nhints:\n  A: null\nmodels: [deepseek-flash]\n",
                    encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = cli_main(["run", str(p), "--model", "deepseek-flash", "--hint", "A",
                                   "--tag", "_unittest_run_stag1"])
                    rc2 = cli_main(["run", str(p), "--model", "deepseek-flash", "--hint", "A",
                                    "--stagnation", "0", "--tag", "_unittest_run_stag2"])
        finally:
            runner.run_once = orig
        self.assertEqual((rc, rc2), (0, 0))
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0].stagnation_threshold, 4)
        self.assertEqual(seen[0].stagnation_window, 6)
        self.assertEqual(seen[1].stagnation_threshold, 0)
        self.assertEqual(seen[1].stagnation_window, 6)

    def test_cmd_run_no_escape_clears_escape_skill(self):
        import contextlib
        import io
        from cici.cli import main as cli_main

        seen = []
        orig = runner.run_once

        def fake(spec, on_event=None):
            seen.append(spec)
            return {"run": "r", "model": spec.model, "hint_name": spec.hint_name,
                    "reason": "success", "steps": 1, "elapsed_s": 0.0, "cost": 0.0,
                    "cache_hit_rate": 0.0, "ok": True}

        runner.run_once = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "t1"
                p.mkdir()
                (p / "challenge.yaml").write_text(
                    "name: t1\nexpect: flag{x}\nescape_hint: 换工具\n"
                    "escape_skill: small\nhints:\n  A: null\nmodels: [deepseek-flash]\n",
                    encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    rc1 = cli_main(["run", str(p), "--model", "deepseek-flash", "--hint", "A",
                                    "--tag", "_unittest_esc1"])
                    rc2 = cli_main(["run", str(p), "--model", "deepseek-flash", "--hint", "A",
                                    "--no-escape", "--tag", "_unittest_esc2"])
        finally:
            runner.run_once = orig
        self.assertEqual((rc1, rc2), (0, 0))
        self.assertEqual(seen[0].escape_skill, "small")
        self.assertEqual(seen[0].escape_hint, "换工具")
        self.assertEqual(seen[1].escape_skill, "")
        self.assertEqual(seen[1].escape_hint, "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
