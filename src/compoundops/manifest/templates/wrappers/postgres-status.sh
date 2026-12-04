#!/usr/bin/env bash
# scripts/postgres-status.sh — 只读状态查询（pg_isready + psql）：
# health(type: command)、diagnose.facts 与 project.version_command 复用。
set -euo pipefail
: "${DB_HOST:?need DB_HOST (database address) in the operator environment}"
: "${DB_PORT:?need DB_PORT}"
: "${DB_NAME:?need DB_NAME}"
: "${DB_USER:?need DB_USER}"
: "${DB_PASSWORD:?need DB_PASSWORD}"
# 密码经 PGPASSWORD 传递（不落命令行）；值仍由 secrets 声明的 operator 侧
# 变量在 run 记录/commands.log 里脱敏覆盖。
export PGPASSWORD="$DB_PASSWORD"
case "${1:-}" in
  --version) psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
               -tAc "SELECT version();" ;;             # 引擎版本
  *)         pg_isready -h "$DB_HOST" -p "$DB_PORT" -d "$DB_NAME"
             psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
               -tAc "SELECT version();" \
               -tAc "SELECT count(*) || ' connections' FROM pg_stat_activity;" ;;
esac
