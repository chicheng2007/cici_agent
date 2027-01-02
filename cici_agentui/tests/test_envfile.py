"""ctf/.env 文本读写：parse / set_var / read_configured / write_var。"""
from __future__ import annotations

from agentui import envfile


def test_parse_basic():
    text = "# comment\nA=1\nB = two=2\n\nnot a kv\n# C=3\n"
    assert envfile.parse(text) == {"A": "1", "B": "two=2"}


def test_set_var_replaces_without_touching_comments():
    text = ("# HEADER\n"
            "# DEEPSEEK_API_KEY=sk-old\n"
            "DEEPSEEK_API_KEY=sk-new\n"
            "  OTHER = 1\n")
    out = envfile.set_var(text, "DEEPSEEK_API_KEY", "sk-final")
    assert "DEEPSEEK_API_KEY=sk-final" in out
    assert "# DEEPSEEK_API_KEY=sk-old" in out      # 注释行不动
    assert "DEEPSEEK_API_KEY=sk-new" not in out
    assert "  OTHER = 1" in out
    assert out.startswith("# HEADER")

    out2 = envfile.set_var("  A = old\nB=2\n", "A", "new")
    assert out2 == "A=new\nB=2\n"


def test_set_var_appends_when_missing():
    out = envfile.set_var("A=1\n", "CICI_MODEL", "qwen4-max")
    assert out == "A=1\nCICI_MODEL=qwen4-max\n"
    assert envfile.set_var("", "A", "b\nc") == "A=bc\n"


def test_read_and_write_configured(tmp_path):
    p = tmp_path / ".env"
    assert envfile.read_configured(p) == {}
    envfile.write_var("DEEPSEEK_API_KEY", "sk-abc", p)
    text = p.read_text(encoding="utf-8")
    assert text.startswith(envfile.ENV_HEADER)
    assert envfile.read_configured(p) == {"DEEPSEEK_API_KEY": "sk-abc"}
    envfile.write_var("CICI_MODEL", "deepseek-flash", p)
    assert envfile.read_configured(p) == {
        "DEEPSEEK_API_KEY": "sk-abc", "CICI_MODEL": "deepseek-flash"}


def test_is_placeholder():
    for bad in ("", "  ", "sk-xxxxxxxx", "sk-xxx", "xxx", "changeme",
                "xxxx", "0000", "----", "<your-key>", "your-api-key",
                "sk-xxxx999", "replace-me"):
        assert envfile.is_placeholder(bad) is True, bad
    for good in ("sk-abc123def456", "sk-testkey123", "sk-custom-123456"):
        assert envfile.is_placeholder(good) is False, good


def test_atomic_0600_delete_var_and_write_vars(tmp_path):
    import os
    import stat
    p = tmp_path / ".env"
    envfile.write_var("DEEPSEEK_API_KEY", "sk-abc123456", p)
    if os.name != "nt":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
    envfile.write_vars({"CICI_MODEL": "m1", "CICI_BASE_URL": "https://x/v1"},
                       deletes=("DEEPSEEK_API_KEY",), path=p)
    assert envfile.read_configured(p) == {"CICI_MODEL": "m1", "CICI_BASE_URL": "https://x/v1"}
    assert [x.name for x in tmp_path.iterdir()] == [".env"]      # 无 .tmp 残留
    assert envfile.delete_var("# c\nA=1\nB=2\n", "A") == "# c\nB=2\n"
    assert envfile.delete_var("A=1\n", "NOPE") == "A=1\n"
