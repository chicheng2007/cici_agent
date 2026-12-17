"""OpenAILLM 的 HTTP 层 fuzz：本地假服务器随机返回畸形响应。

不变量只有一条：chat() 要么返回 dict，要么抛 LLMError。
JSONDecodeError / UnicodeDecodeError / TypeError / ConnectionResetError 都不许逃出去——
内核的「模型异常退避重试后降级」完全建立在 LLMError 上。

跑法：
    python3 scripts/fuzz_http.py 120
"""
import gzip
import http.server
import json
import random
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici.core.llm import LLMError, OpenAILLM

MODES = [
    "ok",                 # 正常 200
    "ok_no_usage",        # 200 无 usage
    "ok_usage_list",      # usage 是 list
    "ok_msg_str",         # choices[0].message 是字符串
    "ok_msg_null",        # choices[0].message 是 null
    "ok_no_choices",      # 无 choices
    "ok_choices_empty",   # choices: []
    "ok_choices_dict",    # choices 是 dict
    "top_array",          # 顶层是 JSON 数组
    "top_string",         # 顶层是 JSON 字符串
    "top_null",           # 顶层是 null
    "html",               # 200 + HTML
    "bad_bytes",          # 200 + 非 UTF-8 字节
    "gzip_no_header",     # 200 + gzip 字节但不声明
    "gzip_header",        # 200 + gzip 字节并声明
    "truncated_body",     # 声明 500 字节只发 10 字节
    "reset",              # 读到一半断开
    "empty_body",         # 200 + 空 body
    "huge",               # 200 + 5MB padding
    "http_400",
    "http_401",
    "http_404",
    "http_429",
    "http_500",
    "http_502",
    "slow",               # 超时才回
]


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        mode = self.server.rng.choice(MODES)
        self.server.modes.append(mode)
        body = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "好"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
        }).encode()

        if mode == "slow":
            import time
            time.sleep(2.5)
        if mode == "ok_no_usage":
            body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "好"}}]}).encode()
        elif mode == "ok_usage_list":
            body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "好"}}],
                               "usage": []}).encode()
        elif mode == "ok_msg_str":
            body = json.dumps({"choices": [{"message": "不是对象"}]}).encode()
        elif mode == "ok_msg_null":
            body = json.dumps({"choices": [{"message": None}]}).encode()
        elif mode == "ok_no_choices":
            body = json.dumps({"usage": {}}).encode()
        elif mode == "ok_choices_empty":
            body = json.dumps({"choices": []}).encode()
        elif mode == "ok_choices_dict":
            body = json.dumps({"choices": {"0": {"message": {}}}}).encode()
        elif mode == "top_array":
            body = b"[1, 2, 3]"
        elif mode == "top_string":
            body = b'"just a string"'
        elif mode == "top_null":
            body = b"null"
        elif mode == "html":
            body = b"<html><body>502 Bad Gateway</body></html>"
        elif mode == "bad_bytes":
            body = b'{"choices": [{"message": {"content": "\xff\xfe"}}]}'
        elif mode == "gzip_no_header":
            body = gzip.compress(body)
        elif mode == "gzip_header":
            body = gzip.compress(body)
        elif mode == "empty_body":
            body = b""

        if mode.startswith("http_"):
            code = int(mode.split("_")[1])
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(200)
        if mode == "gzip_header":
            self.send_header("Content-Encoding", "gzip")
        if mode == "truncated_body":
            self.send_header("Content-Length", "500")
            self.end_headers()
            self.wfile.write(body[:10])
            self.close_connection = True
            return
        if mode == "reset":
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body[:5])
            self.wfile.flush()
            try:
                self.connection.shutdown(2)
            except OSError:
                pass
            self.close_connection = True
            return
        if mode == "huge":
            body = body + b" " * (5 * 1024 * 1024)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


def main(rounds=120):
    srv = Server(("127.0.0.1", 0), Handler)
    srv.rng = random.Random(2024)
    srv.modes = []
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    llm = OpenAILLM(base_url=f"http://127.0.0.1:{port}", api_key="k", model="m", timeout=1)
    escapes = {}
    ok = 0
    llerr = 0
    for i in range(rounds):
        try:
            msg = llm.chat([{"role": "user", "content": "hi"}], [])
            if not isinstance(msg, dict):
                escapes.setdefault(("type", f"返回 {type(msg).__name__} 而不是 dict"), []).append(srv.modes[-1])
            else:
                ok += 1
        except LLMError:
            llerr += 1
        except Exception as e:
            escapes.setdefault((type(e).__name__, str(e)[:90]), []).append(srv.modes[-1])
    srv.shutdown()

    print(f"跑了 {rounds} 次：正常 {ok}，LLMError {llerr}，逃逸 {sum(len(v) for v in escapes.values())}\n")
    for (kind, detail), modes in sorted(escapes.items(), key=lambda x: -len(x[1])):
        print(f"[{kind}] x{len(modes)}  modes={sorted(set(modes))}\n    {detail}")
    return escapes


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 120)
