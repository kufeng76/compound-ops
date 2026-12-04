# 数据库实例运维接入指南（MySQL / PostgreSQL 状态 + 备份）

适用场景：给自建的 MySQL / PostgreSQL 实例做**状态巡检**（只读）与**备份
任务**（APPLY-only、过审批门）。CompoundOps 与 agent 仍是驱动方——所有操
作表达为 manifest 声明的命令，用引擎自带 client（mysql / mysqldump /
psql / pg_dump / pg_isready）执行；core 不含任何数据库专属代码。备份产物
是落盘文件，不做保留策略 / 异地上传 / 恢复（边界见 §1、§6）。

配套脚手架：`compoundops init --template mysql` / `--template postgres`
（manifest + 各两个可执行 wrapper 骨架）。

## 1. 运维边界

| 操作 | wrapper | 模式 | 说明 |
|---|---|---|---|
| 状态巡检 | `mysql-status.sh` / `postgres-status.sh` | 只读（READ） | client 退出码即健康判定；`--version` 子命令供 `version_command` |
| 备份 | `mysql-backup.sh` / `postgres-backup.sh` | 写（APPLY-only） | dump 到 `${BACKUP_DIR:-backups}/` 时间戳文件，路径落 run record |

**边界：不恢复、不留存。** restore 是这套操作里风险最高的动作，留待后续
专项设计（审批链典型案例）；备份目录的保留 / 轮转 / 异地上传是操作员自
己的事。连接信息全部来自环境变量（`DB_HOST` / `DB_PORT` / `DB_NAME` /
`DB_USER` / `DB_PASSWORD`）——lab 默认操作机网络直连；prod 想上库机执行
就把环境 `type: local` 改 `type: ssh`（wrapper 零改动，ssh 执行器会把解
析后的 env 注入远端命令）。

## 2. 调研答案 → manifest 映射表

| 问题 | manifest 落点 |
|---|---|
| 库在哪、端口？ | `environments.*.env.DB_HOST` / `DB_PORT`（`${MYSQL_LAB_HOST}` 等引用，值放操作机环境） |
| 哪个库？ | `DB_NAME` |
| 账号 / 密码？ | `DB_USER` / `DB_PASSWORD` 引用注入；`secrets:` 声明 **operator 侧**变量名（`MYSQL_LAB_PASSWORD` 等 4 个），值从 run 记录与 commands.log 脱敏 |
| 备份放哪？ | `BACKUP_DIR`（缺省 `backups`；`resources.disk` 已指向它做涨盘预警 80%） |
| 哪个当试验库？ | `lab` 环境（不 `protected`：免审批跑通流程） |
| 生产库怎么管控？ | `prod` 环境 `protected: true`：APPLY 需 `--approve` + 人工审批链 |
| 想在库机上执行？ | prod `type: local` → `type: ssh`，一行改动，wrapper 不变 |

## 3. wrapper 脚本骨架

`init --template mysql` 生成前两个脚本，`--template postgres` 生成后两个
（改环境引用即可用；密码脱敏靠 `secrets:`，见 §6）：

```bash
#!/usr/bin/env bash
# skip-in-doc-test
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
```

```bash
#!/usr/bin/env bash
# skip-in-doc-test
# scripts/mysql-backup.sh — 备份（写操作，只在 --mode apply 且过审批门后执行）：
# mysqldump --single-transaction（InnoDB 一致性快照，不锁表）导出并 gzip 到
# ${BACKUP_DIR:-backups}/ 下带时间戳的文件；产物路径 echo 出来落进 run record
# 作证据。dump 文件即数据副本，按敏感材料保管。
set -euo pipefail
: "${DB_HOST:?need DB_HOST (database address) in the operator environment}"
: "${DB_PORT:?need DB_PORT}"
: "${DB_NAME:?need DB_NAME}"
: "${DB_USER:?need DB_USER}"
: "${DB_PASSWORD:?need DB_PASSWORD}"
# --single-transaction 只保证 InnoDB 一致性；含 MyISAM/混合引擎的库自行
# 权衡是否改 --lock-all-tables（锁全表换一致性）。
BACKUP_DIR="${BACKUP_DIR:-backups}"
mkdir -p "$BACKUP_DIR"
DEST="$BACKUP_DIR/mysql-${DB_NAME}-$(date +%Y%m%d-%H%M%S).sql.gz"
mysqldump -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" \
  --single-transaction --routines --triggers --events "$DB_NAME" \
  | gzip > "$DEST"
echo "backup written: $DEST"
```

