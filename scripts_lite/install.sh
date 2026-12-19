#!/usr/bin/env bash
# ctf_lite 的单行安装器：
#   curl -fsSL https://raw.githubusercontent.com/chicheng2007/cici_agent/main/scripts_lite/install.sh | bash
set -euo pipefail
command -v git >/dev/null 2>&1 || { echo "[x] 需要 git" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "[x] 需要 Python >= 3.10（未找到 python3）" >&2; exit 1; }
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "[x] 需要 Python >= 3.10" >&2; exit 1; }

if [[ -f "ctf_lite/cici/__init__.py" ]]; then
  DIR="$(pwd)"
else
  DIR="${CICI_DIR:-$HOME/cici_agent}"
  if [[ -d "$DIR/.git" ]]; then
    echo "[*] 更新已有仓库：$DIR"; git -C "$DIR" pull --ff-only
  elif [[ -e "$DIR" ]]; then
    echo "[x] $DIR 已存在但不是 git 仓库；请设置 CICI_DIR 指向别的目录" >&2; exit 1
  else
    mkdir -p "$(dirname "$DIR")"
    git clone --depth 1 https://github.com/chicheng2007/cici_agent.git "$DIR"
  fi
fi
cd "$DIR"
bash scripts_lite/setup.sh
echo "[ok] ctf_lite 就绪：cd ctf_lite && python3 -m cici run challenges/misc1 --hint A --dry"
