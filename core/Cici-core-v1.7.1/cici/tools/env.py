"""子进程环境脱敏：只放行白名单变量，密钥一律不带。

黑名单追不上新供应商的变量名（AWS_ACCESS_KEY_ID / DATABASE_URL / SSH_PRIVATE_KEY_DATA
都不含 API_KEY/TOKEN/SECRET），所以这里用白名单，黑名单只作兜底。
调试需要全量时设 `CICI_ENV_PASSTHROUGH=1`。
"""
from __future__ import annotations

ENV_ALLOW_PREFIX = (
    "PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "USER", "USERNAME",
    "SHELL", "TMP", "TMPDIR", "TEMP", "XDG_", "PYTHON", "EDITOR", "PAGER",
    "NODE_", "GOPATH", "GOROOT", "VIRTUAL_ENV", "CONDA",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    # Windows 必需：缺 SystemRoot / COMSPEC 时 cmd.exe 展不开 %SystemRoot%\\system32，
    # 系统命令全部找不到；缺 APPDATA/LOCALAPPDATA 时 pip/pytest/git 读不到用户级配置。
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
    "PROGRAMDATA", "PROGRAMFILES", "COMMONPROGRAMFILES", "PROCESSOR_", "NUMBER_OF_PROCESSORS",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
)
#: 白名单里若出现这些片段，仍然剔除（防 MYTOKEN_PATH 这类命名）
_SECRET_MARKERS = ("API_KEY", "APIKEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD",
                   "CREDENTIAL", "PRIVATE")


def clean_env(env: dict[str, str], *, passthrough: bool | None = None) -> dict[str, str]:
    """只保留白名单变量的值，其余一律不传给子进程。

    不做这一步，模型一句 `exec: env` 就能把 API key / 数据库连接串 / SSH 私钥
    打进 JSONL 和上下文。黑名单不可靠：新供应商的变量名永远在你的名单之外。
    需要调试时设 `CICI_ENV_PASSTHROUGH=1`。
    """
    if passthrough is None:
        passthrough = env.get("CICI_ENV_PASSTHROUGH") == "1"
    if passthrough:
        return {k: v for k, v in env.items() if not k.upper().startswith("CICI_")}

    out: dict[str, str] = {}
    for k, v in env.items():
        ku = k.upper()
        if ku.startswith("CICI_"):
            continue
        if any(m in ku for m in _SECRET_MARKERS):
            continue
        if any(ku.startswith(p) for p in ENV_ALLOW_PREFIX):
            out[k] = v
    return out


__all__ = ["ENV_ALLOW_PREFIX", "clean_env"]
