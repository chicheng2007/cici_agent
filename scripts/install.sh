#!/usr/bin/env bash
# 单行安装器：
#   curl -fsSL https://raw.githubusercontent.com/chicheng2007/cici_agent/main/scripts/install.sh | bash
#   curl -fsSL ... | bash -s -- --test
#   curl -fsSL ... | bash -s -- --with-core
# 幂等：当前目录已是仓库就用它；否则 clone / 更新到 $CICI_DIR（默认 $HOME/cici_agent）。
set -euo pipefail

TEST_ARGS=()
WITH_CORE=0
for arg in "$@"; do
  case "$arg" in
    --test) TEST_ARGS+=("--test") ;;
    --with-core) WITH_CORE=1 ;;
    -h|--help) echo "用法: install.sh [--test] [--with-core]（环境变量 CICI_DIR 可覆盖克隆目录）"; exit 0 ;;
    *) echo "未知参数: $arg（可用: --test --with-core）" >&2; exit 2 ;;
  esac
done

# 检查 git / Python >= 3.10
command -v git >/dev/null 2>&1 || { echo "[x] 需要 git：https://git-scm.com/downloads （Linux: apt install git）" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "[x] 需要 Python >= 3.10（未找到 python3）" >&2; exit 1; }
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "[x] 需要 Python >= 3.10（当前 $(python3 --version 2>&1)）" >&2; exit 1; }

# 1) 找仓库：当前目录已是仓库就用当前目录；否则用/更新 CICI_DIR（默认 ~/cici_agent）
if [[ -f "ctf/cici/__init__.py" ]]; then
  DIR="$(pwd)"
else
  DIR="${CICI_DIR:-$HOME/cici_agent}"
  if [[ -d "$DIR/.git" ]]; then
    echo "[*] 更新已有仓库：$DIR"
    git -C "$DIR" pull --ff-only
    if [[ "$WITH_CORE" -eq 1 ]]; then
      git -C "$DIR" config core.sparseCheckoutCone true 2>/dev/null || true
      git -C "$DIR" sparse-checkout add core/Cici-core-v2.0.0 2>/dev/null || true
    fi
  elif [[ -e "$DIR" ]]; then
    echo "[x] $DIR 已存在但不是 git 仓库；请设置 CICI_DIR 指向别的目录" >&2
    exit 1
  else
    mkdir -p "$(dirname "$DIR")"
    git clone --depth 1 --filter=blob:none --sparse https://github.com/chicheng2007/cici_agent.git "$DIR" \
      || git clone --depth 1 https://github.com/chicheng2007/cici_agent.git "$DIR"
    git -C "$DIR" config core.sparseCheckoutCone true 2>/dev/null || true
    if [[ "$WITH_CORE" -eq 1 ]]; then
      git -C "$DIR" sparse-checkout set ctf cici_agentui scripts core/Cici-core-v2.0.0 2>/dev/null || true
    else
      git -C "$DIR" sparse-checkout set ctf cici_agentui scripts 2>/dev/null || true
    fi
  fi
fi

# 2) 准备（.venv + 依赖 + ctf/.env）；--test 透传给 setup
cd "$DIR"
if [[ ${#TEST_ARGS[@]} -gt 0 ]]; then
  bash scripts/setup.sh "${TEST_ARGS[@]}"
else
  bash scripts/setup.sh
fi

echo "[ok] 下一步：填 ctf/.env 的 DEEPSEEK_API_KEY → 跑 python -m cici run challenges/misc1 --hint A --dry（或 scripts/start-tui.ps1）"
