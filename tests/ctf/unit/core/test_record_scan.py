"""record.py 流式改造（v0.52.1）：_scan_metadata / _safe_int / Recorder 继承高水位。"""
import json
import unittest

from cici.core.record import Recorder, _meta_of, _safe_int, _scan_metadata, read_events


def _row(seq, epoch=0, run_id="r1", model="m1", kind="message", data=None):
    return {"v": 1, "run_id": run_id, "model": model, "epoch": epoch,
            "seq": seq, "step": 1, "t": 0.0, "kind": kind, "data": data or {}}


def _write(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestScanMetadata(unittest.TestCase):
    def test_scan_metadata_matches_full_scan(self):
        """只扫高水位的结果必须与全量 read_events 重算一致（含坏行/非 dict/多 run_id）。"""
        import tempfile
        from pathlib import Path
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        p = Path(td.name) / "t.jsonl"
        lines = [
            "{bad json",                                   # 坏行
            json.dumps([1, 2, 3]),                         # 非 dict
            json.dumps(_row(3, epoch=1, run_id="r1", model="m1")),
            "",
            json.dumps(_row(1, epoch=0, run_id="r1", model="m1")),
            json.dumps(_row(9, epoch=2, run_id="r2", model="m2")),   # 第二条 run_id 不覆盖 meta
            json.dumps({"v": 1, "run_id": "r1", "seq": "7", "epoch": "x"}),  # 坏数值
        ]
        _write(p, lines)
        rows = read_events(p)
        meta, max_epoch, max_seq = _scan_metadata(p)
        self.assertEqual(meta, _meta_of(rows))
        self.assertEqual(meta.get("model"), "m1")          # 取第一条有 run_id 的行
        self.assertEqual(max_seq, 9)                       # "7" 也算数，但被 9 盖过
        self.assertEqual(max_epoch, 2)                     # "x" → 0，最大是 2

    def test_scan_metadata_missing_and_safe_int(self):
        from pathlib import Path
        self.assertEqual(_scan_metadata(Path("/nonexistent/none.jsonl")), ({}, 0, 0))
        self.assertEqual(_safe_int("x"), 0)
        self.assertEqual(_safe_int(None), 0)
        self.assertEqual(_safe_int("7"), 7)
        self.assertEqual(_safe_int(3.9), 3)
        self.assertEqual(_safe_int(object(), default=5), 5)

    def test_recorder_inherits_marks_from_existing_file(self):
        """续写已有 transcript：run_id / model / epoch 继承，seq 接着最大号 +1。"""
        import tempfile
        from pathlib import Path
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        p = Path(td.name) / "t.jsonl"
        with Recorder(p, model="m1") as rec1:
            rec1.append("message", 1, {"role": "user", "content": "hi"})
            rec1.append("message", 1, {"role": "assistant", "content": "yo"})
            run_id, last_seq, epoch = rec1.run_id, rec1.seq, rec1.epoch
        with Recorder(p) as rec2:
            self.assertEqual(rec2.run_id, run_id)
            self.assertEqual(rec2.model, "m1")
            self.assertEqual(rec2.epoch, epoch)
            self.assertEqual(rec2.seq, last_seq)
            rec2.append("message", 2, {"role": "user", "content": "again"})
        rows = read_events(p)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2]["seq"], last_seq)
        self.assertEqual(rows[2]["run_id"], run_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
