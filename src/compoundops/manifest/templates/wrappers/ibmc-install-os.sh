#!/usr/bin/env bash
# scripts/ibmc-install-os.sh — 装机触发（写操作，只在 --mode apply 且过审批门后
# 执行）。三步 Redfish 调用，任一失败即退出（完整输出落 run record）：
#   1) 挂载 ISO 到虚拟光驱  2) 设一次性光驱启动  3) 上电/重启
# 之后安装器在机器上自主运行；本脚本不等待装机结果（需要时另立 install-os-wait）。
set -euo pipefail
: "${IBMC_HOST:?need IBMC_HOST (BMC management address) in the operator environment}"
: "${IBMC_USER:?need IBMC_USER}"
: "${IBMC_PASS:?need IBMC_PASS}"
: "${IBMC_ISO_URL:?need IBMC_ISO_URL — HTTP(S) 地址，BMC 管理口要能访问到}"
BASE="https://${IBMC_HOST}/redfish/v1"
AUTH=(-u "${IBMC_USER}:${IBMC_PASS}" -k)   # 自签证书；部署正式证书后删 -k
# 1) 挂载 ISO。虚拟光驱 URI 形态随 iBMC 代次有差异，按目标机型 API 文档核对；
#    DMTF 标准形态是 .../VirtualMedia/CD/Actions/VirtualMedia.InsertMedia
curl -sSf "${AUTH[@]}" -X POST \
  -H "Content-Type: application/json" \
  -d "{\"Image\": \"${IBMC_ISO_URL}\"}" \
  "$BASE/Managers/1/VirtualMedia/CD/Actions/VirtualMedia.InsertMedia"
# 2) 下一次启动从光驱引导（一次性；装完自动回到默认启动序）
curl -sSf "${AUTH[@]}" -X PATCH \
  -H "Content-Type: application/json" \
  -d '{"Boot": {"BootSourceOverrideTarget": "Cd", "BootSourceOverrideEnabled": "Once"}}' \
  "$BASE/Systems/1"
# 3) 上电/重启：已关机用 On，已开机用 ForceRestart
curl -sSf "${AUTH[@]}" -X POST \
  -H "Content-Type: application/json" \
  -d '{"ResetType": "ForceRestart"}' \
  "$BASE/Systems/1/Actions/ComputerSystem.Reset"
echo "install triggered from ${IBMC_ISO_URL}"
