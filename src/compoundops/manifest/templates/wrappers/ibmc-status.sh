#!/usr/bin/env bash
# scripts/ibmc-status.sh — 只读状态查询（iBMC Redfish）：health(type: command)、
# diagnose.facts 与 project.version_command 复用这一个脚本。
set -euo pipefail
: "${IBMC_HOST:?need IBMC_HOST (BMC management address) in the operator environment}"
: "${IBMC_USER:?need IBMC_USER}"
: "${IBMC_PASS:?need IBMC_PASS}"
# iBMC 默认 Basic 认证。需要会话令牌时：POST /redfish/v1/SessionService/Sessions
# 登录取 X-Auth-Token，然后把 AUTH 换成 (-H "X-Auth-Token: ${IBMC_TOKEN}")。
BASE="https://${IBMC_HOST}/redfish/v1"
AUTH=(-u "${IBMC_USER}:${IBMC_PASS}" -k)   # 自签证书；部署正式证书后删 -k
case "${1:-}" in
  --version) curl -sSf "${AUTH[@]}" "$BASE/Managers/1" ;;   # BMC 固件版本
  *)         curl -sSf "${AUTH[@]}" "$BASE/Systems/1" ;;    # 电源态/健康/型号
esac
