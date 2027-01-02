"""#34 审计闭环协议：盲审指令 / 预判-对账（0 LLM）/ VETO 配额 / 良性对照 rubric。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cici.core import audit


class TestAuditProtocol(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name)

    def test_flag_and_rubric_with_benign_control(self):
        self.assertFalse(audit.enabled({}))
        self.assertTrue(audit.enabled({"CICI_AUDIT_PROTOCOL": "1"}))
        p = audit.write_rubric(self.ws, [
            {"id": "R1", "check": "flag 与 expect 一致"},
            {"id": "B1", "check": "故意写对的补丁必须判 PASS", "benign_control": True},
        ])
        self.assertTrue(p.is_file())
        r = audit.load_rubric(self.ws)
        self.assertEqual(len(r), 2)
        self.assertTrue(r[1]["benign_control"])
        with self.assertRaises(ValueError):
            audit.write_rubric(self.ws, [{"id": "", "check": "x"}])
        with self.assertRaises(ValueError):
            audit.write_rubric(self.ws, [])

    def test_prediction_validation(self):
        e = audit.add_prediction(self.ws, {"id": "p1", "cmd": "echo hi",
                                           "expect_exit": 0, "expect_contains": "hi"})
        self.assertEqual(e["id"], "p1")
        for bad, msg in (
            ({"id": "x", "cmd": "echo", "invariant": "应该没问题"}, "太泛"),
            ({"id": "x", "cmd": "echo"}, "至少"),
            ({"id": "", "cmd": "echo", "invariant": "exit 0"}, "缺 id"),
            ({"id": "x", "cmd": "", "invariant": "exit 0"}, "缺 cmd"),
            ({"id": "x", "cmd": "echo", "expect_exit": "abc", "invariant": "exit 0"}, "整数"),
        ):
            with self.assertRaises(ValueError) as cm:
                audit.validate_prediction(bad)
            self.assertIn(msg, str(cm.exception))

    def test_reconcile_deterministic_no_llm(self):
        audit.add_prediction(self.ws, {"id": "ok1", "cmd": "echo hello",
                                       "expect_exit": 0, "expect_contains": "hello"})
        audit.add_prediction(self.ws, {"id": "bad1", "cmd": "echo nope",
                                       "expect_exit": 0, "expect_contains": "hello"})
        audit.add_prediction(self.ws, {"id": "exit1", "cmd": "exit 3", "expect_exit": 0,
                                       "invariant": "退出码 0"})
        rows = audit.reconcile(self.ws)
        by = {r["id"]: r for r in rows}
        self.assertTrue(by["ok1"]["ok"])
        self.assertFalse(by["bad1"]["ok"])
        self.assertFalse(by["exit1"]["ok"])
        self.assertEqual(by["exit1"]["exit_code"], 3)
        self.assertIn("nope", by["bad1"]["output_excerpt"])
        # 落盘
        disk = json.loads((audit.audit_dir(self.ws) / "reconcile.json").read_text(encoding="utf-8"))
        self.assertEqual(len(disk), 3)
        # 对账失败 → VETO 候选取到 2 条（只读 reconcile.json，不再跑命令）
        fails = audit.veto_any(self.ws)
        self.assertEqual(sorted(f["id"] for f in fails), ["bad1", "exit1"])
        # 只对账某一条
        one = audit.reconcile(self.ws, only_id="ok1")
        self.assertEqual([r["id"] for r in one], ["ok1"])
        # 签名里没有 llm / model 之类的参数（0 LLM 保证）
        import inspect
        sig = inspect.signature(audit.reconcile)
        self.assertNotIn("llm", sig.parameters)

    def test_veto_quota_and_forced_submit(self):
        r1 = audit.next_verdict(self.ws, requested="VETO", reason="没复算")
        self.assertEqual((r1["verdict"], r1["forced_submit"], r1["verify_status"]),
                         ("VETO", False, "UNVERIFIED"))
        r2 = audit.next_verdict(self.ws, requested="VETO", reason="还是不对")
        self.assertEqual(r2["verdict"], "VETO")
        self.assertEqual(r2["veto_count"], 2)
        self.assertTrue(audit.quota_exhausted(self.ws, 2))
        # 第 3 次 VETO → 强制提交
        r3 = audit.next_verdict(self.ws, requested="VETO", reason="第三次")
        self.assertEqual((r3["verdict"], r3["forced_submit"], r3["verify_status"]),
                         ("FORCED_SUBMIT", True, "UNVERIFIED"))
        with self.assertRaises(ValueError):
            audit.next_verdict(self.ws, requested="MAYBE")
        # PASS 记 VERIFIED
        ws2 = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(ws2, ignore_errors=True))
        rp = audit.next_verdict(ws2, requested="PASS", reason="对账全过")
        self.assertEqual((rp["verdict"], rp["verify_status"]), ("PASS", "VERIFIED"))

    def test_blind_instruction_hides_claim_and_includes_rubric_evidence(self):
        audit.write_rubric(self.ws, [
            {"id": "R1", "check": "flag 与 expect 一致"},
            {"id": "B1", "check": "良性对照必须 PASS", "benign_control": True},
        ])
        audit.save_evidence(self.ws, "cmd1.txt", "exit=0 输出")
        # 操作方自述（不该出现）
        (audit.audit_dir(self.ws) / "claim.json").write_text(
            json.dumps({"claim": "我认为答案就是 flag{secret_claim_text}"}), encoding="utf-8")
        ins = audit.blind_instruction(self.ws, max_veto=2)
        self.assertIn("盲审", ins)
        self.assertIn("flag 与 expect 一致", ins)
        self.assertIn("良性对照", ins)
        self.assertIn("cmd1.txt", ins)
        self.assertNotIn("secret_claim_text", ins)          # 不含 claim 内容
        self.assertIn("VETO 配额", ins)
        self.assertIn("UNVERIFIED", ins)
        # 证据哈希落盘
        sha = (audit.audit_dir(self.ws) / "evidence" / "cmd1.txt.sha256").read_text(encoding="utf-8")
        self.assertEqual(len(sha), 64)

    def test_audits_jsonl_persists(self):
        audit.next_verdict(self.ws, requested="PASS", reason="ok", evidence_ref="ev/1")
        audit.next_verdict(self.ws, requested="VETO", reason="重算不一致")
        rows = audit.load_audits(self.ws)
        self.assertEqual([r["verdict"] for r in rows], ["PASS", "VETO"])
        self.assertEqual([r["round"] for r in rows], [1, 2])
        self.assertEqual(audit.veto_count(self.ws), 1)


if __name__ == "__main__":
    unittest.main()
