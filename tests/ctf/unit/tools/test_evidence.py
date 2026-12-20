"""elf_evidence 工具测试：vendored pwnkit 证据层的接线验证。"""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "ctf"))

from cici.tools import build


def _mini_elf64(e_type: int = 2) -> bytes:
    """最小可解析 ELF64：只有 ELF header，无 phdr/shdr。"""
    ehdr = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"\x00" * 8
    ehdr += struct.pack("<HHIQQQIHHHHHH",
                        e_type, 62, 1, 0x401000, 64, 0, 0, 64, 56, 0, 64, 0, 0)
    return ehdr


class EvidenceCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.work = self.root / "work"
        self.art = self.work / ".cici-artifacts"
        self.work.mkdir()
        self.specs, self.dispatch = build(self.work, self.art, tools=["elf_evidence"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def names(self) -> set[str]:
        return {s["function"]["name"] for s in self.specs}


class TestRegistration(EvidenceCase):
    def test_registered(self):
        self.assertIn("elf_evidence", self.names())

    def test_spec_shape(self):
        spec = next(s for s in self.specs if s["function"]["name"] == "elf_evidence")
        fn = spec["function"]
        self.assertEqual(spec["type"], "function")
        self.assertIn("description", fn)
        params = fn["parameters"]
        self.assertEqual(params["properties"].keys() & {"path"}, {"path"})
        self.assertEqual(params.get("required"), ["path"])


class TestProbe(EvidenceCase):
    def setUp(self) -> None:
        super().setUp()
        self.bin_path = self.work / "mini"
        self.bin_path.write_bytes(_mini_elf64())

    def _artifact_json(self, out: str) -> dict:
        # [PI-ALIGN] 输出上限 50KB：小 JSON 直接内联，超限才落 artifact
        marker = "\u2550" * 3 + " end " + "\u2550" * 3
        parts = out.split(marker)
        if len(parts) >= 3:
            candidate = parts[1].strip()
            if candidate.startswith("{"):
                return json.loads(candidate)
        arts = list(self.art.glob("*elf_evidence*"))
        self.assertEqual(len(arts), 1)
        self.assertIn(arts[0].name, out)
        return json.loads(arts[0].read_text(encoding="utf-8"))

    def test_facts(self):
        out = self.dispatch("elf_evidence", {"path": "mini"})
        data = self._artifact_json(out)
        facts = {f["key"]: f for f in data["facts"]}
        self.assertEqual(data["target"], "mini")
        self.assertEqual(facts["elf.kind"]["value"], "executable")
        self.assertEqual(facts["elf.class"]["value"], "ELF64")
        self.assertTrue(facts["prot.nx"]["value"])
        self.assertFalse(facts["prot.pie"]["value"])
        self.assertIn("file.sha256", facts)
        # 结构化字段齐全
        for key in ("unknowns", "hypotheses", "errors"):
            self.assertIsInstance(data[key], list)

    def test_missing_file(self):
        out = self.dispatch("elf_evidence", {"path": "nope"})
        self.assertIn("不存在", out)

    def test_outside_workspace_rejected(self):
        outside = self.root / "secret"
        outside.write_bytes(_mini_elf64())
        out = self.dispatch("elf_evidence", {"path": "../secret"})
        # resolve 的越界/拒绝信息都会进结果，绝不能是正常 JSON payload
        self.assertNotIn('"facts"', out)

    def test_missing_arg(self):
        out = self.dispatch("elf_evidence", {})
        self.assertIn("path", out)


class TestDumpBranch(EvidenceCase):
    def test_large_payload_dumps_to_artifact(self):
        import cici.tools.evidence as ev_mod
        self.bin = self.work / "mini"
        self.bin.write_bytes(_mini_elf64())
        orig = ev_mod.DUMP_THRESHOLD
        ev_mod.DUMP_THRESHOLD = 10          # 强制走落盘分支
        try:
            out = self.dispatch("elf_evidence", {"path": "mini"})
        finally:
            ev_mod.DUMP_THRESHOLD = orig
        artifacts = list(self.art.glob("*elf-evidence*"))
        self.assertEqual(len(artifacts), 1)
        payload = json.loads(artifacts[0].read_text(encoding="utf-8"))
        self.assertIn("facts", payload)
        # 返回值里给的是摘要 + 落盘路径，不是全量 JSON
        self.assertNotIn('"hypotheses"', out)


if __name__ == "__main__":
    unittest.main()
