#!/usr/bin/env bash
# scripts/paas-rollback.sh — 回滚到上一版本（写操作；manifest 未声明 rollback
# 时 compoundops rollback 会直接拒绝）
set -euo pipefail
: "${PAAS_TOKEN:?need PAAS_TOKEN in the operator environment}"
curl -sSf -X POST -H "Authorization: Bearer ${PAAS_TOKEN}" \
  "https://paas.example.com/api/v1/apps/my-app/deployments/rollback"
