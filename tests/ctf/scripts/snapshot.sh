#!/usr/bin/env bash
# 当前版本快照：导出一个可直接浏览、可直接跑测试的完整目录
#
#   bash scripts/snapshot.sh
#   CICI_BACKUP_DIR=/mnt/e/_backups/Cici bash scripts/snapshot.sh
set -euo pipefail

REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
DEST_ROOT=${CICI_BACKUP_DIR:-/mnt/d/piwork/_backups/Cici}/snapshots
VERSION=$(cd "$REPO_DIR" && python3 -c "import cici;print(cici.__version__)")
STAMP=$(date +%Y%m%d-%H%M%S)
COMMIT=$(git -C "$REPO_DIR" rev-parse --short HEAD)
DIR_NAME="Cici-v$VERSION-$STAMP"
DEST="$DEST_ROOT/$DIR_NAME"

mkdir -p "$DEST_ROOT" "$DEST"

# 1) 导出 HEAD 的完整内容（不含 .git、不含 .env）
git -C "$REPO_DIR" archive --format=tar HEAD | tar -x -C "$DEST"

# 2) 写一份快照说明
cat > "$DEST/SNAPSHOT.md" <<EOF
# Cici 快照 v$VERSION

- 时间：$STAMP
- commit：$COMMIT
- 来源：$(basename "$REPO_DIR")
- 内容：HEAD 的完整工作树（不含 .git、不含 .env / 密钥）

## 校验

\`\`\`bash
cd $DIR_NAME
python3 -m unittest discover -s tests     # 应全绿
python3 -m cici.demo                      # 内核演示
python3 scripts/demo_tools.py             # 工具层演示
\`\`\`

## 配置

复制 \`.env.example\` 为 \`.env\` 并填 key 后才能调真实模型。
EOF

# 3) 解包后必须能跑通测试，否则删掉这份快照
(
  cd "$DEST"
  python3 -m unittest discover -s tests > /tmp/cici-snapshot-test.log 2>&1
) || { echo "快照校验失败，已删除：$DEST"; tail -20 /tmp/cici-snapshot-test.log; rm -rf "$DEST"; exit 1; }

TESTS=$(grep -oE "Ran [0-9]+ tests" /tmp/cici-snapshot-test.log | tail -1)

# 4) 清掉测试产生的缓存，再统计与生成校验清单
find "$DEST" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
FILES=$(find "$DEST" -type f | wc -l)
SIZE=$(du -sh "$DEST" | cut -f1)
( cd "$DEST" && find . -type f -not -name 'SNAPSHOT.md' | sort | xargs sha256sum ) > "$DEST.sha256"

echo "快照完成：$DEST"
echo "  $TESTS / $FILES 个文件 / $SIZE"
echo "  校验清单：$DEST.sha256"
