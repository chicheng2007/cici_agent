"""命令表 / 匹配 / 帮助文本（纯函数）。"""
from __future__ import annotations

from agentui.app import COMMANDS, HELP_TEXT, match_commands


def test_match_commands_slash_lists_all_commands():
    sugs = match_commands("/")
    assert [c[0] for c in sugs] == [
        "help", "clear", "restart", "resume", "step", "multi", "update", "login", "quit"]
    assert len(sugs) == 9


def test_match_commands_prefix_and_non_command():
    assert [c[0] for c in match_commands("/st")] == ["step"]
    assert [c[0] for c in match_commands("/lo")] == ["login"]
    assert [c[0] for c in match_commands("/HE")] == ["help"]
    assert match_commands("hi") == []
    assert match_commands("/step ") == []
    assert match_commands("/nope") == []
    assert "login" in [c[0] for c in COMMANDS]


def test_suggest_window():
    from agentui.app import SUGGEST_VISIBLE, suggest_window
    assert suggest_window(9, 8, SUGGEST_VISIBLE) == (3, 6)
    assert suggest_window(9, 0, SUGGEST_VISIBLE) == (0, 6)
    assert suggest_window(9, 3, SUGGEST_VISIBLE) == (0, 6)
    assert suggest_window(3, 2, SUGGEST_VISIBLE) == (0, 3)
    assert suggest_window(0, 0, SUGGEST_VISIBLE) == (0, 0)


def test_help_text_generated_from_commands():
    for name, _args, _desc in COMMANDS:
        assert f"/{name}" in HELP_TEXT
    assert "[blue]" in HELP_TEXT


def test_platform_for_model_official_keys_win():
    from agentui.app import platform_for_model
    assert platform_for_model("glm-5.4", {"GLM_API_KEY": "x"}) == "glm"
    assert platform_for_model("glm-5.4", {}) == "bailian"
    assert platform_for_model("kimi-k3.1-pro", {"KIMI_API_KEY": "x"}) == "kimi"
    assert platform_for_model("kimi-k3.1-pro", {}) == "bailian"
    assert platform_for_model("MiniMax-M4", {"MINIMAX_API_KEY": "x"}) == "minimax"
    assert platform_for_model("x", {"CICI_BASE_URL": "https://x/v1"}) == "custom"
    assert platform_for_model("", {}) == ""
