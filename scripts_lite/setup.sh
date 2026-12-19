#!/usr/bin/env bash
# ctf_lite 的一键准备：bash scripts_lite/setup.sh [--no-venv]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LITE="$ROOT/ctf_lite"
RUN=python3
if [[ "${1:-}" != "--no-venv" ]]; then
  [[ -x "$ROOT/.venv/bin/python" ]] || python3 -m venv "$ROOT/.venv"
  RUN="$ROOT/.venv/bin/python"
fi
"$RUN" -m pip install -q -r "$LITE/requirements.txt" -r "$ROOT/cici_agentui/requirements.txt"
[[ -f "$LITE/.env" ]] || { cp "$LITE/.env.example" "$LITE/.env"; echo "[*] 已生成 ctf_lite/.env —— 填 DEEPSEEK_API_KEY"; }
"$RUN" -c "import sys; sys.path.insert(0, '$LITE'); import cici; print('[ok] ctf_lite', cici.__version__)"
echo "[ok] 下一步: cd $LITE && $RUN -m cici run challenges/misc1 --hint A --dry"
