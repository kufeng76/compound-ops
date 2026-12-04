# 标杆案例模板(一页/项目)

每接入一个标杆项目,用本模板填一页:接入成本与拦截收益都要有数字,说服力来
自实例。交付形态建议各树一杆:scripts 脚本交付型 / compose 容器编排型 /
PaaS 平台型。填写后的案例提交到本仓库 `docs/benchmarks/` 目录。

配套:[adoption-checklist-zh.md](adoption-checklist-zh.md);已归档案例见
[benchmarks/](benchmarks/) 目录。

---

## 模板正文(复制以下内容填写)

# 案例:【项目名】(交付形态:scripts|compose|PaaS)

**一句话**:【项目做什么;CompoundOps 在其中承担什么】

## 接入

- 接入日期:【YYYY-MM-DD】;CompoundOps 版本:【vX.Y.Z】
- 实际耗时:【X 小时】(对照 checklist 预估);参与人:【1 人名/角色】
- 所用模板:【--template 值】;复用的既有脚本:【test/deploy/rollback 原路径】
- manifest 关键声明:【N 个服务健康检查 / 日志通道方式 / M 个 tasks /
  version_command / protected 与审批方式】
- 接入时踩的坑:【1~3 条,带处置】

## 运行数据(截至【YYYY-MM-DD】)

- `runs report`:【N】次运行,成功率【X%】,【M】次部署
- `runs audit`:【K】条 apply 记录;审批链使用:【次数/是否双人】
- 经验库:候选【a】条 / verified【b】条;**preflight 拦截【c】次**

## 拦截/加速的实例(最有说服力的部分,至少 1 条)

- 【日期】【事故/风险】:【发生了什么】
  → CompoundOps 机制:【recall 拦截 / diagnose 证据 / runs 回溯 / 审批链】
  → 结果:【避免的损失或节省的时间,尽量量化】

## 经验沉淀

- 【EXP-xxxx】(【状态】):【一句话教训】
- 组织库 promote:【有/无,哪些】

## 团队评价与教训

- 【引用 1~2 条真实反馈】
- 如果重来:【会改变的一个做法】

---

## 填写示例:reid-eval-pilot(scripts 交付型,真实数据)

# 案例:reid-eval-pilot(交付形态:scripts)

**一句话**:双模型车辆 ReID 建库与检索对比工具(本地 Web + 远端提取/向量服务),
CompoundOps 承担部署、建库任务、健康巡检与故障证据采集。

## 接入

- 接入日期:2026-10-13;当前版本 v0.17.0(操作机 CLI 0.16.0 核对)
- 首次接入约半天(含环境面谈);manifest 重写(v0.4.0 时代)约 1 小时;参与 1 人
- 模板:scripts;复用项目已有 `scripts/deploy.sh` / `rollback.sh` /
  `sync-to-test.sh`,未发明任何新自动化
- 关键声明:5 个服务健康检查(对比 Web + 两套提取服务 + 两个向量库,全部
  command 型 curl 探测)、`docker logs` 日志通道、6 个 tasks(scan/build/
  status/library-ids/code-version/vector-containers)、`version_command`=
  docker inspect 镜像、`resources.disk` 只查数据盘 /data1、`diagnose.facts`
  两条容器视角事实;test 环境为 ssh
- 踩的坑:目标机 /usr/local/lib 旧 libcurl 盖住系统库导致 curl 全家不可用——
  以 `environments.test.env` 声明 LD_LIBRARY_PATH 一次性绕行(原 5 条命令
  各写一遍前缀);宿主缺陷须单独审批修复,不混入项目配置

## 运行数据(截至 2026-11-14)

- `runs report --all`:累计 59 次运行,成功率 85%,12 次部署(92%)
- `runs report`(近 30 天):21 次运行,成功率 95%(稳态;最后一次运行 10-21)
- `runs audit`:13 条 apply(12 成功 1 失败);审批链未使用(test 非
  protected,按设计不拦)
- 经验库:候选 2 条(均 candidate 待人审);经验 recall 命中 15 个运行
  (EXP-0001 ×15、EXP-0002 ×15,近 30 天);preflight 拦截累计 1 次
  (deploy 前置检查挡下高严重度风险)

## 拦截/加速的实例

- **容器证据盲区(2026-10-13 复盘 P1-2)**:一次故障的全部证据都在
  `docker logs` 里,当时的 diagnose 一条都没采到,定位全靠人肉登录。
  → 机制:`services.logs.command` 声明日志通道 + `diagnose.facts` 声明
  `docker ps -a`/`docker inspect` 容器事实 + v0.7.1 证据完整落盘(修复了
  16KB 截断丢中段的问题——该缺陷正是本项目通过 `compoundops feedback`
  报上来的)
  → 结果:后续 3 次 diagnose 全部带完整容器视角证据,不再依赖登录目标机
- **建库任务游离体系外(复盘 P2-1)**:16~40 分钟的建库过去只能
  `docker exec -d` 手工后台跑,无记录、无证据、中断只能重来。
  → 机制:tasks 声明(scan/build/status,verify: health)
  → 结果:建库进入 run 体系,输出/耗时/证据可回溯,失败可直接 `runs show`

## 经验沉淀

- 2 条候选(磁盘水位告警噪声 P1-1、容器证据盲区 P1-2 相关),EXP-0002 待人审
- 组织库 promote:暂无(组织库刚随 v0.11.0 上线)

## 团队评价与教训

- 「诊断时证据够不够用」的答案是:够——manifest 注释里记录的排查推理全部
  引用 commands.log 与 evidence 文件,不再引用聊天记录
- 如果重来:第一天就声明 `version_command`(部署时间线前 12 次 deploy 没有
  版本标注,回溯"哪次部署带上了哪个修复"只能靠时间戳猜)
