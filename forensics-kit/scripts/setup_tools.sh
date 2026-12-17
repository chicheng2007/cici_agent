#!/usr/bin/env bash
# setup_tools.sh — Linux / WSL2 取证工具链安装
# 用法: sudo bash scripts/setup_tools.sh
set -u

APT_UPDATE=0
if [ "${1:-}" = "--update" ]; then APT_UPDATE=1; fi

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[warn] %s\033[0m\n' "$*"; }
ok() { printf '\033[1;32m[ ok ] %s\033[0m\n' "$*"; }

log "更新 apt 索引"
if [ "$APT_UPDATE" = "1" ]; then
  apt-get update -y
fi

log "安装系统包"
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  libewf-tools sleuthkit tshark exiftool sqlite3 p7zip-full ffmpeg \
  binutils file imagemagick jq curl wget git build-essential python3-pip python3-venv 2>&1 | tail -20

log "安装 Python 包"
python3 -m pip install --break-system-packages -q \
  mcp volatility3 plaso python-magic pycryptodome gmpy2 pyz3 pwntools \
  2>&1 | tail -10 || python3 -m pip install -q --user \
  mcp volatility3 plaso python-magic pycryptodome gmpy2 pyz3 pwntools 2>&1 | tail -10

log "校验安装结果"
MISSING=0
for t in ewfinfo mmls fsstat fls icat istat tshark exiftool sqlite3 7z ffmpeg strings vol.py; do
  if command -v "$t" >/dev/null 2>&1; then
    ok "$t"
  else
    warn "MISSING: $t"
    MISSING=$((MISSING+1))
  fi
done
python3 -c "import mcp" 2>/dev/null && ok "python: mcp" || { warn "MISSING: python mcp"; MISSING=$((MISSING+1)); }
python3 -c "import volatility3" 2>/dev/null && ok "python: volatility3" || warn "MISSING: python volatility3"

log "目录准备"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$ROOT/data/evidence" "$ROOT/data/tmp" "$ROOT/logs"
ok "$ROOT/data/{evidence,tmp} 已就绪"

if [ "$MISSING" -gt 0 ]; then
  warn "有 $MISSING 个组件缺失。缺失的工具在 MCP 里会返回结构化错误，不影响其余工具。"
else
  ok "全部组件就绪"
fi

cat <<'EOF'

下一步:
  1. 把 E01 镜像放进 data/evidence/
  2. 起模型:
     llama-server -m Qwen3.5-9B-Q4_K_M.gguf \
       --mmproj mmproj-Qwen3.5-4B-f16.gguf \
       -ngl 999 -c 16384 -fa on -ctk q8_0 -ctv q8_0 \
       --fit on --port 8080 --jinja
  3. 挂 MCP（见 README 第 2.3 节）
  4. 校验答案格式:
     python3 scripts/validate_submit.py data/submit.jsonl
EOF
