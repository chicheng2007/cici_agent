"""智能体团队 TeamManager：spawn / 上限 / 黑板提示 / status / cancel / close。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from cici.core import MockLLM, answer
from cici.drivers.team import BOARD_REL, TEAM_ROLES, TeamManager


def _llm(answer_text: str = "结论"):
    return MockLLM([answer(answer_text)])


def _make(ws: Path, recorder_dir: Path, *, llm_factory=None, max_members: int = 4,
          tag: str = "t"):
    return TeamManager(
        ws=ws, tag=tag, model="deepseek-flash", provider="deepseek",
        llm_factory=llm_factory or (lambda: _llm()),
        get_tools=lambda: ([], lambda n, a: ""),
        recorder_dir=recorder_dir, max_members=max_members,
    )


class TestTeamManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir()
        self.runs = self.base / "runs"
        self.runs.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_spawn_runs_kernel_records_member_and_json(self):
        tm = _make(self.ws, self.runs, llm_factory=lambda: _llm("拿到 flag"))
        out = tm.spawn("recon", "看附件")
        self.assertIn("【recon#0】", out)
        self.assertIn("answer", out)
        self.assertIn("步", out)
        self.assertEqual(len(tm.members), 1)
        m = tm.members[0]
        self.assertEqual(m["role"], "recon")
        self.assertEqual(m["reason"], "answer")
        self.assertEqual(m["steps"], 1)
        self.assertEqual(m["answer"], "拿到 flag")
        self.assertGreaterEqual(m["cost"], 0.0)
        out_file = self.runs / "t-team.json"
        self.assertTrue(out_file.exists())
        data = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(data["tag"], "t")
        self.assertEqual(len(data["members"]), 1)
        self.assertEqual(data["members"][0]["role"], "recon")
        self.assertTrue((self.runs / "t-t0" / "transcript.jsonl").exists())

    def test_unknown_role_and_empty_task(self):
        tm = _make(self.ws, self.runs)
        self.assertIn("未知角色", tm.spawn("nope", "x"))
        self.assertIn("任务不能为空", tm.spawn("recon", "   "))
        self.assertEqual(tm.members, [])

    def test_max_members_limit(self):
        tm = _make(self.ws, self.runs, max_members=1)
        self.assertIn("【recon#0】", tm.spawn("recon", "第一件"))
        out = tm.spawn("crypto", "第二件")
        self.assertIn("已达上限 1", out)
        self.assertEqual(len(tm.members), 1)

    def test_instruction_and_system_include_board_and_role(self):
        seen = []

        def factory():
            llm = _llm("ok")
            seen.append(llm)
            return llm

        tm = _make(self.ws, self.runs, llm_factory=factory)
        tm.spawn("recon", "先看入口")
        msgs = seen[0].seen[0]
        joined = "\n".join(str(m.get("content") or "") for m in msgs)
        self.assertIn(BOARD_REL, joined)
        self.assertIn(TEAM_ROLES["recon"], joined)

    def test_status_empty_and_with_member(self):
        tm = _make(self.ws, self.runs)
        empty = tm.status()
        self.assertIn("/team", empty)
        for role in TEAM_ROLES:
            self.assertIn(role, empty)
        tm.spawn("recon", "看附件")
        st = tm.status()
        self.assertIn("#0 recon", st)
        self.assertIn("answer", st)

    def test_cancel_all_then_spawn_and_stop_all_closes(self):
        class FakeK:
            def __init__(self):
                self.stopped = 0

            def request_stop(self):
                self.stopped += 1

        tm = _make(self.ws, self.runs)
        fake = FakeK()
        tm._kernels[0] = fake
        self.assertEqual(tm.cancel_all(), 1)
        self.assertEqual(fake.stopped, 1)
        self.assertIn("【recon#0】", tm.spawn("recon", "还能用"))
        tm.stop_all()
        self.assertIn("团队已关闭", tm.spawn("recon", "不行了"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
