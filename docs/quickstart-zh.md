# 上次部署到一半才发现的问题，这次能在执行前拦住吗？

CompoundOps 复用已有脚本。两项服务先启动，第三项缺运行库。修复后，同事审核故障证据并补充高危检查。相同条件复发，命中已审核经验且检查失败时，默认拦截，本次部署脚本调用 0 次。修复后再部署，三项均 READY。

## 1. 体验一次故障

在 Python 3.10+ 虚拟环境中安装 CumulOps，使用命令 compoundops。全程可单用 CLI，无需模型、密钥或 Skill。Windows 用户可直接看文末 PowerShell 小节。

**安装 v0.25.0**。已有旧版时加上 `--upgrade`。升级后先核对版本，再运行演示。

```bash
python -m pip install cumulops
```

```bash
COMPOUNDOPS="${COMPOUNDOPS:-compoundops}"
$COMPOUNDOPS --version
$COMPOUNDOPS --help
$COMPOUNDOPS init --help
```

**POSIX 隔离演示**。可从任意目录运行。演示使用临时项目，模拟人工审核并自动清理。观察故障复发时的 `delta=0` 和修复后的 `delta=1`。完成后可直接跳到第 2 节。

```bash
$COMPOUNDOPS demo
```

**旧版 v0.22.2 备用路径** 用 Git、POSIX shell 和 python3。在空目录新克隆，使用未接入共享经验的干净终端。仅在这个新副本执行，脚本会重置样例的 state、logs、runs、knowledge，并模拟人工审核。

```bash
git clone --depth 1 --branch v0.22.2 https://github.com/kufeng76/compound-ops.git compound-ops && cd compound-ops
```

```bash
COMPOUNDOPS_HOME="$PWD/.demo-home" sh examples/image-search/demos/run-demo-c.sh
```

首次失败与复发拦截都是预期结果。找出 `EXP-0001`、`blocked as expected — exit 2` 和最后的 `verified READY`。候选经验只供参考。[检查样例与证据](benchmarks/README.md)。

### 可选演练 · 仅在上述新克隆中体检三个模拟服务

```bash
cd examples/image-search
```

模拟环境先"开机"（中间件就绪 + 安装 CANN 运行环境）：

```bash
sh scripts/provision.sh
```

启动模拟服务。`deploy` 默认是 plan 模式，可能执行只读预检；加
`--mode apply` 才真正执行。这里执行的是示例项目自己的 `scripts/deploy.sh`，
它的全部作用是往内置示例的 `state/`、`logs/` 下写几个状态文件。这一步只针对
内置示例：跟着本教程走时，不要在自己的项目上执行 `deploy --mode apply`。

```bash
COMPOUNDOPS_HOME="$PWD/../../.demo-home" $COMPOUNDOPS deploy --env test --mode apply
```

环境体检——看这台"机器"上跑着什么、依赖是否健康：

```bash
$COMPOUNDOPS inspect --env test
```

部署后，三个服务的检查都应为 READY。UNKNOWN 表示待核实，SKIPPED 表示当前环境不适用。
请核对磁盘采集位置。自动化可加 `--strict` 要求必要项通过，详见[中文手册](manual-zh.md)。

```bash
$COMPOUNDOPS health --env test
```

每条命令都会在 `.ops/runs/<run-id>/` 留下运行记录（状态、命令日志、证据），
`summary.md` 是给人看的总结。

翻一翻这些历史——`runs list` 列出运行、`runs report` 汇总最近一周（成功率、
部署时间线、失败原因、经验召回情况），`runs show <run-id>` 看单次详情：

```bash
$COMPOUNDOPS runs list
```

```bash
$COMPOUNDOPS runs report
```

```bash
# skip-in-doc-test: run-id 以 runs list 的实际输出为准
$COMPOUNDOPS runs show run-20261015-091525-a360
```

运行目录会一直累积。清理是"先列后删"：`runs prune --keep 100` 只会列出将
删除的内容，确认无误后加 `--yes` 才执行（进行中的运行永不清理）：

```bash
$COMPOUNDOPS runs prune --keep 100
```

回滚预览——默认 plan 模式只展示将执行的命令，不会真的回滚：

```bash
$COMPOUNDOPS rollback --env test
```


## 2. 预览自己的项目

在项目目录执行 `compoundops init --detect --dry-run`，可加 `--json`。先用 `compoundops init --help` 确认支持。只查看文件名，保留现有 manifest。检查模板里的命令、目标和探针，不能把模板占位符当作真实配置。以下两条练习各自创建临时样例，最后仅在样例内生成和校验。可分别复制。

### 已有脚本

