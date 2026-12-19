"""git_pull() 单测：真实本地 git 仓库，不联网。"""
from __future__ import annotations

import os
import subprocess

from agentui.app import git_check_update, git_pull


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


def test_git_pull_ok_and_up_to_date(tmp_path):
    up = tmp_path / "up.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(up)],
                   check=True, capture_output=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", str(up), str(seed)], check=True, capture_output=True)
    _git(seed, "checkout", "-b", "main")
    _commit(seed, "a.txt", "one\n", "init")
    _git(seed, "push", "-u", "origin", "main")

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


def test_git_check_update_behind_then_synced(tmp_path):
    up = tmp_path / "up.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(up)],
                   check=True, capture_output=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", str(up), str(seed)], check=True, capture_output=True)
    _git(seed, "checkout", "-b", "main")
    _commit(seed, "a.txt", "one\n", "init")
    _git(seed, "push", "-u", "origin", "main")

    work = tmp_path / "work"
    subprocess.run(["git", "clone", str(up), str(work)], check=True, capture_output=True)
    assert git_check_update(str(work)) == (False, 0)

    other = tmp_path / "other"
    subprocess.run(["git", "clone", str(up), str(other)], check=True, capture_output=True)
    _commit(other, "b.txt", "two\n", "second")
    _git(other, "push", "origin", "main")

    assert git_check_update(str(work)) == (True, 1)
    # fetch 不 pull：再查一次仍然落后，直到 git_pull 同步 HEAD
    assert git_check_update(str(work)) == (True, 1)
    ok, out = git_pull(str(work))
    assert ok is True, out
    assert git_check_update(str(work)) == (False, 0)


def test_git_check_update_failures_are_silent(tmp_path):
    assert git_check_update(str(tmp_path)) == (False, 0)
    repo = tmp_path / "no_upstream"
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    _commit(repo, "a.txt", "x\n", "init")
    assert git_check_update(str(repo)) == (False, 0)
