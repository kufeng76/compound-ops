# 案例:doris-loopback-lab(交付形态:compose)

> **实验室案例**(标注:数据在合成样本与本地容器上产生,非生产运行数字)。
> 真实项目 edge-router-appliance 的演练回环环境;填写模板见
> [benchmark-case-template-zh.md](../benchmark-case-template-zh.md)。

**一句话**:S3/Doris 数据链路的本地回环演练场(docker 容器 + 合成样本),
CompoundOps 承担演练任务编排、样本服务健康检查与故障注入后的只读取证。

## 接入

- 接入日期:2026-11(随 edge-router-appliance 试点延伸);版本 v0.16.0(问题报告时核对)
- 实际耗时:【待补:lab manifest 首次成形耗时】
- 所用模板:【待补:手写/custom;复用的 local-docker.py 与 .venv 解释器路径
  已在 manifest 声明为只读命令】
- manifest 关键声明:本地 local 环境(容器化样本服务)、custom `run` tasks
  驱动演练步骤、日志通道走 READ 白名单命令、`diagnose --service s3` 按
  服务取证
- 接入时踩的坑:
  1. 相对路径两义性(2026-11-20):同一份 manifest 里 `run` 任务
     的 `.venv/bin/python` 能解析,health/diagnose 探针却按调用方目录解析
     → v0.18.1 统一 local 探针 cwd=project-dir 后消除,manifest 相对路径
     两处通用,绝对路径 workaround 移除
  2. 日志 READ 白名单要求单独在 manifest 声明(报告人原话:已按手册处理,
     不算缺陷)

## 运行数据

- 【待补:lab 演练次数与 runs 数字——lab 环境运行记录可随时用
  `runs report` 导出】
- 故障样本:S3 正样本 PUT 返回 InternalError(合成注入),`diagnose --json`
  一次采集即定位到样本服务(2026-11-20 run-20261120-095236-6e9f)

## 拦截/加速的实例

- **演练取证标准化(2026-11-20)**:故障注入后取证从"人进容器翻日志"变为
  `compoundops diagnose --service s3 --symptom ... --json` 一条命令,
  bundle/report 直接给到 agent 做假设推理。
  → 机制:`diagnose --service` 服务级取证 + READ 白名单命令通道
  → 结果:单次演练取证从手工十数分钟降到一条命令;且该 lab 连续两天报出
    两个真实缺陷(引号内分号误拦、本地探针路径),反馈闭环(compoundops feedback → 修复 → 回装)
    即为实证

## 经验沉淀

- (lab 案例)主要产出是上游改进:引号内分号误拦(v0.18.2 修)、
  本地探针 cwd(v0.18.1 修)
- 组织库 promote:无

## 团队评价与教训

- 【待补:演练使用者一句话评价】
- 如果重来:第一天就用相对路径写全 manifest(早期版本只能用绝对路径
  workaround)
