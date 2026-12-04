# iBMC 远程装机接入指南（华为服务器 Redfish 带外装机）

适用场景：通过华为服务器 iBMC（Redfish API）给裸金属机器**远程安装操作
系统**。CompoundOps 与 agent 仍是驱动方——所有带外操作都表达为 manifest
声明的命令，在能访问 BMC 管理口的**操作机**上执行；core 不含任何 iBMC 专属
代码。

配套脚手架：`compoundops init --template ibmc`（manifest + 两个可执行
wrapper 骨架）。

## 1. 装机流程与边界

三步 Redfish 调用完成**装机触发**：

| 步骤 | Redfish 操作 | 说明 |
|---|---|---|
| 1 | `POST …/VirtualMedia/CD/Actions/VirtualMedia.InsertMedia` | 把 ISO 挂到虚拟光驱（`IBMC_ISO_URL` 必须是 BMC 管理口可达的 HTTP 地址） |
| 2 | `PATCH …/Systems/1` | `BootSourceOverrideTarget: Cd` + `Enabled: Once`——下一次启动从光驱引导，装完自动恢复默认启动序 |
| 3 | `POST …/Systems/1/Actions/ComputerSystem.Reset` | 已开机 `ForceRestart`，已关机 `On` |

**边界：只做触发。** 之后 OS 安装器在机器上自主运行，本流程不轮询装机
结果（`timeout: 120` 只覆盖三次 HTTP 调用）。装没装完，用 `health` /
`inspect`（只读）或对装机机自身另立 manifest 判断；需要等待式确认时再立
`install-os-wait` 任务。虚拟光驱 URI 形态随 iBMC 代次有差异，按目标机型
Redfish API 文档核对（wrapper 骨架注释里标了 DMTF 标准形态）。

## 2. 调研答案 → manifest 映射表

| 问题 | manifest 落点 |
|---|---|
| BMC 管理地址？ | `environments.*.env.IBMC_HOST`（`${VAR}` 引用，值放操作机环境） |
| BMC 账号 / 密码？ | `secrets:` 声明操作机侧变量名 `IBMC_LAB_USER` / `IBMC_LAB_PASS` / `IBMC_PROD_USER` / `IBMC_PROD_PASS`（redaction 从操作机环境取值脱敏；wrapper 内经 env 展开后以 `IBMC_USER` / `IBMC_PASS` 形式出现） |
| ISO 镜像在哪？ | `IBMC_ISO_URL`（HTTP 地址；文件服务器要在 BMC 管理口可达网段） |
| 哪台机器当试验机？ | `lab` 环境（不 `protected`：免审批跑通流程） |
| 生产机怎么管控？ | `prod` 环境 `protected: true`：APPLY 需 `--approve` + 人工审批链 |
| 装机结果怎么判？ | 先只读（`health` / `inspect`）；等待式确认另立 task |

## 3. wrapper 脚本骨架

`init --template ibmc` 直接生成下面两个可执行脚本到 `scripts/`（改环境引
用与 ISO 地址即可用；认证默认 Basic，iBMC 自签证书所以带 `-k`）：

```bash
#!/usr/bin/env bash
# skip-in-doc-test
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
```

```bash
#!/usr/bin/env bash
# skip-in-doc-test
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
```

## 4. 只读优先接入路径

先接只读能力（`inspect` / `health` / `diagnose` 全程 READ 模式），确认
BMC 可达、凭据正确、URI 形态对路，再碰写操作。从模板开始：

```bash
COMPOUNDOPS="${COMPOUNDOPS:-compoundops}"
mkdir demo-ibmc && cd demo-ibmc
$COMPOUNDOPS init --template ibmc
```

```bash
$COMPOUNDOPS validate
```

补好操作机环境变量后（真实环境里）：

