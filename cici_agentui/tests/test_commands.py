"""命令表 / 匹配 / 帮助文本（纯函数）。"""
from __future__ import annotations

from agentui.app import COMMANDS, HELP_TEXT, match_commands


def test_match_commands_slash_lists_all_commands():
    sugs = match_commands("/")
    assert [c[0] for c in sugs] == [
        "help", "clear", "restart", "reload", "resume", "step", "multi", "team",
        "ctf", "model", "mcp", "settings", "update", "login", "quit"]
    assert len(sugs) == 15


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


def test_list_runs_sorts_fields_and_limit(tmp_path):
    import json
    import os
    import time
    from agentui.app import list_runs

    runs = tmp_path / "runs"
    runs.mkdir()
    a = runs / "chat-a"
    a.mkdir()
    (a / "transcript.jsonl").write_text(
        json.dumps({"v": 1, "model": "old-model", "kind": "message"}) + "\n",
        encoding="utf-8")
    (a / "summary.json").write_text(json.dumps({
        "model": "deepseek-flash", "challenge": "misc1", "reason": "success",
        "steps": 8, "cost": 0.03,
    }), encoding="utf-8")
    b = runs / "chat-b"
    b.mkdir()
    (b / "transcript.jsonl").write_text(
        json.dumps({"v": 1, "model": "fallback-model", "kind": "message"}) + "\n",
        encoding="utf-8")
    (runs / "not-a-run.txt").write_text("x", encoding="utf-8")
    os.utime(a, (1000, 1000))
    os.utime(b, (2000, 2000))

    out = list_runs(runs)
    assert [x["tag"] for x in out] == ["chat-b", "chat-a"]
    assert out[0]["model"] == "fallback-model"
    assert out[0]["challenge"] is None
    assert out[0]["reason"] is None and out[0]["steps"] is None and out[0]["cost"] is None
    assert out[0]["when"] == time.strftime("%m-%d %H:%M", time.localtime(2000))
    assert out[1]["model"] == "deepseek-flash"
    assert out[1]["challenge"] == "misc1"
    assert out[1]["reason"] == "success" and out[1]["steps"] == 8 and out[1]["cost"] == 0.03
    assert out[1]["when"] == time.strftime("%m-%d %H:%M", time.localtime(1000))
    assert [x["tag"] for x in list_runs(runs, limit=1)] == ["chat-b"]
    assert list_runs(runs / "missing") == []


def test_load_settings_defaults_bad_and_unknown(tmp_path):
    import json
    from agentui import settings
    p = tmp_path / "s.json"
    assert settings.DEFAULTS["team"] is False
    assert settings.load_settings(p) == settings.DEFAULTS
    p.write_text("{bad json", encoding="utf-8")
    assert settings.load_settings(p) == settings.DEFAULTS
    p.write_text("[1, 2, 3]", encoding="utf-8")
    assert settings.load_settings(p) == settings.DEFAULTS
    p.write_text(json.dumps({"self_tools": True, "tools": ["py"], "future": 7}),
                 encoding="utf-8")
    assert settings.load_settings(p) == {
        "self_tools": True, "team": False, "computer_use": False,
        "dev": False, "tips": True, "tools": ["py"], "future": 7}


def test_save_settings_preserves_unknown_and_no_tmp(tmp_path):
    import json
    from agentui import settings
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"self_tools": False, "tools": ["py"], "future": 9}),
                 encoding="utf-8")
    settings.save_settings({"self_tools": True}, p)
    assert json.loads(p.read_text(encoding="utf-8")) == {
        "self_tools": True, "tools": ["py"], "future": 9}
    assert list(tmp_path.glob("*.tmp")) == []
    q = tmp_path / "sub" / "new.json"
    settings.save_settings({"self_tools": True, "tools": ["disasm"]}, q)
    assert json.loads(q.read_text(encoding="utf-8")) == {
        "self_tools": True, "tools": ["disasm"]}


def test_reexec_argv_keeps_original_arguments():
    import sys
    from agentui.__main__ import _reexec_argv
    assert _reexec_argv(["--adapter", "cici", "--backend", "x"]) == [
        sys.executable, "-m", "agentui", "--adapter", "cici", "--backend", "x"]
    assert _reexec_argv([]) == [sys.executable, "-m", "agentui"]


def test_reexec_argv_defaults_to_sys_argv(monkeypatch):
    import sys
    from agentui.__main__ import _reexec_argv
    monkeypatch.setattr(sys, "argv", ["agentui", "--demo", "--title", "t"])
    assert _reexec_argv() == [sys.executable, "-m", "agentui", "--demo", "--title", "t"]


def test_computer_use_setting_default_off(tmp_path):
    from agentui import settings
    assert settings.DEFAULTS["computer_use"] is False
    assert settings.load_settings(tmp_path / "none.json")["computer_use"] is False


def test_reexec_passes_args_via_env(monkeypatch):
    import json, os, sys
    from agentui import __main__ as M
    nasty = ['--adapter', 'cici', '--backend',
             '"D:\\piwork\\ccagent\\.venv\\Scripts\\python.exe" -m cici bridge '
             '--workdir "C:\\Users\\cc\\cici-workspace" --model deepseek-flash']
    monkeypatch.setattr(sys, "argv", ["agentui", *nasty])
    seen = {}

    def fake_execv(path, argv):
        seen["path"], seen["argv"] = path, argv
        raise SystemExit(0)

    monkeypatch.setattr(M.os, "execv", fake_execv)
    monkeypatch.delenv(M.RELOAD_ENV, raising=False)
    try:
        M._reexec()
    except SystemExit:
        pass
    assert seen["argv"] == [sys.executable, "-m", "agentui"]
    assert json.loads(os.environ[M.RELOAD_ENV]) == nasty
    monkeypatch.delenv(M.RELOAD_ENV, raising=False)


def test_main_restores_argv_from_reload_env(monkeypatch, capsys):
    import json, os
    from agentui import __main__ as M
    monkeypatch.setenv(M.RELOAD_ENV, json.dumps(["--print-protocol"]))
    assert M.main() == 0
    out = capsys.readouterr().out
    assert out.strip()                                     # --print-protocol 有输出 = 参数被还原
    assert M.RELOAD_ENV not in os.environ                  # 取出即清
