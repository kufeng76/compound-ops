# 平台目标环境接入指南（PaaS / 专有运维管理平台）

适用场景：部署与验证的**目标**不在 SSH 可达主机上，而在 PaaS 平台或专有
运维管理平台。CompoundOps 与 agent 仍是驱动方——所有平台操作都表达为 manifest
声明的命令，命令在你装有平台 CLI 与凭据的**操作机**（本机或跳板机）上执行；
core 不含任何平台专属代码。

配套脚手架：`compoundops init --template platform-cli`（本文所有字段的预填版本）。

## 1. 先做六问调研

接入任何平台前先回答下表六问。答案决定你能接多深；接不了的部分**留空是正路**，
diagnose 会如实记录"不可用"，这不是失败。

| # | 问题 | 答案形态 | 可接入程度 |
|---|---|---|---|
| 1 | 部署/回滚如何触发？ | CLI / HTTP API / 仅控制台 | CLI 或 API → 全闭环；仅控制台 → 只读路径（§5） |
| 2 | 健康状态如何查询？ | 平台命令 / 健康端点 / 仅控制台 | 命令 → health `type: command`；端点 → `type: http` |
| 3 | 日志如何获取？ | 命令 / API / 拿不到 | 命令 → `logs.command`；拿不到 → 整个 logs 块留空 |
| 4 | 凭据如何发放？ | token 环境变量 / 证书 | 一律经 `${VAR}` 引用注入（§3），值永不落盘 |
| 5 | 部署后版本如何查询？ | 命令 / API 输出 | `project.version_command`，结果进 run 记录 |
| 6 | 哪些操作确认只读？ | 平台文档 / 与平台方确认 | 进 `read_only_commands`（§6） |

## 2. 调研答案 → manifest 映射表

| 调研问题 | manifest 落点 |
|---|---|
| 部署/回滚触发 | `deploy.command` / `rollback.command`（wrapper 包 CLI 或 `curl` 调 API） |
| 健康状态查询 | `services.*.health`：`type: command`（平台命令）或 `type: http`（平台端点） |
| 日志获取 | `services.*.logs.command`；拿不到就整个 logs 块留空（diagnose 如实记录不可用） |
| 版本查询 | `project.version_command` |
| 凭据发放 | `environments.<env>.env` 写 `${PAAS_TOKEN}`（操作员环境注入，不落盘）+ `secrets: [PAAS_TOKEN]` 脱敏 |
| 只读操作 | `read_only_commands`（健康探测命令已自动受信；`logs.command` **不**自动受信，见 §6） |

平台侧事实（配额、实例状态等）用 `diagnose.facts` 声明——这是 `inspect`
只能看到操作机这一盲区的官方补法。平台专属操作（扩容、索引重建等）用
`tasks:` 声明，经 `compoundops run <name>` 获得与 deploy 相同的 APPLY 门、
审批与 `evidence/<task>-output.txt` 留痕。

## 3. 环境声明：操作机即环境

```yaml
environments:
  dev:                      # dev 就是你的操作机
    type: local
    env:
      PAAS_TOKEN: ${PAAS_TOKEN}   # 存引用不存值；运行时从操作员环境注入
  prod:
    type: local             # 也是操作机——平台凭据在哪，环境就在哪
    protected: true         # prod 上的 APPLY（deploy/rollback/run）需要 --approve
```

纪律：wrapper 脚本**禁止**把 token 写盘、写临时文件或回显到 stdout/stderr；
`secrets:` 列出后，run 记录与 commands.log 全链路脱敏。命令的工作目录是项目
根——wrapper 用 `./scripts/...` 相对路径引用即可。安全模型见
[docs/security-model.md](security-model.md) §4–5。

## 4. wrapper 脚本骨架

`init --template platform-cli` 现已直接生成下面四个骨架到 `scripts/`
（含可执行位；同名文件跳过、绝不覆盖）——落地后只需改三处：API 地址、
鉴权头、应用名。以下内容保留作参考；`tasks:`/`dependencies:` 引用的其他
脚本（paas-scale、paas-db-ping 等）按同一模式自写。

统一约定：`set -euo pipefail`；退出码 0=成功、非 0=失败并把原因写到 stderr
（deploy 失败时该输出自动成为 `evidence/deploy-output.txt`）。CLI 与 `curl`
按平台实际接口二选一。四个核心骨架：

```bash
#!/usr/bin/env bash
# skip-in-doc-test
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
```

```bash
#!/usr/bin/env bash
# skip-in-doc-test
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
```

```bash
#!/usr/bin/env bash
# skip-in-doc-test
# scripts/paas-rollback.sh — 回滚到上一版本（写操作；manifest 未声明 rollback
# 时 compoundops rollback 会直接拒绝）
set -euo pipefail
: "${PAAS_TOKEN:?need PAAS_TOKEN in the operator environment}"
curl -sSf -X POST -H "Authorization: Bearer ${PAAS_TOKEN}" \
  "https://paas.example.com/api/v1/apps/my-app/deployments/rollback"
```

