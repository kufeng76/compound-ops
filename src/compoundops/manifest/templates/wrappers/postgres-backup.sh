#!/usr/bin/env bash
# scripts/postgres-backup.sh — 备份（写操作，只在 --mode apply 且过审批门后
# 执行）：pg_dump -Fc（自定义格式，自带压缩）导出到 ${BACKUP_DIR:-backups}/
# 下带时间戳的文件；产物路径 echo 出来落进 run record 作证据。dump 文件即
# 数据副本，按敏感材料保管。
set -euo pipefail
: "${DB_HOST:?need DB_HOST (database address) in the operator environment}"
: "${DB_PORT:?need DB_PORT}"
: "${DB_NAME:?need DB_NAME}"
: "${DB_USER:?need DB_USER}"
: "${DB_PASSWORD:?need DB_PASSWORD}"
export PGPASSWORD="$DB_PASSWORD"
BACKUP_DIR="${BACKUP_DIR:-backups}"
mkdir -p "$BACKUP_DIR"
DEST="$BACKUP_DIR/postgres-${DB_NAME}-$(date +%Y%m%d-%H%M%S).dump"
pg_dump -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -Fc -f "$DEST"
echo "backup written: $DEST"
