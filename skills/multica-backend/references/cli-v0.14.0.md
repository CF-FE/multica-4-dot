# Multica v0.14.0 CLI 与权限变化

官方 `v0.14.0` 于北京时间 2026-12-02 17:50 发布，tag 指向 `3d2dbf62ad2030b0617ce0db2ba1d88496f94e69`。下列变化按目标发行的源码及文档核对。[官方发布说明](https://github.com/multica-ai/multica/releases/tag/v0.14.0) · [固定版 CLI 文档](https://github.com/multica-ai/multica/blob/v0.14.0/CLI_AND_DAEMON.md)

## 按任务查命令

用 `multica <命令组> --help` 和 `multica <命令组> <操作> --help` 核准语法。完整命令按上方固定版官方文档查阅。

| 场景 | 入口 |
| --- | --- |
| 查任务与在途执行 | `issue get`、`issue runs --active`、`issue run-messages`。修改依赖前用 `issue list --blocked`、`issue get` 检查前序。 |
| 核交接对象 | `project workflow get` 查步骤，`squad get` 查 `handoff_mode`，`squad briefs` 查对成员生效的说明。自动派发受未完前序限制，具名派发后仍须核目标 Run 和实际接手。 |
| 查工作区知识库 | 仅在 Docs 任务中按需读[知识库指南](knowledge-base.md)。`doc --help` 列出搜索、目录、文档、历史与讨论操作。 |

## CLI 与操作回执

- `autopilot deliveries <id> [--limit N] [--offset N] --output json` 可查询 webhook 投递，包括未生成 Run 的投递。默认取 20 条，服务端最多返回 100 条。按投递的 reason 或 error 排查，并核对实际关联 Run。[官方命令实现](https://github.com/multica-ai/multica/commit/4110450689510d88de2a977af024e373d8eb1ff2)
- Issue 写入带 `--no-start` 时，新版 CLI 根据服务端的 `run_outcome.reason_code=run_suppressed` 提示本次变更抑制了原本会启动的 Run。较早服务端可能只返回 `deferred`，新版 CLI 也会保持静默。需要确认是否实际执行时，读回原 Issue 和 Run。[官方回执处理](https://github.com/multica-ai/multica/commit/7f3a25c11ec8a836b55d646c5aed2deaf7ded3da)
- `agent env get` 和 `agent env set` 的输出遮蔽环境变量值。验收配置时核对必要的键和配置生效结果。获准查看 Run 时，如目标 Agent 启用了限制工具详情，服务端可能给出 `details_hidden` 并省略工具输入输出。用获准的原始产物或由有权身份读回，保留实际可见范围。[官方 CLI 变更](https://github.com/multica-ai/multica/commit/15271962b18937b6c524e64f07943b6d32d17be3) · [Run 日志权限](https://github.com/multica-ai/multica/commit/105434734b00f89c5aa8846c6d49a7f2134f5a9d)

## 服务端与接入

- 自托管启用 `ACCESS_ALLOWED_EMAILS` 后，登录及已认证 API 都检查账号。被排除的身份会遇到 `403 access_not_allowed`，范围包括用户 PAT、Daemon 和 Agent Run 凭据。若使用此配置，升级时核对实际操作者、运行时所有者和 MCP 专属账号能按原权限访问。[官方自托管配置](https://github.com/multica-ai/multica/blob/v0.14.0/SELF_HOSTING_ADVANCED.md#signup-controls-optional)
- 上游移除了旧 Cloud Runtime 的 `mcn_` 认证。v0.14.0 提供基于 AWS KMS 的可选 Agent 配置加密，已启用时将密钥可用性、恢复和回退纳入隔离验收。Compose 如果启用 `collab`，把该镜像也纳入同版切换，并验证文档协同。[令牌与 Cloud Runtime 变更](https://github.com/multica-ai/multica/commit/1fe02b80bda83e8fdc26d20c9c332d7520900a70) · [加密配置](https://github.com/multica-ai/multica/blob/v0.14.0/SELF_HOSTING_ADVANCED.md#agent-secret-encryption) · [固定版 Compose](https://github.com/multica-ai/multica/blob/v0.14.0/docker-compose.selfhost.yml)

## 2026-12-03 核对范围

| 项目 | 证据 |
|---|---|
| 官方版本与 CLI 差异 | GitHub Releases 与 tag 提交已核对。命令与权限变化按上游源码核对。 |
| 腾讯云服务端 | 北京时间 14:09 完成切换。前后端均为 `v0.14.0`，SQL 迁移数 `779 → 786`，与隔离演练一致。API readiness 和 Web 检查通过。 |
| mac-work | 服务端切换后，CLI 与运行中 Daemon 均读回 `0.14.0`，`cloud-work` 的三个运行时在线，心跳读回北京时间 14:11。 |
| Vultr MCP | 运行发行 `0.1.0-45253939224d`。仓库契约与网关测试 97 项通过，已部署 MCP 从升级后的腾讯 `v0.14.0` 实例读通项目、Issue 和指定 Run。生产写入及实际领单待获准后验证。 |
