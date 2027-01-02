#!/usr/bin/env bash
# 单行安装器（默认精简；组件可自选）：
#   curl -fsSL .../scripts/install.sh | bash                          # 默认精简：ctf cici_agentui scripts
#   curl -fsSL .../scripts/install.sh | bash -s -- --test
#   curl -fsSL .../scripts/install.sh | bash -s -- --with docs,tests  # 精简 + 额外组件
#   curl -fsSL .../scripts/install.sh | bash -s -- --only ctf,cici_lite   # 只装指定组件（自动补 ctf/scripts）
#   curl -fsSL .../scripts/install.sh | bash -s -- --full             # 全量（整仓库）
#   curl -fsSL .../scripts/install.sh | bash -s -- --with-core        # 等同 --with core（core/Cici-core-v2.0.0）
# 在终端里直接跑（stdin 是 tty）且没给任何组件参数时，会提示选择组件（回车 = 默认精简）。
set -euo pipefail

ALL=("ctf" "scripts" "cici_agentui" "cici_lite" "cici_sandbox" "core" "docs" "tests" "forensics-kit")
DEFAULT_SEL=("ctf" "cici_agentui" "scripts")

TEST_ARGS=()
WITH_CORE=0
FULL=0
ONLY=""
WITH=""

usage() {
  echo "用法: install.sh [--test] [--full] [--only a,b,c] [--with a,b,c] [--with-core]"
  echo "  组件: ${ALL[*]}"
  echo "        （ctf / cici_agentui / scripts 必装；core 指 core/Cici-core-v2.0.0）"
  echo "  默认（精简）: ${DEFAULT_SEL[*]}（约 6MB）"
  echo "  --only 只装列出的组件（自动补 ctf/cici_agentui/scripts）；--with 在默认精简上追加；--full / all = 全量"
  echo "  环境变量 CICI_DIR 可覆盖克隆目录；终端里不带组件参数时会交互选择"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --test) TEST_ARGS+=("--test"); shift ;;
    --with-core) WITH_CORE=1; shift ;;
    --full|--all) FULL=1; shift ;;
    --only) ONLY="${2:-}"; shift 2 ;;
    --only=*) ONLY="${1#*=}"; shift ;;
    --with) WITH="${2:-}"; shift 2 ;;
    --with=*) WITH="${1#*=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1（--help 看用法）" >&2; exit 2 ;;
  esac
done

contains() { local n="$1"; shift; for x in "$@"; do [[ "$x" == "$n" ]] && return 0; done; return 1; }

