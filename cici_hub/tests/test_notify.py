from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from cici_hub.notify import Notifier


def test_disabled_notifier_records_but_sends_nothing():
    n = Notifier()
    assert n.enabled is False
    n.send({"event": "answer"})
    assert n.sent()[-1]["event"] == "answer"
    assert n._threads == []          # 没起任何发送线程


def test_cmd_notifier_pipes_json_to_stdin(tmp_path):
    out = tmp_path / "got.json"
    rec = tmp_path / "rec.py"
    rec.write_text(
        "import sys, pathlib\n"
        "pathlib.Path(sys.argv[1]).write_text(sys.stdin.read(), encoding='utf-8')\n"
        "open(sys.argv[2], 'w', encoding='utf-8').write(__import__('os').environ.get('CICI_HUB_EVENT', ''))\n",
        encoding="utf-8")
    envfile = tmp_path / "event.txt"
    import sys
    n = Notifier(cmd=f"{sys.executable} {rec} {out} {envfile}")
    assert n.enabled
    n.send({"event": "answer", "session": "s1", "answer": "flag{x}"})
    n.join(5.0)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["event"] == "answer" and payload["answer"] == "flag{x}"
    assert "ts" in payload
    assert envfile.read_text(encoding="utf-8") == "answer"
    assert n.sent()[-1]["event"] == "answer"


def test_webhook_notifier_posts_json():
    got: list[dict] = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length).decode("utf-8", "replace")
            got.append({"path": self.path, "body": json.loads(body),
                        "ctype": self.headers.get("Content-Type")})
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            return

    srv = HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        n = Notifier(webhook=f"http://127.0.0.1:{port}/hook")
        n.send({"event": "job_done", "job": "j1", "state": "done"})
        deadline = time.time() + 5
        while time.time() < deadline and not got:
            time.sleep(0.02)
        assert got, "webhook 没收到"
        assert got[0]["path"] == "/hook"
        assert got[0]["body"]["event"] == "job_done" and got[0]["body"]["job"] == "j1"
        assert "application/json" in got[0]["ctype"]
        n.join(2.0)
    finally:
        srv.shutdown()
        srv.server_close()
