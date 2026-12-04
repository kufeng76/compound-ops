#!/usr/bin/env bash
# scripts/paas-logs.sh — 取最近日志（只读；平台拿不到日志就删掉本脚本与 logs 声明）
set -euo pipefail
: "${PAAS_TOKEN:?need PAAS_TOKEN in the operator environment}"
curl -sSf -H "Authorization: Bearer ${PAAS_TOKEN}" \
  "https://paas.example.com/api/v1/apps/my-app/logs?tail=200"