```bash
#!/usr/bin/env bash
# skip-in-doc-test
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
```

```bash
#!/usr/bin/env bash
# skip-in-doc-test
# scripts/postgres-backup.sh — 备份（写操作，只在 --mode apply 且过审批门后
# 执行）：pg_dump -Fc（自定义格式，自带压缩）导出到 ${BACKUP_DIR:-backups}/
# 下带时间戳的文件；产物路径 echo 出来落进 run record 作证据。dump 文件即
# 数据副本，按敏感材料保管。
set -euo pipefail
: "${DB_HOST:?need DB_HOST (database address) in the operator environment}"
: "${DB_PORT:?need DB_PORT}"
: "${DB_NAME:?need DB_NAME}"
: "${DB_USER:?need DB_USER}"
: "${DB_PASSWORD:?need DB_PASSWORD}"
export PGPASSWORD="$DB_PASSWORD"
BACKUP_DIR="${BACKUP_DIR:-backups}"
mkdir -p "$BACKUP_DIR"
DEST="$BACKUP_DIR/postgres-${DB_NAME}-$(date +%Y%m%d-%H%M%S).dump"
pg_dump -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -Fc -f "$DEST"
echo "backup written: $DEST"
```

## 4. 只读优先接入路径

先接只读能力（`inspect` / `health` / `diagnose` 全程 READ 模式），确认
连通、凭据正确，再碰备份。从模板开始：

```bash
COMPOUNDOPS="${COMPOUNDOPS:-compoundops}"
mkdir demo-mysql && cd demo-mysql
$COMPOUNDOPS init --template mysql
$COMPOUNDOPS validate
```

```bash
cd ..
mkdir demo-postgres && cd demo-postgres
$COMPOUNDOPS init --template postgres
$COMPOUNDOPS validate
```

补好操作机环境变量后（真实环境里）：

```bash
# skip-in-doc-test: 需要真实库凭据
export MYSQL_LAB_HOST=203.0.113.21
export MYSQL_LAB_PORT=3306
export MYSQL_LAB_NAME=appdb
export MYSQL_LAB_USER=ops
export MYSQL_LAB_PASSWORD='********'
$COMPOUNDOPS health --env lab --json
```

## 5. 备份执行与审批门

试验库直接 APPLY（task 全部 APPLY-only）：

```bash
# skip-in-doc-test: 真实备份，写操作
$COMPOUNDOPS run backup --env lab --mode apply
```

生产库走审批链：先看计划，被审批门拦下时把 CLI 打印的 `compoundops
approve …` 命令**原样转给人在终端执行**（approve 是人工动作，agent 永远
不代跑），人批准后原样重跑 apply：

```bash
# skip-in-doc-test: 生产备份示意
$COMPOUNDOPS run backup --env prod --mode plan
$COMPOUNDOPS run backup --env prod --mode apply --approve
```

## 6. 安全注意

- **dump 文件即数据副本**：`backups/` 下的文件按敏感材料保管（访问控
  制、离机传输走加密通道）。
- **凭据脱敏**：`secrets:` 声明的是 **operator 侧**变量名（如
  `MYSQL_LAB_PASSWORD`）——redactor 替换这些变量的值在 run 记录、
  commands.log 与证据文件里的任何出现（包括 wrapper 命令行里的
  `-p***`）。脱敏是尽力而为（security-model §4）：`.ops/runs/` 仍当敏感
  材料保管。