```bash
# skip-in-doc-test: 需要真实 BMC 凭据
export IBMC_LAB_HOST=203.0.113.100
export IBMC_LAB_USER=Administrator
export IBMC_LAB_PASS='********'
export IBMC_LAB_ISO_URL=http://fileserver.internal/Rocky-9.4-x86_64.iso
$COMPOUNDOPS health --env lab --json
```

## 5. 装机执行与审批门

试验机直接 APPLY（task 全部 APPLY-only）：

```bash
# skip-in-doc-test: 真实装机触发，写操作
$COMPOUNDOPS run install-os --env lab --mode apply
```

生产裸机走审批链：先看计划，被审批门拦下时把 CLI 打印的 `compoundops
approve …` 命令**原样转给人在终端执行**（approve 是人工动作，agent 永远
不代跑），人批准后原样重跑 apply：

```bash
# skip-in-doc-test: 生产装机示意
$COMPOUNDOPS run install-os --env prod --mode plan
$COMPOUNDOPS run install-os --env prod --mode apply --approve
```

建议生产环境同时打开 `two_person_approval`（两人审批，两个不同 actor 各自
consume 一条 ledger 记录）。

## 6. 安全注意

- **装机是破坏性操作**：目标盘会被安装器清掉。prod 走审批链 + 试验机先
  跑通是硬要求，不要绕。
- **凭据脱敏**：操作机侧变量 `IBMC_LAB_USER` / `IBMC_LAB_PASS` /
  `IBMC_PROD_USER` / `IBMC_PROD_PASS` 声明进 `secrets:` 后，其环境变
  量值会在 run 记录、commands.log 与证据文件里替换为 `***REDACTED***`——
  包括 wrapper 里 `curl -u user:pass` 的参数。但脱敏是尽力而为
  （security-model §4）：`.ops/runs/` 仍当敏感材料保管。
- **BMC 自签证书**：骨架用 `curl -k` 跳过校验；部署了正式证书的 BMC 删
  掉 `-k`。
- **ISO 来源**：`IBMC_ISO_URL` 指向的镜像服务器应当仅 BMC 管理网可达。

## 完整示例

`init --template ibmc` 生成的 manifest 填好后的样子：

```yaml
# complete example — validated by tests/test_ibmc_provision_doc.py
project:
  name: demo-ibmc
  description: Huawei iBMC (Redfish) remote OS install — trigger-only wrapper task
  version_command: scripts/ibmc-status.sh --version

environments:
  lab:
    type: local
    env:
      IBMC_HOST: ${IBMC_LAB_HOST}
      IBMC_USER: ${IBMC_LAB_USER}
      IBMC_PASS: ${IBMC_LAB_PASS}
      IBMC_ISO_URL: http://fileserver.internal/Rocky-9.4-x86_64.iso
  prod:
    type: local
    protected: true
    env:
      IBMC_HOST: ${IBMC_PROD_HOST}
      IBMC_USER: ${IBMC_PROD_USER}
      IBMC_PASS: ${IBMC_PROD_PASS}
      IBMC_ISO_URL: http://fileserver.internal/Rocky-9.4-x86_64.iso

services:
  bmc:
    type: process
    health:
      type: command
      command: scripts/ibmc-status.sh
    logs:
      command: scripts/ibmc-status.sh

dependencies: []

tasks:
  install-os:
    command: scripts/ibmc-install-os.sh
    timeout: 120

read_only_commands:
  - scripts/ibmc-status.sh

resources:
  disk:
    - path: .
      warn_percent: 85

diagnose:
  facts:
    - name: bmc-system
      command: scripts/ibmc-status.sh

secrets:                          # 操作机侧变量名：redaction 从操作机环境取值脱敏
  - IBMC_LAB_USER                 # lab/prod 各自的账号/密码；wrapper 内经 env 展开后
  - IBMC_LAB_PASS                 # 以 IBMC_USER/IBMC_PASS 形式出现
  - IBMC_PROD_USER
  - IBMC_PROD_PASS
```
