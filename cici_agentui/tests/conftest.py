"""测试默认关闭启动时的更新检查（避免每个用例都去跑 git fetch）。"""
import pytest


@pytest.fixture(autouse=True)
def _disable_update_check(monkeypatch):
    monkeypatch.setenv("AGENTUI_NO_UPDATE_CHECK", "1")
