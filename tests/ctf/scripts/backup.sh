#!/usr/bin/env bash
# Cici 备份：git bundle（含全部历史，可离线恢复）+ 文档明文副本 + 校验 + 轮转
#
#   bash scripts/backup.sh
#   CICI_BACKUP_DIR=/mnt/d/piwork/_backups/Cici bash scripts/backup.sh
set -euo pipefail

REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
DEST=${CICI_BACKUP_DIR:-/mnt/d/piwork/_backups/Cici}
KEEP=${CICI_BACKUP_KEEP:-10}
STAMP=$(date +%Y%m%d-%H%M%S)
VERSION=$(cd "$REPO_DIR" && python3 -c "import cici;print(cici.__version__)")

mkdir -p "$DEST"

# 0. 未提交的改动提醒（bundle 只含已提交内容，文档明文副本会兜住）
if [ -n "$(git -C "$REPO_DIR" status --porcelain)" ]; then
  echo "警告: 工作区有未提交改动，bundle 只包含已提交部分（文档明文副本不受影响）"
fi

# 1. 完整仓库快照：单文件，含所有分支与 tag，可 git clone 恢复
BUNDLE="$DEST/Cici-$STAMP-v$VERSION.bundle"
git -C "$REPO_DIR" bundle create "$BUNDLE" --all

# 2. 文档明文副本：脱离 git 也能直接打开
DOCS_DIR="$DEST/docs-$STAMP"
mkdir -p "$DOCS_DIR"
cp "$REPO_DIR"/*.md "$DOCS_DIR"/
if [ -d "$REPO_DIR/docs" ]; then cp -r "$REPO_DIR/docs" "$DOCS_DIR"/; fi
cp "$REPO_DIR"/.env.example "$DOCS_DIR"/ 2>/dev/null || true
tar -C "$DEST" -czf "$DEST/Cici-docs-$STAMP.tar.gz" "docs-$STAMP"
rm -rf "$DOCS_DIR"

# 3. 校验 bundle 可读
git -C "$REPO_DIR" bundle verify "$BUNDLE" >/dev/null

# 4. 轮转：只留最近 KEEP 份
ls -1t "$DEST"/*.bundle 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
ls -1t "$DEST"/*.tar.gz 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f

echo "备份完成"
echo "  bundle : $BUNDLE ($(du -h "$BUNDLE" | cut -f1))"
echo "  docs   : $DEST/Cici-docs-$STAMP.tar.gz"
echo "  位置   : $DEST"
echo "恢复   : git clone \"$BUNDLE\" Cici-restored"