```bash
#!/usr/bin/env bash
# skip-in-doc-test
# scripts/paas-logs.sh — 取最近日志（只读；平台拿不到日志就删掉本脚本与 logs 声明）
set -euo pipefail
: "${PAAS_TOKEN:?need PAAS_TOKEN in the operator environment}"
curl -sSf -H "Authorization: Bearer ${PAAS_TOKEN}" \
  "https://paas.example.com/api/v1/apps/my-app/logs?tail=200"
```

其他脚本（`tasks:` 引用的 paas-scale.sh、dependencies 的 paas-db-ping.sh 等）
按同一模式写。

## 5. 只读优先接入路径

平台只开放控制台时，先接只读能力：最小可用清单 = `project` + 一个 `local`
环境 + `services`（command/http 健康探测）——`test`/`deploy`/`rollback` 都是
可选键，接口就绪后再补。从模板开始：

```bash
COMPOUNDOPS="${COMPOUNDOPS:-compoundops}"
mkdir demo-paas && cd demo-paas
$COMPOUNDOPS init --template platform-cli
$COMPOUNDOPS validate
```

补齐 scripts/ 后（真实项目里）：

```bash
# skip-in-doc-test: 需要平台凭据与 wrapper 脚本就位
$COMPOUNDOPS health --env dev --json
```

```bash
# skip-in-doc-test: 需要平台凭据与 wrapper 脚本就位
$COMPOUNDOPS verify --env dev --json
```

写操作先看计划、人工批准后执行：

```bash
# skip-in-doc-test: 需要真实环境与审批
$COMPOUNDOPS deploy --env prod --mode plan
$COMPOUNDOPS deploy --env prod --mode apply --approve
```

## 6. 只读命令纪律

- health `type: command` 的探测命令**自动**进入 READ 可信集，无需重复声明；
- `logs.command` **不**自动受信——需要 READ 模式（diagnose/verify）拉日志时，
  把脚本加进 `read_only_commands`；
- 只有能向平台方/安全侧证明只读的命令才进 `read_only_commands`；
- `read_only_commands` 的首词匹配已做归一化：`./scripts/x.sh` 与
  `scripts/x.sh` 视为同一条目（两侧都会去掉 `./` 前缀，仅限含 `/` 的
  路径形态——裸名如 `./git` 是当前目录文件、`git` 是 PATH 查找，二者
  从不混同）；`sh scripts/x.sh` / `bash scripts/x.sh` 在被调脚本本身
  已列入清单时同样放行（等价于直接执行同一文件）。`sh -c '...'` 等解释
  器旗标形态仍然拒绝。仍建议条目与 `logs.command` 统一书写，命令日志
  更可读。

## 7. 平台知识沉淀为经验

接入与排障过程中把"平台是什么脾气"沉淀为经验（`compoundops learn`，经人审
后进入召回池）：平台侧故障的 symptom/component 词汇直接复用平台文档用语，
recall 的规则匹配才能命中。这是"知识级插件"——不需要任何代码。

## 8. 何时需要更强的扩展（当前刻意不提供）

本指南的"命令即集成"覆盖有 CLI/API 的平台。当出现**命令包不住**的需求（集群
内执行、API 流式日志），或平台团队决定统一出官方集成包时，CompoundOps 将按
[docs/architecture.md](architecture.md) §2 的 Executor 扩展契约提供自定义
executor（自定义 env type 用 `x-` 前缀命名）。当前版本不实现该机制。

## 完整示例

`init --template platform-cli` 生成的 manifest 填好后的样子：

```yaml
# complete example — validated by tests/test_platform_integration_doc.py
project:
  name: demo-paas
  description: App deployed on a PaaS via its CLI/API from the operator machine
  version_command: scripts/paas-status.sh --version

environments:
  dev:
    type: local
    env:
      PAAS_TOKEN: ${PAAS_TOKEN}
  prod:
    type: local
    protected: true

services:
  app:
    type: platform
    health:
      type: command
      command: scripts/paas-status.sh
    logs:
      command: scripts/paas-logs.sh

dependencies: []

deploy:
  command: ./scripts/paas-deploy.sh
  timeout: 900
rollback:
  command: ./scripts/paas-rollback.sh
  timeout: 600

read_only_commands:
  - scripts/paas-logs.sh

resources:
  disk:
    - path: .
      warn_percent: 85

diagnose:
  facts:
    - name: platform-app
      command: scripts/paas-status.sh

tasks:
  scale-out:
    command: sh scripts/paas-scale.sh
    timeout: 600
    verify: health

secrets:
  - PAAS_TOKEN
```
