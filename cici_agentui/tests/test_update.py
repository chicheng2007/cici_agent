"""更新检测单测：git_pull / git_check_update 三态 / remote_version / _check_update。"""
from __future__ import annotations

import asyncio
import os
import subprocess

import agentui.app as app_mod
from agentui.adapters import DemoBackend
from agentui.app import (
    AgentUI, git_check_update, git_pull, local_ctf_version, remote_version,
)
from agentui.widgets import HistoryInput


def _git(cwd, *args):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)
    assert r.returncode == 0, f"git {args} failed: {r.stderr}"
    return r.stdout


def _commit(cwd, filename: str, content: str, message: str) -> None:
    (cwd / filename).write_text(content, encoding="utf-8")
    _git(cwd, "add", "-A")
    _git(cwd, "commit", "-m", message)


def _make_upstream(tmp_path):
    up = tmp_path / "up.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(up)],
                   check=True, capture_output=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", str(up), str(seed)], check=True, capture_output=True)
    _git(seed, "checkout", "-b", "main")
    _commit(seed, "a.txt", "one\n", "init")
    _git(seed, "push", "-u", "origin", "main")
    return up


def test_git_pull_ok_and_up_to_date(tmp_path):
    up = _make_upstream(tmp_path)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", str(up), str(work)], check=True, capture_output=True)
    other = tmp_path / "other"
    subprocess.run(["git", "clone", str(up), str(other)], check=True, capture_output=True)
    _commit(other, "b.txt", "two\n", "second")
    _git(other, "push", "origin", "main")

    ok, out = git_pull(str(work))
    assert ok is True, out
    assert (work / "b.txt").read_text(encoding="utf-8") == "two\n"
    ok, out = git_pull(str(work))
    assert ok is True, out
    assert "up to date" in out.lower() or out == "", out


def test_git_pull_non_repo_fails(tmp_path):
    ok, out = git_pull(str(tmp_path))
    assert ok is False
    assert out


def test_git_check_update_states_and_no_upstream_ls_remote(tmp_path):
    up = _make_upstream(tmp_path)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", str(up), str(work)], check=True, capture_output=True)
    assert git_check_update(str(work)) == ("current", 0, "")

    other = tmp_path / "other"
    subprocess.run(["git", "clone", str(up), str(other)], check=True, capture_output=True)
    _commit(other, "b.txt", "two\n", "second")
    _git(other, "push", "origin", "main")

    assert git_check_update(str(work)) == ("behind", 1, "")
    # fetch 不 pull：再查一次仍然落后，直到 git_pull 同步 HEAD
    assert git_check_update(str(work)) == ("behind", 1, "")
    ok, out = git_pull(str(work))
    assert ok is True, out
    assert git_check_update(str(work)) == ("current", 0, "")

    # 无 upstream 分支：ls-remote origin HEAD 与本地 HEAD 比较
    _git(work, "checkout", "-b", "local")
    assert git_check_update(str(work)) == ("current", 0, "")
    _commit(other, "c.txt", "three\n", "third")
    _git(other, "push", "origin", "main")
    assert git_check_update(str(work)) == ("behind", 1, "ls-remote")


def test_git_check_update_errors(tmp_path, monkeypatch):
    # 非 git 目录
    status, n, detail = git_check_update(str(tmp_path))
    assert (status, n) == ("error", 0)
    assert "不是 git 仓库" in detail

    # fetch 超时
    def raise_timeout(*a, **k):
        raise subprocess.TimeoutExpired(cmd="git", timeout=20)

    monkeypatch.setattr(app_mod.subprocess, "run", raise_timeout)
    status, n, detail = git_check_update(str(tmp_path))
    assert (status, n) == ("error", 0)
    assert "fetch 超时" in detail

    # 没装 git
    def raise_missing(*a, **k):
        raise FileNotFoundError("git")

    monkeypatch.setattr(app_mod.subprocess, "run", raise_missing)
    status, n, detail = git_check_update(str(tmp_path))
    assert (status, n) == ("error", 0)
    assert "没装 git" in detail

    # fetch 失败：带 stderr 前 80 字
    long_err = "fatal: something bad " + "x" * 200

    def fake_fail(*a, **k):
        return subprocess.CompletedProcess(a[0], 1, "", long_err)

    monkeypatch.setattr(app_mod.subprocess, "run", fake_fail)
    status, n, detail = git_check_update(str(tmp_path))
    assert (status, n) == ("error", 0)
    assert detail.startswith("fetch 失败: ")
    assert "something bad" in detail
    assert len(detail) <= len("fetch 失败: ") + 80


class _FakeResp:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self) -> bytes:
        return self._data


def test_remote_version(monkeypatch):
    calls = []

    def fake_urlopen(url, timeout=6):
        calls.append((url, timeout))
        return _FakeResp(b'# x\n__version__ = "9.9.9"\n')

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    assert remote_version() == "9.9.9"
    assert calls and calls[0][0] == app_mod.RAW_VERSION_URL

    def fake_urlopen_nomatch(url, timeout=6):
        return _FakeResp(b"no version here\n")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen_nomatch)
    assert remote_version() is None

    def boom(url, timeout=6):
        raise OSError("network down")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert remote_version() is None