# 交互选择（终端里直接跑 + 没给组件参数）：编号菜单
if [[ "$FULL" -eq 0 && "$WITH_CORE" -eq 0 && -z "$ONLY" && -z "$WITH" && -t 0 ]]; then
  OPTIONAL=("cici_lite" "cici_sandbox" "core" "docs" "tests" "forensics-kit")
  DESC=("Lite：极简单工具多轮对话（REPL / 可选 TUI）" "Docker 任务沙箱" "Cici-core v2.0.0 内核源码" "工程文档" "ctf 测试（626 + 373）" "取证版工程包")
  echo "精简安装（默认）必装：ctf（CTF 版 Cici）· cici_agentui（TUI）· scripts（启动 / 安装脚本）"
  echo "可选组件："
  for i in "${!OPTIONAL[@]}"; do
    printf '  [%d] %-14s %s\n' "$((i + 1))" "${OPTIONAL[$i]}" "${DESC[$i]}"
  done
  while true; do
    read -r -p "要装哪些可选组件？（编号，空格 / 逗号分隔如 1 3 5；a = 全量；回车 = 只要必装精简）：" ANSWER || ANSWER=""
    ANSWER="${ANSWER//,/ }"
    TOKENS=()
    read -r -a TOKENS <<< "$ANSWER" || true
    if [[ ${#TOKENS[@]} -eq 0 ]]; then break; fi
    case "${TOKENS[0],,}" in
      a|all|--all|--full) FULL=1; break ;;
    esac
    PICK=()
    BAD=0
    for t in "${TOKENS[@]}"; do
      if [[ "$t" =~ ^[0-9]+$ ]] && (( 10#$t >= 1 && 10#$t <= ${#OPTIONAL[@]} )); then
        PICK+=("${OPTIONAL[$((10#$t - 1))]}")
      else
        BAD=1
      fi
    done
    if [[ "$BAD" -eq 0 && ${#PICK[@]} -gt 0 ]]; then
      WITH="$(IFS=','; echo "${PICK[*]}")"
      break
    fi
    echo "无效输入：$ANSWER（要 1-${#OPTIONAL[@]} 的编号、a = 全量，或直接回车 = 精简）"
  done
fi

# 解析最终组件清单
SEL=()
if [[ "$FULL" -eq 0 ]]; then
  if [[ -n "$ONLY" ]]; then
    IFS=',' read -r -a SEL <<< "$ONLY"
  else
    SEL=("${DEFAULT_SEL[@]}")
    if [[ -n "$WITH" ]]; then
      IFS=',' read -r -a EXTRA <<< "$WITH"
      SEL+=("${EXTRA[@]}")
    fi
  fi
  if [[ "$WITH_CORE" -eq 1 ]]; then SEL+=("core"); fi
  FINAL=()
  add_sel() { local c="$1"; for x in "${FINAL[@]:-}"; do [[ "$x" == "$c" ]] && return 0; done; FINAL+=("$c"); }
  add_sel ctf
  add_sel cici_agentui
  add_sel scripts
  for c in "${SEL[@]}"; do
    [[ -z "$c" ]] && continue
    if ! contains "$c" "${ALL[@]}"; then
      echo "未知组件: $c（可选: ${ALL[*]}）" >&2
      exit 2
    fi
    add_sel "$c"
  done
  SEL=("${FINAL[@]}")
fi

sparse_paths() {
  local out=()
  for c in "$@"; do
    if [[ "$c" == "core" ]]; then out+=("core/Cici-core-v2.0.0"); else out+=("$c"); fi
  done
  printf '%s\n' "${out[@]}"
}

# 检查 git / Python >= 3.10
command -v git >/dev/null 2>&1 || { echo "[x] 需要 git：https://git-scm.com/downloads （Linux: apt install git）" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "[x] 需要 Python >= 3.10（未找到 python3）" >&2; exit 1; }
python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
  || { echo "[x] 需要 Python >= 3.10（当前 $(python3 --version 2>&1)）" >&2; exit 1; }

apply_sparse() {
  local dir="$1"
  if [[ "$FULL" -eq 1 ]]; then
    git -C "$dir" sparse-checkout disable 2>/dev/null || true
    return 0
  fi
  local paths=()
  while IFS= read -r p; do paths+=("$p"); done < <(sparse_paths "${SEL[@]}")
  git -C "$dir" config core.sparseCheckoutCone true 2>/dev/null || true
  git -C "$dir" sparse-checkout set "${paths[@]}" 2>/dev/null || true
}

# 1) 找仓库：当前目录已是仓库就用当前目录；否则用/更新 CICI_DIR（默认 ~/cici_agent）
if [[ -f "ctf/cici/__init__.py" ]]; then
  DIR="$(pwd)"
else
  # 默认安装目录改名 cici-harness；老用户已有 ~/cici_agent 就沿用旧的（别装出两份）
DEFAULT_DIR="$HOME/cici-harness"
if [[ -d "$HOME/cici_agent/.git" && ! -d "$HOME/cici-harness/.git" ]]; then DEFAULT_DIR="$HOME/cici_agent"; fi
DIR="${CICI_DIR:-$DEFAULT_DIR}"
  if [[ -d "$DIR/.git" ]]; then
    echo "[*] 更新已有仓库：$DIR"
    git -C "$DIR" pull --ff-only
    if [[ "$FULL" -eq 1 ]]; then
      apply_sparse "$DIR"
    elif [[ -n "$(git -C "$DIR" sparse-checkout list 2>/dev/null || true)" ]]; then
      apply_sparse "$DIR"          # 已是精简克隆：按本次选择重设（非稀疏克隆不动已有文件）
    fi
  elif [[ -e "$DIR" ]]; then
    echo "[x] $DIR 已存在但不是 git 仓库；请设置 CICI_DIR 指向别的目录" >&2
    exit 1
  else
    mkdir -p "$(dirname "$DIR")"
    git clone --depth 1 --filter=blob:none --sparse https://github.com/chicheng2007/cici-harness.git "$DIR" \
      || git clone --depth 1 https://github.com/chicheng2007/cici-harness.git "$DIR"
    apply_sparse "$DIR"
  fi
fi

# 2) 准备（.venv + 依赖 + ctf/.env）；--test 透传给 setup
cd "$DIR"
if [[ "$FULL" -eq 1 ]]; then
  echo "[ok] 安装范围：全量（整仓库）"
else
  echo "[ok] 安装范围：${SEL[*]}"
fi
if [[ ${#TEST_ARGS[@]} -gt 0 ]]; then
  bash scripts/setup.sh "${TEST_ARGS[@]}"
else
  bash scripts/setup.sh
fi

echo "[ok] 下一步：填 ctf/.env 的 DEEPSEEK_API_KEY → 跑 python -m cici run challenges/misc1 --hint A --dry"
echo "     启动：scripts/start-tui.ps1（TUI）· 可选组件 cici_lite 另有 scripts/start-lite.ps1"