`scripts` 模板把 `test.command`、`deploy.command`、`rollback.command` 分别映射到同名的 `./scripts/*.sh`。检测依据是 test 或 deploy 脚本存在，逐项核对实际路径和参数，删除没有的动作。

```bash
(
  set -e
  sample=$(mktemp -d)
  cd "$sample"
  mkdir scripts
  touch scripts/test.sh scripts/deploy.sh scripts/rollback.sh
  compoundops init --template scripts --dry-run
  compoundops init --detect
  compoundops validate
)
```

### Compose

无需 Docker。容器 running 只说明进程状态，HTTP 就绪应核对实际端口、路由和响应。可单独研究 502/503，先检查 API 的 health URL。保留已有部署脚本时，将模板默认的 Compose 操作改成自己的命令。

```bash
(
  set -e
  sample=$(mktemp -d)
  cd "$sample"
  printf 'services: {}\n' > compose.yaml
  compoundops init --template compose --dry-run
  compoundops init --detect
  compoundops validate
)
```

**旧版 v0.22.2** 没有预览。可阅读 [scripts](../src/compoundops/manifest/templates/scripts.yaml) 或 [compose](../src/compoundops/manifest/templates/compose.yaml)。若已按第 1 节完成三服务体检并仍在样例目录，以下命令只在新副本中练习写入。

```bash
cd ../.. && mkdir my-app && cd my-app &&
cp -r ../examples/image-search/scripts . &&
$COMPOUNDOPS init --detect &&
$COMPOUNDOPS validate
```

真实项目只在自行创建的副本中生成，审阅修改后运行 `compoundops validate`。确认命令和目标后才运行 `compoundops inspect --env dev` 或 `compoundops deploy --env test`。默认 plan 也可能执行只读预检并写本地记录。

## 3. 可选接入 Agent

仅在需要时安装 `compound-ops`。插件只提供 Skill，仍需单独安装 CLI。安装会替换目标副本。按需选择 `compoundops skill-install --host codex`、`compoundops skill-install --host claude` 或 `compoundops skill-install --host cursor`。为 Claude Code 安装和检查用户级 Skill 时，优先使用 `$CLAUDE_CONFIG_DIR/skills`，默认使用 `~/.claude/skills`。项目级安装路径不变。只想检查文件时可指定新的临时目录 `--target DIR`。

> 请判断项目适合哪类模板，说明预计创建和保留的文件及已有脚本映射。仅预览，不写入、不连接远端、不执行项目脚本。CLI 不支持预览就说明限制并停止。

**安装 Skill**（让 Agent 工具能用自然语言驱动；Claude Code / Codex / Cursor / DeepSeek Harness
共用同一个技能包，格式遵循开放的 Agent Skills 标准）：

```bash
# 安装到两个共享目录（写入 ~/.claude/skills + ~/.agents/skills）
compoundops skill-install --host all
```

团队推广的推荐方式是**随项目仓库分发**——在项目根目录执行一次并提交，
同事克隆后无论用哪家工具，技能自动就位：

```bash
# cd <你的项目> 后执行；提交 .agents/skills 与 .claude/skills 两个目录
compoundops skill-install --project
```

**只用 Claude Code？也可以装成插件。** 同一个 skill 以插件形式发布在本仓库，
由 Claude Code 负责保持更新：

```text
/plugin marketplace add kufeng76/compound-ops
/plugin install compound-ops@compound-ops
```

**DeepSeek Harness（DSH）** 可直接读取 `--host codex` 或 `--host all` 写入的
`~/.agents/skills`。如需在指定 profile 中管理插件，可选择安装 bundle。
请把 `web` 换成实际使用的 profile 名称，确保命令行能找到 `dsh` 和 `pnpm`。

```bash
# skip-in-doc-test
dsh plugin --profile web add github:kufeng76/compound-ops#v0.25.0
compoundops skill-check
```

桌面版可在插件页的 **Add plugin** 中粘贴 `github:kufeng76/compound-ops#v0.25.0`。
请使用包含版本标签的完整 Git 地址，npm 上的同名包属于其他项目。
bundle 只提供 skill，CLI 需单独安装。重启该 profile 后加载插件。

预览前请同时更新 Skill 与 CLI。旧版 Skill 可能自动写配置或投递反馈。首次试用可用[Two tasks · 双语试用卡](trial.md)手动反馈。只有核对过目标与命令，才请 Agent 运行只读体检。

### 升级到新版本

发新版只打新 tag、不改写旧 tag。升级顺序：先更 CLI、再重装 skill：

```bash
pip install --upgrade cumulops
```

仅当原先用 `--host all` 安装时，才执行下面这一步。

