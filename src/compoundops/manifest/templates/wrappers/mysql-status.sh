#!/usr/bin/env bash
# scripts/mysql-status.sh — 只读状态查询（mysql client）：health(type: command)、
# diagnose.facts 与 project.version_command 复用这一个脚本，client 退出码即健康判定。
set -euo pipefail
: "${DB_HOST:?need DB_HOST (database address) in the operator environment}"
: "${DB_PORT:?need DB_PORT}"
: "${DB_NAME:?need DB_NAME}"
: "${DB_USER:?need DB_USER}"
: "${DB_PASSWORD:?need DB_PASSWORD}"
# 连接信息全部来自环境变量（manifest env 的 ${VAR} 引用解析注入）。密码走
# 命令行参数，run 记录/commands.log 由 secrets 声明的 operator 侧变量脱敏
# 覆盖；多用户机器担心 ps 窥视时改用 MYSQL_PWD 环境变量并删 -p"$DB_PASSWORD"。
MYSQL=(mysql -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD"
       --connect-timeout=10 -N -B)
case "${1:-}" in
  --version) "${MYSQL[@]}" -e "SELECT VERSION();" ;;   # 引擎版本
  *)         "${MYSQL[@]}" -e "SELECT VERSION();
    SHOW GLOBAL STATUS WHERE Variable_name IN
      ('Uptime','Threads_connected','Max_used_connections');" ;;
esac
