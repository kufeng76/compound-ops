# 示例：一套 manifest 描述多套部署拓扑（环境作用域服务）

> 对应 v0.19.0。问题背景：服务是全局声明的，当一份 manifest
> 声明了多套互相独立的 SSH 环境时，在第二套环境上 `health` 仍会探测第一套
> 拓扑的服务并报 FAILED。v0.19.0 起可用两种方式把服务限定在所属拓扑内。

## manifest 片段

```yaml
environments:
  cluster-a:                 # 第一套拓扑：Web 抽取集群
    type: ssh
    host: host-a
    hosts:
      web: {host: web-1}
      extract: {host: extract-1}
  site-b:                      # 第二套拓扑：B 站点中心
    type: ssh
    host: site-b-center
    hosts:
      ingest: {host: site-b-ingest}

services:
  web:
    type: process
    host: web                 # 绑定角色：site-b 环境没定义 web 角色
    health: {type: process, pattern: nginx}
  ingest:
    type: process
    host: ingest
    health: {type: process, pattern: ingester}
  shared-api:                 # 显式枚举：两套拓扑都要探测
    type: process
    environments: [cluster-a, site-b]
    health: {type: port, port: 8000}
```

两条作用域规则：

1. **`environments:` 显式枚举**——服务只参与所列环境；未列出的环境里记
   SKIPPED 并附原因。
2. **`host:` 角色缺席自动跳过**——声明了 `host` 的服务，在「有 `hosts:`
   角色表但未定义该角色」的环境里记 SKIPPED。无 `hosts:` 表的环境保持
   旧行为（回退到环境主目标执行，兼容单目标项目）。

## health 在第二套拓扑上的输出

```bash
compoundops health --env site-b --mode read
```

```text
health my-project/site-b: READY
  web [web]: SKIPPED — host role 'web' not present in environment 'site-b'
  ingest [ingest]: READY — pattern 'ingester' matched
  shared-api: READY — port 8000 open
  run record: .ops/runs/run-20261122-...
```

要点：SKIPPED 服务**不影响 overall**（不算 FAILED 也不算 DEGRADED），
health 的总评反映的是所选拓扑自身的健康——这正是预期行为。

## 其它工作流的行为

- `inspect`：services 列表带 SKIPPED 条目与原因；
- `diagnose`：只对范围内服务取证，报告末尾列出
  「Out-of-scope services (not probed)」；`--service` 指定越界服务时返回
  配置错误（退出码 3），原因同上；
- `verify` / `deploy` 失败日志采集：同样跳过越界服务的日志通道。