```bash
compoundops --version && compoundops skill-install --host all
```

项目级分发的 skill（`--project` 提交进项目仓库的那份）由维护者在各项目里
重跑 `compoundops skill-install --project` 后统一提交升级。

升级完成后验证两端一致（看输出 `overall: ok` 即正常；该命令本身恒 exit 0，
漂移也只是提醒不报错）：

```bash
$COMPOUNDOPS skill-check
```

如果你是通过 Claude Code 插件安装的，skill 由 Claude Code 自身管理更新、无需跑
`skill-install`，升到新版本用 `claude plugin update compound-ops@compound-ops`。
`skill-check` 同样会检查这份副本（标注 `[claude code plugin]`），发现漂移时给出
修复用的 `claude plugin` 命令——这时再跑 `skill-install` 只会多装出重复的一份。

DSH 副本会标注 `[deepseek harness bundle]`。若未显示 `match`，请核对并按提示执行
该 profile 的 `dsh plugin` 命令。桌面版更换版本时，先移除旧插件，再粘贴新版本的
Git 地址。装好后再跑一次 `skill-check`，无需另跑 `skill-install`。

## 目标环境在 PaaS/运维平台上？

部署目标不在 SSH 主机、而在 PaaS 平台或专有运维管理平台的项目，用
`--template platform-cli` 脚手架——manifest 之外还会直接生成四个可执行的
`scripts/paas-*.sh` wrapper 骨架（改 API 地址 / 鉴权 / 应用名三处即可用）；
其余按平台接入指南操作（六问调研、字段映射）：
[docs/platform-integration-zh.md](platform-integration-zh.md)。

## 要通过 iBMC 远程装系统？

给华为服务器（iBMC / Redfish）远程装操作系统的场景，用
`--template ibmc` 脚手架——manifest 之外直接生成两个可执行 wrapper
（`scripts/ibmc-status.sh` 只读状态 + `scripts/ibmc-install-os.sh` 装机触
发），lab / prod 双环境，prod 走审批链。接入流程（调研映射、只读优先、
审批门）见 [docs/ibmc-provision-zh.md](ibmc-provision-zh.md)。

## 要做数据库实例运维（MySQL / PostgreSQL）？

给 MySQL / PostgreSQL 实例做状态巡检与备份，用 `--template mysql` /
`--template postgres` 脚手架——各生成两个可执行 wrapper（`*-status.sh`
只读状态 + `*-backup.sh` 备份任务），lab / prod 双环境，prod 走审批链。
接入流程（调研映射、只读优先、备份审批门）见
[docs/db-ops-zh.md](db-ops-zh.md)。

## 要做 AI/算法服务运维？

模型 Web（容器交付）+ 远端推理/提取服务 + 向量库形态的项目，用
`--template ai-service` 脚手架——预置 curl command 型健康检查、`docker logs`
日志通道、`docker inspect` 版本采集、容器/加速器（GPU/NPU）视角 diagnose
facts、长时建模任务（`verify: health`）与数据盘涨盘规则。该形态的实战范例
（接入耗时、拦截过什么事故）见
[docs/benchmark-case-template-zh.md](benchmark-case-template-zh.md)。

## 下一步

- **使用与操作手册（命令参考 / 退出码 / manifest 字段 / FAQ）**：[docs/manual-zh.md](manual-zh.md)
- **团队推广 checklist（接入 SOP / 团队约定 / 成效指标 / 常见坑）**：[docs/adoption-checklist-zh.md](adoption-checklist-zh.md)
- **标杆案例模板（一页/项目，含 reid-eval-pilot 真实示例）**：[docs/benchmark-case-template-zh.md](benchmark-case-template-zh.md)
- 安全模型（READ/PLAN/APPLY、生产审批门、脱敏）：[docs/security-model.md](security-model.md)
- 架构与范围：[docs/architecture.md](architecture.md)
- 经验闭环规范：[docs/experience-loop.md](experience-loop.md)

## Windows PowerShell

安装 CLI 后，在 Windows PowerShell 5.1 中打开空目录，执行以下本地检查。上面的
image-search 示例依赖 Bash。

```powershell
compoundops init --template empty
compoundops validate
compoundops inspect --env dev --json
```

检查输出中的系统、磁盘和内存。默认模板还会检查示例服务，未安装时可能显示失败。
inspect 退出码 0 代表采集流程完成。系统、磁盘、内存全部不可用时退出码为 1。
通过 SSH 管理 Linux 时，保留默认 POSIX 目标，
使用 OpenSSH 密钥和 Linux 路径。Windows SSH 目标需在环境或主机角色上声明
`platform: windows`，详见[手册](manual-zh.md#windows)。