- **`--single-transaction` 边界**：只保证 InnoDB 一致性快照，不锁表；
  含 MyISAM / 混合引擎的库自行权衡 `--lock-all-tables`。
- **盘空间**：`resources.disk` 已指向 `backups`（80% 预警）；备份前先看
  `health` 的 disk 行。
- **restore 不在本期**：恢复另立专项（审批链典型案例）。不要拿本模板的
  dump 手工往生产倒——走变更流程。

## 完整示例

`init --template mysql` 生成的 manifest（postgres 同构：服务名 / fact 名
/ 脚本名 / `${POSTGRES_*}` 引用与 secrets 前缀相应替换）：

```yaml
# complete example — validated by tests/test_db_ops_doc.py
project:
  name: demo-mysql
  description: MySQL instance ops — read-only status + backup task
  version_command: scripts/mysql-status.sh --version

environments:
  lab:
    type: local
    env:
      DB_HOST: ${MYSQL_LAB_HOST}
      DB_PORT: ${MYSQL_LAB_PORT}
      DB_NAME: ${MYSQL_LAB_NAME}
      DB_USER: ${MYSQL_LAB_USER}
      DB_PASSWORD: ${MYSQL_LAB_PASSWORD}
  prod:
    type: local
    protected: true
    env:
      DB_HOST: ${MYSQL_PROD_HOST}
      DB_PORT: ${MYSQL_PROD_PORT}
      DB_NAME: ${MYSQL_PROD_NAME}
      DB_USER: ${MYSQL_PROD_USER}
      DB_PASSWORD: ${MYSQL_PROD_PASSWORD}

services:
  mysql:
    type: process
    health:
      type: command
      command: scripts/mysql-status.sh
    logs:
      command: scripts/mysql-status.sh

dependencies: []

tasks:
  backup:
    command: scripts/mysql-backup.sh
    timeout: 3600

read_only_commands:
  - scripts/mysql-status.sh

resources:
  disk:
    - path: backups
      warn_percent: 80

diagnose:
  facts:
    - name: mysql-status
      command: scripts/mysql-status.sh

secrets:
  - MYSQL_LAB_USER
  - MYSQL_LAB_PASSWORD
  - MYSQL_PROD_USER
  - MYSQL_PROD_PASSWORD
```

```yaml
# complete example — validated by tests/test_db_ops_doc.py
project:
  name: demo-postgres
  description: PostgreSQL instance ops — read-only status + backup task
  version_command: scripts/postgres-status.sh --version

environments:
  lab:
    type: local
    env:
      DB_HOST: ${POSTGRES_LAB_HOST}
      DB_PORT: ${POSTGRES_LAB_PORT}
      DB_NAME: ${POSTGRES_LAB_NAME}
      DB_USER: ${POSTGRES_LAB_USER}
      DB_PASSWORD: ${POSTGRES_LAB_PASSWORD}
  prod:
    type: local
    protected: true
    env:
      DB_HOST: ${POSTGRES_PROD_HOST}
      DB_PORT: ${POSTGRES_PROD_PORT}
      DB_NAME: ${POSTGRES_PROD_NAME}
      DB_USER: ${POSTGRES_PROD_USER}
      DB_PASSWORD: ${POSTGRES_PROD_PASSWORD}

services:
  postgres:
    type: process
    health:
      type: command
      command: scripts/postgres-status.sh
    logs:
      command: scripts/postgres-status.sh

dependencies: []

tasks:
  backup:
    command: scripts/postgres-backup.sh
    timeout: 3600

read_only_commands:
  - scripts/postgres-status.sh

resources:
  disk:
    - path: backups
      warn_percent: 80

diagnose:
  facts:
    - name: postgres-status
      command: scripts/postgres-status.sh

secrets:
  - POSTGRES_LAB_USER
  - POSTGRES_LAB_PASSWORD
  - POSTGRES_PROD_USER
  - POSTGRES_PROD_PASSWORD
```
