# 案例:edge-router-appliance(交付形态:PaaS/一体机)

> 真实项目案例(数字以现场输出为准,缺项标待补)。填写模板见
> [benchmark-case-template-zh.md](../benchmark-case-template-zh.md)。

**一句话**:一体机交付的平台类产品(组件化安装于 /opt/edge-router-appliance,
systemd 托管),CompoundOps 承担组件级健康巡检、数据库备份任务与
发布前只读比对取证。

## 接入

- 接入日期:2026-11(数据库备份链路先行);版本 v0.16.0→v0.19.0 持续跟进
- 实际耗时:【待补:常态接入总耗时;MySQL 备份链路当天完成】
- 所用模板:`mysql`(db-ops 模板,2026-11-10 实测)
- manifest 关键声明:MySQL 组件健康检查(systemd 服务 + 版本探测)、
  `tasks.backup`(gzip 全量备份,输出路径回显进 run 记录)、operator 侧
  密码环境变量声明(redaction 实测零泄漏)
- 接入时踩的坑:
  1. 服务器默认 bind-address=127.0.0.1 且无远程账号——改为 0.0.0.0(cnf
     .bak 保留)+ 防火墙放行 3306 + 专用账号授权(一次性的环境前置,
     与 CompoundOps 无关但记入接入成本)
  2. READ 白名单误拦引号内分号(2026-11-19):发布前比对的
     Python fact 带分号正则被拦,且 diagnose 静默成功不报
     → v0.18.2 修复(引号感知扫描 + fact 失败进 failing_signals)
  3. 本地探针相对路径(2026-11-20)→ v0.18.1 修复

## 运行数据

- MySQL 备份链路(2026-11-10 实测,run-20261110-111947-0083):24K gzip
  dump、13/13 表(9 表有数据)、完成标记写入;inspect+health READY
  (MySQL 8.0.37、连接数、uptime 与重启时间吻合);备份证据与 run 记录中
  密码字符串 0 次出现(redaction 验证)
- 【待补:常态巡检/备份的月度 runs 数字——`runs report` 现场导出】

## 拦截/加速的实例

- **发布前依赖与构建产物比对(2026-11-19)**:发布前需对当前提交的前端
  构建产物与线上依赖做只读比对,manifest fact 用带分号正则的 Python 一行
  解析 nginx alias 配置。
  → 机制:`diagnose --mode read` 只读取证(该场景直接促成了两个
  修复:引号感知白名单 + fact 失败可见性)
  → 结果:比对从手工 ssh 拼命令变为声明式 fact;v0.18.2 后正则不再被误拦
- **备份任务留痕(2026-11-10)**:数据库备份从 cron 黑箱变为 run 体系内
  任务——产物路径、耗时、完成标记全进 evidence,失败可直接 `runs show`。
  → 机制:`init --template mysql` + `tasks.backup`

## 经验沉淀

- 【待补:经验库条目——项目稳定运行后经 `experience learn` 沉淀】
- 组织库 promote:无

## 团队评价与教训

- 项目组连续两天通过 `compoundops feedback` 报出两个真实缺陷(引号内分号误拦、本地探针路径)
  且均在一个版本内修复回装——反馈闭环可用性得到实证
- 如果重来:【待补】
