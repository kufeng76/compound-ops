#!/usr/bin/env bash
# scripts/mysql-backup.sh — 备份（写操作，只在 --mode apply 且过审批门后执行）：
# mysqldump --single-transaction（InnoDB 一致性快照，不锁表）导出并 gzip 到
# ${BACKUP_DIR:-backups}/ 下带时间戳的文件；产物路径 echo 出来落进 run record
# 作证据。dump 文件即数据副本，按敏感材料保管。
set -euo pipefail
: "${DB_HOST:?need DB_HOST (database address) in the operator environment}"
: "${DB_PORT:?need DB_PORT}"
: "${DB_NAME:?need DB_NAME}"
: "${DB_USER:?need DB_USER}"
: "${DB_PASSWORD:?need DB_PASSWORD}"
# --single-transaction 只保证 InnoDB 一致性；含 MyISAM/混合引擎的库自行
# 权衡是否改 --lock-all-tables（锁全表换一致性）。
BACKUP_DIR="${BACKUP_DIR:-backups}"
mkdir -p "$BACKUP_DIR"
DEST="$BACKUP_DIR/mysql-${DB_NAME}-$(date +%Y%m%d-%H%M%S).sql.gz"
mysqldump -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" \
  --single-transaction --routines --triggers --events "$DB_NAME" \
  | gzip > "$DEST"
echo "backup written: $DEST"
