# CompoundOps 团队推广 Checklist

目标读者:要把一个团队/项目接入 CompoundOps 的接入手(通常是项目维护者或团队
技术负责人)。按顺序走完,大约 30~60 分钟完成首次接入;第 2、3 节是长期约定,
建议原样抄进项目 README。

配套文档:十分钟上手见 [quickstart-zh.md](quickstart-zh.md);命令细节见
[manual-zh.md](manual-zh.md);标杆案例模板见
[benchmark-case-template-zh.md](benchmark-case-template-zh.md);已归档案例见
[benchmarks/](benchmarks/)(scripts 型 reid-eval-pilot、compose 型
doris-loopback-lab 实验室案例、PaaS 型 edge-router-appliance);多拓扑 manifest 见
[examples/env-scoped-services.md](../examples/env-scoped-services.md)。

## 0. 接入前判断(5 分钟)

- [ ] 交付形态是哪类?`scripts`(已有脚本)/ `compose`(docker-compose)/
      `web-service` / `platform-cli`(PaaS/专有平台)→ 决定用哪套
      `init --template`
- [ ] 目标环境:本机(local)还是 SSH(ssh)?SSH 环境先**手工 ssh 一遍**确认
      BatchMode 免密可用(密钥/agent 就绪)——这是最常见的接入阻塞点
- [ ] 列出项目**已有的** test/deploy/rollback 脚本。接入原则:复用、绝不发明
      新自动化;没有脚本的动作先不声明
- [ ] 有生产环境吗?有 → 本节就要想好 protected 与审批流程(见 1.7)

## 1. 首次接入(接入手,约 30 分钟)

1. **装 CLI**(操作机):推荐 `uv tool install`(或 venv + pip;系统 pip 受
   PEP 668 限制时不要硬闯)。`compoundops --version` 确认。
2. **skill 随仓库分发**:`cd <项目> && compoundops skill-install --project`,
   提交 `.claude/skills/` 与 `.agents/skills/` 两个目录——队员克隆后无论用
   Claude Code / Codex / Cursor,技能自动就位,无需各自安装。
3. **生成 manifest**:`compoundops init --detect`(或手选模板),与团队面谈
   填写:环境(dev/test/prod,prod 标 `protected`)、服务与健康检查、日志
   通道(文件路径或 `docker logs` 命令)、依赖只读探测、既有脚本、secrets。
4. **迭代校验**:`compoundops validate` 直到 OK;每条 advisory 逐条确认
   "这是有意的"(例如 secrets 未在本 shell 设置是预期)。
5. **只读冒烟**:`compoundops inspect --env dev`;服务起来后
   `compoundops health --env dev`。看到 READY 再继续。
6. **声明 `project.version_command`**:`runs report` 的部署时间线只收带版本的
   deploy(回答"目标机上实际在跑哪个镜像"这类问题)。
7. **生产环境三件事**:
   - manifest 里 `protected: true`(名字叫 prod/production 的环境自动保护);
   - 团队内同步审批链操作说明(v0.10+):生产 apply 需要人在**自己的终端**
     执行 `compoundops approve ...`(TTY 输入摘要尾确认),agent 只转告命令;
   - 决定是否开 `two_person_approval: true`(双人复核)。
8. **(组织可选)**:安全基线 `$COMPOUNDOPS_SAFETY_BASELINE`(安全团队下发)、
   组织经验库 `$COMPOUNDOPS_ORG_EXPERIENCES`(指向组织库 clone,声明
   `project.team` 选择团队作用域)。

## 2. 团队约定(接入时定好,写进 README)

- [ ] **manifest 维护责任人**:谁改谁审,变更走 PR;环境拓扑变化(换机器、
      加服务)必须同步 manifest——它是 CompoundOps 认识项目的唯一方式
- [ ] **经验审核节奏**:
      - incident 复盘后 24 小时内 `compoundops learn`(产候选);
      - 每周固定时段人审候选(`compoundops experience verify`,人工动作,
        agent 不得代办);
      - verified 且有跨项目价值的 `experience promote` 进组织库
- [ ] **升级顺序**(发新版时由维护者执行):先升 CLI → 重跑
      `compoundops skill-install --project` → `compoundops skill-check`
      确认 `overall: ok` → 提交
- [ ] **apply 纪律**:deploy/rollback 默认 plan,看懂计划再 apply;生产走
      审批链;同检出同时只有一个 apply(本地互斥,blocked 即等待)
- [ ] **`runs prune` 只由维护者执行**,且永远先列后删(不加 `--yes` 先看清单)

## 3. 成效指标(接入 2~4 周后回看)

- [ ] `compoundops runs report`:成功率、部署次数趋势、失败原因分布
- [ ] 经验侧:候选数 / verified 数 / **preflight 拦截次数**(report 与
      `runs audit` 可查)——"同一类事故第二次被拦"是核心价值指标
- [ ] 实际接入耗时(对比估算),填一页标杆案例(用模板,归档到
      [benchmarks/](benchmarks/))
- [ ] 团队反馈:诊断时证据是否够用(`diagnose` 的 bundle/report 是否直接
      支撑了定位)

**指标口径**(全部可从 `.ops/` 数据直接计算,不需要额外上报):

| 指标 | 口径(数据源) | 健康参照 |
|---|---|---|
| 运行成功率 | `runs report` 的 success/total(run.yaml 的 status) | 稳态 ≥90%(接入初期低是正常的:原来黑箱跑的脚本现在如实计数了) |
| 部署可回溯率 | 有 `evidence/<task>-output.txt` 的 apply / 全部 apply(`runs audit`) | 100%(v0.2.3 起必然,低于它=有绕过体系跑的部署) |
| 审批覆盖 | 生产 apply 带 approvals 记录的比例(`runs audit` 的审批链列) | 100%(protected 环境强制) |
| 经验转化 | verified / (verified+candidate)(`experience list`) | 每周人审后候选积压 ≤3 条 |
| 拦截收益 | preflight 拦截次数(`runs report` 的 preflight-blocks 计数) | ≥1 即价值实证;每条被拦经历应能在经验库找到对应条目 |
| 诊断自助率 | diagnose run 后 24h 内未升级人工登录目标机的比例(人工复盘记录) | 目标逐步上升;非强制 |

## 4. 常见坑(实测记录)

| 坑 | 处置 |
|---|---|
| 系统 pip 报 PEP 668 externally-managed | 用 `uv tool install` 或 venv |
| SSH 探测全部失败 | 先手工 `ssh <user>@<host> true` 跑通 BatchMode;再看 bastion/connect_timeout 声明 |
| `.ops/runs/run.lock` 残留导致 apply blocked | 持有者进程已死会自动夺锁(stderr 有提示);异主机锁按提示人工删除 |
| `runs show` 遇到二进制 summary | 自动降级为基础记录,不是故障 |
| 长任务(建库/回填)ssh 断连打断 | tasks 里声明超时上限;断线后按 run 记录的证据续查 |
| secrets 校验 advisory | 未在当前 shell 设置是预期,不是错误 |