def _check_with(monkeypatch, check_result, msgs, *, remote=None, local=None):
    monkeypatch.delenv("AGENTUI_NO_UPDATE_CHECK", raising=False)
    app = AgentUI(backend=DemoBackend(delay=0.001))
    app._sys = lambda markup, *a, **k: msgs.append(markup)
    app.call_from_thread = lambda fn, *a, **k: fn(*a, **k)
    monkeypatch.setattr(app_mod, "git_check_update", lambda repo, timeout=20: check_result)
    monkeypatch.setattr(app_mod, "remote_version", lambda timeout=6: remote)
    monkeypatch.setattr(app_mod, "local_ctf_version", lambda: local)
    app._check_update()
    return app


def test_check_update_three_states(monkeypatch):
    # behind → 有提示
    msgs = []
    _check_with(monkeypatch, ("behind", 3, ""), msgs)
    assert any("有新版本" in m and "落后 3 个提交" in m and "/update" in m for m in msgs)

    # behind (ls-remote)
    msgs = []
    _check_with(monkeypatch, ("behind", 1, "ls-remote"), msgs)
    assert any("有新版本" in m and "落后 1 个提交" in m for m in msgs)

    # current → 静默
    msgs = []
    _check_with(monkeypatch, ("current", 0, ""), msgs)
    assert msgs == []

    # error → 一条 dim 提示（带原因）
    msgs = []
    _check_with(monkeypatch, ("error", 0, "fetch 超时（20s）"), msgs)
    assert len(msgs) == 1
    assert "检查更新失败" in msgs[0]
    assert "fetch 超时（20s）" in msgs[0]
    assert "/update" in msgs[0]
    assert msgs[0].startswith(f"[{app_mod.DIM}]")


def test_check_update_non_git_fallback_and_disabled(monkeypatch):
    # 非 git + 远端版本不同 → behind（远端 vX）
    msgs = []
    _check_with(monkeypatch, ("error", 0, "不是 git 仓库"), msgs,
                remote="9.9.9", local="0.41.0")
    assert any("有新版本" in m and "远端 v9.9.9" in m and "/update" in m for m in msgs)

    # 没装 git 也走兜底
    msgs = []
    _check_with(monkeypatch, ("error", 0, "没装 git"), msgs,
                remote="9.9.9", local="0.41.0")
    assert any("有新版本" in m and "远端 v9.9.9" in m for m in msgs)

    # 远端版本一致 → 静默
    msgs = []
    _check_with(monkeypatch, ("error", 0, "不是 git 仓库"), msgs,
                remote="0.41.0", local="0.41.0")
    assert msgs == []

    # remote 拿不到 → 保留 error 提示
    msgs = []
    _check_with(monkeypatch, ("error", 0, "不是 git 仓库"), msgs,
                remote=None, local="0.41.0")
    assert len(msgs) == 1 and "检查更新失败" in msgs[0] and "不是 git 仓库" in msgs[0]

    # 其他 git 错误不走 remote 兜底
    called = []
    monkeypatch.delenv("AGENTUI_NO_UPDATE_CHECK", raising=False)
    app = AgentUI(backend=DemoBackend(delay=0.001))
    got = []
    app._sys = lambda markup, *a, **k: got.append(markup)
    app.call_from_thread = lambda fn, *a, **k: fn(*a, **k)
    monkeypatch.setattr(app_mod, "git_check_update", lambda repo, timeout=20: ("error", 0, "fetch 失败: x"))
    monkeypatch.setattr(app_mod, "remote_version", lambda timeout=6: called.append(1) or "9.9.9")
    app._check_update()
    assert called == []
    assert len(got) == 1 and "fetch 失败: x" in got[0]

    # AGENTUI_NO_UPDATE_CHECK=1 → 完全不检查
    monkeypatch.setenv("AGENTUI_NO_UPDATE_CHECK", "1")
    hit = []

    def should_not_call(repo, timeout=20):
        hit.append(1)
        return ("behind", 1, "")

    monkeypatch.setattr(app_mod, "git_check_update", should_not_call)
    app2 = AgentUI(backend=DemoBackend(delay=0.001))
    got2 = []
    app2._sys = lambda markup, *a, **k: got2.append(markup)
    app2._check_update()
    assert hit == [] and got2 == []


def test_update_marker_shown_and_cleared(monkeypatch):
    monkeypatch.delenv("AGENTUI_NO_UPDATE_CHECK", raising=False)
    monkeypatch.setattr(app_mod, "git_check_update", lambda repo, timeout=20: ("behind", 2, ""))
    monkeypatch.setattr(app_mod, "git_pull", lambda repo, timeout=60: (True, "Already up to date"))
    app = AgentUI(backend=DemoBackend(delay=0.001))

    async def run():
        from textual.widgets import Static
        import time
        async with app.run_test(size=(100, 30)) as pilot:
            async def wait(pred, timeout=6.0):
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    await asyncio.sleep(0.02)
                    await pilot.pause()
                    if pred():
                        return True
                return False

            # on_mount 后台检查 → topbar #upd 出现 ⬆
            assert await wait(lambda: "⬆" in str(app.query_one("#upd", Static).content))
            entry = app.query_one("#entry", HistoryInput)
            entry.value = "/update"
            await pilot.press("enter")
            assert await wait(lambda: str(app.query_one("#upd", Static).content) == "")
            texts = [str(m.content) for m in app.query(".sys-dim")]
            # /update 成功提示并清掉 ⬆ 标记
            assert any("已更新" in s for s in texts), texts

    asyncio.run(run())
