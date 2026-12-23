"""win_host 单测：假进程注入，不碰真 PowerShell。"""
from __future__ import annotations

import io
import json
import queue
import unittest
from unittest import mock

from cici.tools import win_host


class FakeStdout:
    def __init__(self) -> None:
        self.q: queue.Queue = queue.Queue()
        self.ended = False

    def push(self, line: str) -> None:
        if not self.ended:
            self.q.put(line)

    def end(self) -> None:
        if not self.ended:
            self.ended = True
            self.q.put(None)

    def __iter__(self):
        while True:
            x = self.q.get()
            if x is None:
                return
            yield x


class FakeStdin:
    def __init__(self, proc: "FakeProc") -> None:
        self.proc = proc
        self.closed = False
        self.lines: list[str] = []

    def write(self, s: str) -> int:
        self.lines.append(s)
        for ln in s.splitlines():
            if ln.strip():
                self.proc.handle(json.loads(ln))
        return len(s)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class FakeProc:
    def __init__(self, handler=None, ready: bool = True) -> None:
        self.handler = handler
        self.stdout = FakeStdout()
        self.stdin = FakeStdin(self)
        self.stderr = io.StringIO()
        self.requests: list[dict] = []
        self.terminated = False
        self.killed = False
        self._alive = True
        if ready:
            self.stdout.push('{"type":"ready","protocol":1,"pid":1}\n')

    def handle(self, req: dict) -> None:
        self.requests.append(req)
        if self.handler is None:
            return
        out = self.handler(self, req)
        if out is None:
            return
        items = out if isinstance(out, list) else [out]
        for it in items:
            line = it if isinstance(it, str) else json.dumps(it)
            self.stdout.push(line if line.endswith("\n") else line + "\n")

    def die(self) -> None:
        self._alive = False
        self.stdout.end()

    def terminate(self) -> None:
        self.terminated = True
        self._alive = False
        self.stdout.end()

    def kill(self) -> None:
        self.killed = True
        self._alive = False
        self.stdout.end()

    def wait(self, timeout=None) -> int:
        return 0

    def poll(self):
        return None if self._alive else 1


def _echo(result=None):
    def handler(proc, req):
        return {"id": req["id"], "ok": True, "result": result if result is not None else {}}
    return handler


class TestWinHost(unittest.TestCase):
    def setUp(self) -> None:
        p = mock.patch.object(win_host, "IS_WIN", True)
        p.start()
        self.addCleanup(p.stop)

    def test_ready_then_request_roundtrip(self):
        proc = FakeProc(_echo({"windows": [{"hwnd": 11, "title": "A"}]}))
        cmd_seen = []

        def factory(cmd, **kw):
            cmd_seen.append(cmd)
            return proc

        host = win_host.WinHost(popen_factory=factory, idle_close=0)
        res = host.request("list")
        self.assertEqual(res, {"windows": [{"hwnd": 11, "title": "A"}]})
        self.assertEqual(len(proc.requests), 1)
        req = proc.requests[0]
        self.assertEqual(req, {"id": 1, "op": "list", "args": {}})
        self.assertIn("-Persistent", cmd_seen[0])
        self.assertIn("-Sta", cmd_seen[0])
        self.assertTrue(any(str(x).endswith("win_uia_host.ps1") for x in cmd_seen[0]))
        host.close()

    def test_noise_and_out_of_order_lines_skipped(self):
        def handler(proc, req):
            rid = req["id"]
            return [
                "not json\n",
                "\n",
                '{"type":"other"}\n',
                {"id": rid + 50, "ok": True, "result": {"stale": 1}},
                {"id": rid, "ok": True, "result": {"ok": 2}},
            ]

        proc = FakeProc(handler)
        host = win_host.WinHost(popen_factory=lambda cmd, **kw: proc, idle_close=0)
        self.assertEqual(host.request("tree", {"hwnd": 5}), {"ok": 2})
        host.close()

    def test_ok_false_raises_winerror(self):
        def handler(proc, req):
            return {"id": req["id"], "ok": False, "error": "WCU_E_OP: unknown op x"}

        proc = FakeProc(handler)
        host = win_host.WinHost(popen_factory=lambda cmd, **kw: proc, idle_close=0)
        with self.assertRaises(win_host.WinError) as cm:
            host.request("what")
        self.assertIn("WCU_E_OP", str(cm.exception))
        host.close()

    def test_timeout_kills_restarts_and_process_death_retries_once(self):
        procs: list[FakeProc] = []

        def handler(proc, req):
            if req["op"] == "slow":
                return None
            return {"id": req["id"], "ok": True, "result": {"op": req["op"]}}

        def factory(cmd, **kw):
            p = FakeProc(handler)
            procs.append(p)
            return p

        host = win_host.WinHost(popen_factory=factory, timeout=0.15, idle_close=0)
        with self.assertRaises(win_host.WinError) as cm:
            host.request("slow")
        self.assertIn("超时", str(cm.exception))
        self.assertEqual(len(procs), 2)          # 杀掉并重启
        self.assertTrue(procs[0].terminated or procs[0].killed)
        self.assertEqual(host.request("list"), {"op": "list"})
        host.close()

        # 进程死了（stdout EOF）→ 自动重启一次再重试同一请求
        dead_procs: list[FakeProc] = []

        def handler2(proc, req):
            if proc is dead_procs[0]:
                proc.die()
                return None
            return {"id": req["id"], "ok": True, "result": {"retried": req["op"]}}

        def factory2(cmd, **kw):
            p = FakeProc(handler2)
            dead_procs.append(p)
            return p

        host2 = win_host.WinHost(popen_factory=factory2, timeout=0.5, idle_close=0)
        self.assertEqual(host2.request("list"), {"retried": "list"})
        self.assertEqual(len(dead_procs), 2)
        host2.close()

    def test_non_windows_raises_unsupported(self):
        with mock.patch.object(win_host, "IS_WIN", False):
            with self.assertRaises(win_host.WinUnsupported):
                win_host.WinHost()
            with self.assertRaises(win_host.WinUnsupported):
                win_host.get_host()

    def test_close_then_request_restarts(self):
        procs: list[FakeProc] = []

        def factory(cmd, **kw):
            p = FakeProc(_echo({"n": len(procs) + 1}))
            procs.append(p)
            return p

        host = win_host.WinHost(popen_factory=factory, idle_close=0)
        self.assertEqual(host.request("list"), {"n": 1})
        host.close()
        self.assertTrue(procs[0].stdin.closed)
        self.assertTrue(procs[0].terminated or procs[0].killed)
        host.close()                              # 幂等
        self.assertEqual(host.request("list"), {"n": 2})
        self.assertEqual(len(procs), 2)
        host.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
