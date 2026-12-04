#!/usr/bin/env bash
# scripts/paas-status.sh — 只读状态查询：health(type: command)、diagnose.facts
# 与 project.version_command 复用这一个脚本。
set -euo pipefail
: "${PAAS_TOKEN:?need PAAS_TOKEN in the operator environment}"
API="https://paas.example.com/api/v1/apps/my-app"
AUTH=(-H "Authorization: Bearer ${PAAS_TOKEN}")
# CLI 形态改为：paas app status my-app --token "$PAAS_TOKEN"
case "${1:-}" in
  --version) curl -sSf "${AUTH[@]}" "$API/version" ;;
  *)         curl -sSf "${AUTH[@]}" "$API" ;;
esac
