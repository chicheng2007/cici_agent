#!/usr/bin/env bash
# 只备份内核（不含剧本、不加历史）：cici/ + tests/ + 三份契约文档
#
# 内核版本和产品版本同源，都是三段式（x.y.z）：
#   core 0.x.x  = 单向任务内核（一个任务跑到判据满足或预算耗尽）—— 跟 0.x 产品线一起长
#   core 1.0.0  = 交互式内核（模型答完等用户下一句，可随时插话）
#
# 文件名只写内核版本：Cici-core-v<core>-<stamp>.tar.gz
#   产品版本写进 INDEX.md（0.x 阶段两者相等，1.0.0 起分开）
#
#   bash scripts/backup_core.sh                          # 用当前工作区，内核版本自动推断
#   CICI_CORE_VERSION=1.0.0 bash scripts/backup_core.sh  # 强制指定
#   CICI_CORE_REF=v0.7.20 bash scripts/backup_core.sh    # 从某个 tag 导出（不改工作区）
set -euo pipefail

REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
DEST=${CICI_BACKUP_DIR:-/mnt/d/piwork/_backups/Cici}/core
KEEP=${CICI_CORE_KEEP:-10}
STAMP=$(date +%Y%m%d-%H%M%S)
REF=${CICI_CORE_REF:-HEAD}

# 产品版本：从导出的那个 ref 里读，而不是工作区（否则从旧 tag 导出时会标错）
if [ "$REF" = "HEAD" ]; then
  PRODUCT=$(cd "$REPO_DIR" && python3 -c "import cici;print(cici.__version__)")
else
  PRODUCT=$(git -C "$REPO_DIR" show "$REF:cici/__init__.py" \
    | sed -n 's/^__version__ = "\(.*\)"$/\1/p' | head -1)
fi

# 内核版本：显式给了就用；否则按「有没有交互式」推断
#   有 _await_user（交互式）→ 1.0.0
#   没有                     → 跟随产品版本（0.x.x）
if [ -n "${CICI_CORE_VERSION:-}" ]; then
  CORE_VERSION=$CICI_CORE_VERSION
elif git -C "$REPO_DIR" show "$REF:cici/core/kernel.py" | grep -q "_await_user"; then
  CORE_VERSION=1.0.0
else
  CORE_VERSION=$PRODUCT
fi

OUT="$DEST/Cici-core-v$CORE_VERSION-$STAMP.tar.gz"

mkdir -p "$DEST"

# 只导出已提交内容：内核包 + 测试 + 契约文档
git -C "$REPO_DIR" archive --format=tar.gz \
  --prefix="Cici-core-v$CORE_VERSION/" \
  -o "$OUT" \
  "$REF" cici tests KERNEL.md TOOLS.md CHANGELOG.md VERSIONING.md

# 校验：解包后必须真的能跑通测试，否则这份备份没有意义
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
tar -xzf "$OUT" -C "$TMP"
TESTS=$(cd "$TMP/Cici-core-v$CORE_VERSION" \
  && python3 -m unittest discover -s tests 2>&1 | sed -n 's/^Ran \([0-9]*\) tests.*/\1/p' | head -1)
(
  cd "$TMP/Cici-core-v$CORE_VERSION"
  python3 -m unittest discover -s tests > /dev/null 2>&1
) || { echo "备份校验失败：解包后测试未通过，已删除 $OUT"; rm -f "$OUT"; exit 1; }

sha256sum "$OUT" > "$OUT.sha256"

# 轮转：按内核版本分别保留（0.x.x 与 1.0.0 互不挤占）
ls -1t "$DEST"/Cici-core-v"$CORE_VERSION"-*.tar.gz 2>/dev/null \
  | tail -n +$((KEEP + 1)) | while read -r old; do
  rm -f "$old" "$old.sha256"
done

# ---------- 索引 ----------
#
# 文件名形如 Cici-core-v0.4.3-20261208-201256.tar.gz
#   core 版本 = "v" 之后、最后一个 "-YYYYMMDD-HHMMSS" 之前的部分
#   stamp     = 末尾 15 个字符
INDEX="$DEST/INDEX.md"

emit_row() {
  local f=$1
  local base core stamp size prod
  base=$(basename "$f" .tar.gz)                 # Cici-core-v0.4.3-20261208-201256
  base=${base#Cici-core-v}                      # 0.4.3-20261208-201256
  core=${base:0:${#base}-16}                     # 0.4.3
  stamp=${base: -15}                            # 20261208-201256
  size=$(du -h "$f" | cut -f1)
  # 老快照的包内前缀可能是 Cici-core-v0/（当时的 core 版本），用通配更稳
  prod=$(tar -xzOf "$f" --wildcards '*/cici/__init__.py' 2>/dev/null | sed -n 's/^__version__ = "\(.*\)"$/\1/p' | head -1)
  if [ -z "$prod" ]; then prod="-"; fi
  printf '| %s | %s | %s-%s-%s %s:%s | %s | %s |\n' \
    "$core" "$prod" \
    "${stamp:0:4}" "${stamp:4:2}" "${stamp:6:2}" "${stamp:9:2}" "${stamp:11:2}" \
    "$size" "$(basename "$f")"
  return 0
}

{
  echo "# 内核快照索引"
  echo
  echo "> 由 \`scripts/backup_core.sh\` 自动生成。"
  echo "> **core 0.x.x** = 单向任务内核（跟随 0.x 产品线）· **core 1.0.0** = 交互式内核。"
  echo
  echo "| core | 产品版本 | 时间 | 大小 | 文件 |"
  echo "|---|---|---|---|---|"
  ls -1t "$DEST"/Cici-core-v*.tar.gz 2>/dev/null | while read -r f; do
    emit_row "$f"
  done
  echo
  echo "校验：\`sha256sum -c <文件名>.sha256\`"
} > "$INDEX"

echo "内核备份完成"
echo "  core 版本 : $CORE_VERSION"
echo "  产品版本  : $PRODUCT（来源 $REF）"
echo "  产物      : $OUT ($(du -h "$OUT" | cut -f1))"
echo "  解包后测试: ${TESTS:-?} 个通过"
echo "  索引      : $INDEX"
