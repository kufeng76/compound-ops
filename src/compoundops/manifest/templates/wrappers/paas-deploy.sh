#!/usr/bin/env bash
# scripts/paas-deploy.sh — 部署（写操作，只在 --mode apply 且过审批门后执行）
set -euo pipefail
: "${PAAS_TOKEN:?need PAAS_TOKEN in the operator environment}"
: "${IMAGE:?need IMAGE}"
# 先执行项目的构建/制品发布步骤，再调平台：
# CLI 形态：paas app deploy my-app --image "$IMAGE" --token "$PAAS_TOKEN"
curl -sSf -X POST -H "Authorization: Bearer ${PAAS_TOKEN}" \
  -H "Content-Type: application/json" \
  -d "{\"image\": \"${IMAGE}\"}" \
  "https://paas.example.com/api/v1/apps/my-app/deployments"
echo "deployed IMAGE=${IMAGE}"
