"""更新检查 / git pull / 远端版本读取（app.py 的模块级逻辑抽离；UI 回调留在 app）。"""
from __future__ import annotations

import os
import re
import subprocess
import urllib.request
from pathlib import Path

from . import __version__  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parents[2]


def git_pull(repo: str, timeout: int = 60) -> tuple[bool, str]:
    """在 repo 里 git pull --ff-only。返回 (ok, 输出/错误)。"""
    try:
        r = subprocess.run(["git", "-C", repo, "pull", "--ff-only"],
                           capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, "没装 git"
    except subprocess.TimeoutExpired:
        return False, f"git pull 超时（{timeout}s）"
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    return r.returncode == 0, out[-400:]


RAW_VERSION_URL = (
    "https://raw.githubusercontent.com/chicheng2007/cici-harness/main/ctf/cici/__init__.py"
)


def git_check_update(repo: str, timeout: int = 20) -> tuple[str, int, str]:
    """→ (status, n, detail)；status ∈ ("behind", "current", "error")。detail = 一句原因。"""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    def _run(args: list[str]):
        return subprocess.run(
            ["git", "-C", repo, "-c", "credential.helper=", *args],
            capture_output=True, text=True, timeout=timeout,
            env=env, stdin=subprocess.DEVNULL)

    try:
        r = _run(["fetch", "--quiet"])
    except FileNotFoundError:
        return "error", 0, "没装 git"
    except subprocess.TimeoutExpired:
        return "error", 0, f"fetch 超时（{timeout}s）"
    except Exception as e:
        return "error", 0, f"fetch 失败: {str(e)[:80]}"
    if r.returncode != 0:
        err = (r.stderr or "").strip()
        low = err.lower()
        if "not a git repository" in low or "cannot change to" in low:
            return "error", 0, "不是 git 仓库"
        return "error", 0, f"fetch 失败: {err[:80] or '未知错误'}"

    try:
        u = _run(["rev-list", "--count", "HEAD..@{u}"])
        if u.returncode == 0:
            try:
                n = int((u.stdout or "0").strip() or 0)
            except ValueError:
                return "error", 0, "fetch 失败: rev-list 输出异常"
            return ("behind", n, "") if n > 0 else ("current", 0, "")
        # 没 upstream → 用 ls-remote origin HEAD 与本地 HEAD 比
        ls = _run(["ls-remote", "origin", "HEAD"])
        if ls.returncode != 0:
            err = (ls.stderr or u.stderr or "").strip()[:80]
            return "error", 0, f"fetch 失败: {err or 'ls-remote 失败'}"
        remote_sha = (ls.stdout or "").strip().split()[0] if (ls.stdout or "").strip() else ""
        hp = _run(["rev-parse", "HEAD"])
        if hp.returncode != 0:
            err = (hp.stderr or "").strip()[:80]
            return "error", 0, f"fetch 失败: {err or 'rev-parse 失败'}"
        local_sha = (hp.stdout or "").strip()
        if remote_sha != local_sha:
            return "behind", 1, "ls-remote"
        return "current", 0, ""
    except FileNotFoundError:
        return "error", 0, "没装 git"
    except subprocess.TimeoutExpired:
        return "error", 0, f"fetch 超时（{timeout}s）"
    except Exception as e:
        return "error", 0, f"fetch 失败: {str(e)[:80]}"


def remote_version(timeout: int = 6) -> str | None:
    """urllib 拿 RAW_VERSION_URL，正则 __version__ = "x.y.z" → 版本字符串；失败 None。"""
    try:
        resp = urllib.request.urlopen(RAW_VERSION_URL, timeout=timeout)
        if hasattr(resp, "__enter__"):
            with resp as r:
                data = r.read()
            if not isinstance(data, (bytes, bytearray, str)):
                # 兼容 MagicMock 把 read.return_value 挂在 urlopen 返回值本身
                read = getattr(resp, "read", None)
                if callable(read):
                    data = read()
        else:
            data = resp.read()
        text = (data.decode("utf-8", errors="replace")
                if isinstance(data, (bytes, bytearray)) else str(data))
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
        return m.group(1) if m else None
    except Exception:
        return None


def local_ctf_version() -> str | None:
    """本机 ctf/cici/__init__.py 的 __version__（没有 → None）。"""
    p = REPO_ROOT / "ctf" / "cici" / "__init__.py"
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else None
