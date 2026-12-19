"""命令表 / 匹配 / 帮助文本（纯函数）。"""
from __future__ import annotations

from agentui.app import COMMANDS, HELP_TEXT, match_commands


def test_match_commands_slash_lists_all_commands():
    sugs = match_commands("/")
    assert [c[0] for c in sugs] == ["help", "clear", "restart", "step", "update", "login", "quit"]
    assert len(sugs) == 7


def test_match_commands_prefix_and_non_command():
    assert [c[0] for c in match_commands("/st")] == ["step"]
    assert [c[0] for c in match_commands("/lo")] == ["login"]
    assert [c[0] for c in match_commands("/HE")] == ["help"]
    assert match_commands("hi") == []
    assert match_commands("/step ") == []
    assert match_commands("/nope") == []
    assert "login" in [c[0] for c in COMMANDS]


def test_help_text_generated_from_commands():
    for name, _args, _desc in COMMANDS:
        assert f"/{name}" in HELP_TEXT
    assert "[blue]" in HELP_TEXT
