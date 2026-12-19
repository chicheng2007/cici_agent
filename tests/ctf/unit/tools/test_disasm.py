"""disasm 工具：后端降级链、ELF arch 自动识别、参数错误。"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cici.tools import OPTIONAL_TOOLS, build
from cici.tools import disasm as disasm_mod

SAMPLE_RISCV = bytes.fromhex("130101006f000000")


class DisasmCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.work = self.root / "work"
        self.art = self.work / ".cici-artifacts"
        self.work.mkdir()
        self.specs, self.dispatch = build(self.work, self.art, tools=["disasm"])
        self.sample = self.work / "code.bin"
        self.sample.write_bytes(SAMPLE_RISCV)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def d(self, args: dict) -> str:
        return self.dispatch("disasm", args)

    def names(self) -> set[str]:
        return {s["function"]["name"] for s in self.specs}


class TestRegistration(DisasmCase):
    def test_only_when_enabled(self):
        self.assertIn("disasm", self.names())
        self.assertIn("disasm", OPTIONAL_TOOLS)
        specs, _ = build(self.work, self.art, tools=[])
        base = {s["function"]["name"] for s in specs}
        self.assertNotIn("disasm", base)
        self.assertEqual(base, {"exec", "read_file", "write_file", "list_dir"})

    def test_spec_shape(self):
        spec = next(s for s in self.specs if s["function"]["name"] == "disasm")
        fn = spec["function"]
        self.assertEqual(spec["type"], "function")
        params = fn["parameters"]
        self.assertEqual(params.get("required"), ["path"])
        props = params["properties"]
        self.assertEqual(set(props), {"path", "arch", "start", "size", "limit"})
        self.assertIn("auto", props["arch"]["enum"])
        self.assertIn("riscv64", props["arch"]["enum"])


class TestRiscv(DisasmCase):
    def test_riscv64_sample(self):
        out = self.d({"path": "code.bin", "arch": "riscv64"})
        self.assertIn("exit=0", out)
        self.assertIn("backend=", out)
        self.assertIn("arch=riscv64", out)
        self.assertIn("mv sp, sp", out)
        self.assertIn("j 0", out)
        self.assertIn("2 条指令", out)

    def test_fallback_to_llvm_mc(self):
        if shutil.which("llvm-mc") is None:
            self.skipTest("环境里没有 llvm-mc")
        with mock.patch.object(disasm_mod, "_try_capstone", return_value=None):
            out = self.d({"path": "code.bin", "arch": "riscv64"})
        self.assertIn("backend=llvm-mc", out)
        self.assertIn("mv sp, sp", out)
        self.assertIn("j 0", out)

    def test_all_backends_fail_message(self):
        with mock.patch.object(disasm_mod, "_try_capstone", return_value=None), \
             mock.patch.object(disasm_mod, "_try_llvm_mc", return_value=([], "mock-mc")), \
             mock.patch.object(disasm_mod, "_try_llvm_objdump", return_value=([], "mock-objdump")), \
             mock.patch.object(disasm_mod, "_try_objdump", return_value=([], "mock-gnu")):
            out = self.d({"path": "code.bin", "arch": "riscv64"})
        self.assertIn("exit=1", out)
        self.assertIn("试了 capstone / llvm-mc / llvm-objdump / objdump", out)
        self.assertIn("mock-mc", out)
        self.assertIn("exec(wsl=true)", out)


class TestAutoElf(DisasmCase):
    def test_auto_elf_detects_x86_64(self):
        src = Path(__file__).resolve().parents[4] / "ctf" / "challenges" / "misc11" / "vuln"
        shutil.copyfile(src, self.work / "vuln")
        out = self.d({"path": "vuln", "arch": "auto"})
        self.assertIn("exit=0", out)
        self.assertIn("backend=", out)
        self.assertIn("arch=x86_64", out)
        self.assertIn("条指令", out)
        self.assertNotIn("0 条指令", out)

    def test_auto_raw_rejected(self):
        out = self.d({"path": "code.bin", "arch": "auto"})
        self.assertIn("exit=1", out)
        self.assertIn("只对 ELF 有效", out)


class TestOptions(DisasmCase):
    def test_hex_start_and_size(self):
        out = self.d({"path": "code.bin", "arch": "riscv64", "start": "0x4", "size": "4"})
        self.assertIn("@0x4 +0x4", out)
        self.assertIn("j 0", out)
        self.assertNotIn("mv sp, sp", out)

    def test_limit_one(self):
        out = self.d({"path": "code.bin", "arch": "riscv64", "limit": 1})
        self.assertIn("1 条指令", out)
        self.assertIn("mv sp, sp", out)
        self.assertNotIn("j 0", out)


class TestErrors(DisasmCase):
    def test_unknown_arch(self):
        out = self.d({"path": "code.bin", "arch": "mips"})
        self.assertIn("exit=1", out)
        self.assertIn("未知 arch", out)

    def test_empty_file(self):
        (self.work / "empty.bin").write_bytes(b"")
        out = self.d({"path": "empty.bin", "arch": "x86_64"})
        self.assertIn("exit=1", out)
        self.assertIn("文件为空", out)

    def test_path_escape(self):
        out = self.d({"path": "../outside.bin", "arch": "x86_64"})
        self.assertIn("exit=1", out)
        self.assertIn("路径越界", out)

    def test_limit_zero(self):
        out = self.d({"path": "code.bin", "arch": "riscv64", "limit": 0})
        self.assertIn("exit=1", out)
        self.assertIn("limit 必须 >= 1", out)

    def test_bad_start(self):
        out = self.d({"path": "code.bin", "arch": "riscv64", "start": "zzz"})
        self.assertIn("exit=1", out)
        self.assertIn("start 不是合法整数", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
