#!/usr/bin/env bash
# 用法: bash scripts/setup.sh [--test] [--no-venv]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NO_VENV=0
DO_TEST=0
for arg in "$@"; do
  case "$arg" in
    --no-venv) NO_VENV=1 ;;
    --test) DO_TEST=1 ;;
    *) echo "未知参数: $arg（可用: --test --no-venv）" >&2; exit 2 ;;
  esac
done
RUN=python3
if [[ "$NO_VENV" -eq 0 ]]; then
  [[ -x "$ROOT/.venv/bin/python" ]] || python3 -m venv "$ROOT/.venv"
  RUN="$ROOT/.venv/bin/python"
fi
"$RUN" -m pip install -q -r "$ROOT/ctf/requirements.txt" -r "$ROOT/cici_agentui/requirements.txt" pytest
[[ -f "$ROOT/ctf/.env" ]] || { cp "$ROOT/ctf/.env.example" "$ROOT/ctf/.env"; echo "[*] 已生成 ctf/.env —— 填 DEEPSEEK_API_KEY（DeepSeek 官方）或 QWEN_API_KEY（百炼）；见 ctf/README.md「API key 设置」"; }
if [[ "$DO_TEST" -eq 1 ]]; then
  if [[ ! -d "$ROOT/tests/ctf/unit" ]] && git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git -C "$ROOT" sparse-checkout add tests 2>/dev/null || true
  fi
  if [[ -d "$ROOT/tests/ctf/unit" ]]; then
    (cd "$ROOT/ctf" && "$RUN" -m unittest discover -s ../tests/ctf/unit)
    (cd "$ROOT" && "$RUN" -m pytest tests/ctf/legacy -q)
    (cd "$ROOT/cici_agentui" && "$RUN" -m pytest tests -q)
    echo "[ok] 测试全过"
  else
    echo "[*] 没找到 tests/（安装默认不含测试）—— 要跑测试先：git sparse-checkout add tests"
  fi
fi
echo "[ok] 下一步: 填 ctf/.env → (cd ctf && $RUN -m cici run challenges/misc1 --hint A)"
