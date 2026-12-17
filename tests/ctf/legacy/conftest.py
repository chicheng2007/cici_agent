"""外部分析报告的 373 项穷尽测试（2026-12-08），跑在 cici.core 上。

来源：future/fix/cici-core-test-suite/分析报告.md
运行：pytest tests_legacy -q
"""

# 共享测试基础设施：路径注入、mock LLM / HTTP 工具、fixture。
import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3] / "ctf"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cici.core import MockLLM  # noqa: E402


class FakeHTTPResponse:
    """模拟 urllib.request.urlopen 返回的上下文管理器。"""

    def __init__(self, payload: dict | str):
        self._raw = payload if isinstance(payload, str) else json.dumps(payload)

    def read(self) -> bytes:
        return self._raw.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http_error(code: int, body: bytes = b'{"error":"x"}'):
    import urllib.error
    return urllib.error.HTTPError(
        "http://mock/chat/completions", code, "err", {}, io.BytesIO(body)
    )


class RaisingLLM:
    """可配置第 N 次调用抛错的 LLM，用于重试/降级测试。"""

    def __init__(self, schedule: list, model: str = "raising"):
        """schedule: 每项为 dict(正常返回) 或 Exception 实例。"""
        self.schedule = list(schedule)
        self.model = model
        self.calls = 0

    def chat(self, messages, tools):
        i = self.calls
        self.calls += 1
        item = self.schedule[min(i, len(self.schedule) - 1)]
        if isinstance(item, Exception):
            raise item
        return dict(item)


@pytest.fixture
def no_sleep(monkeypatch):
    """把所有 time.sleep 变成 no-op，加速退避相关测试。"""
    import time as _time
    monkeypatch.setattr(_time, "sleep", lambda *_: None)
