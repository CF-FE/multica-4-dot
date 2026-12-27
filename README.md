# multica-4-dot

> **维护入口已于 2026-12-27 切换。** 新件的 V3 协作规范、项目分工、专业 Skill、角色库和交付契约统一在 [workflow-by-multica](https://github.com/CF-FE/workflow-by-multica) 维护，契约只从该仓发布。平台 MCP、授权服务、接续、备份和运维工具由 [multica-platform](https://github.com/CF-FE/multica-platform) 维护。Hindsight 显示名为 workflow-by-multica，bank ID 仍为 multica-4-dot。本仓未归档，以下旧入口仅供原卡和固定版本追溯，不用于新派工或发布。

从[全局服务职责与协作](docs/service-responsibilities.md)开始。按任务查负责人、决策依据、执行许可和交付证据。实际进度与验收以所属 Multica 项目和原卡为准。凭据和私有运行配置留在部署环境。

## 日常协作

| 要办的事 | 现行入口 |
| --- | --- |
| 交办、复审与交接 | [岗位分工](skills/workspace-coordination/SKILL.md) · [G8 提案](skills/workspace-coordination/SKILL.md#g8-如何提出值得采纳的建议) · [自部署工作流](docs/deploy/self-hosted-workflow-routing.md) · [ADR-010](docs/decisions/010-self-hosted-workflow-routing.md) |
| 按交付契约协作 | [v3 协作方案](docs/v3/project-collaboration-proposal.md) · [通用交付契约](docs/v3/contracts/delivery.md) · [首件执行方案](docs/v3/project-collaboration-implementation-plan.md) · [ADR-011](docs/v3/decisions/011-delivery-contracts.md) |
| 召回经验、记录选择与结果 | [决策召回与结果回收](docs/decision-recall-loop.md) · [ADR-008](docs/decisions/008-decision-recall-and-outcomes.md) |
| 查授权、执行前重验、核回执 | [Authorization Guard](authorization/README.md) · [操作 Skill](skills/authorization-guard/SKILL.md) |
| 解阻、等待与防重 | [原生唤醒](docs/native-wakeup-cloud.md) · [云端巡查](docs/g8-project-patrol-prompt.md) · [解阻操作](docs/unblock-operations.md) · [设计与验收](docs/project-unblock-loop.md) · [ADR-006](docs/decisions/006-project-unblock-loop.md) |
| 核收跨端请示与回程 | [T5 工作区接入](docs/deploy/t5-workspace-from-scratch.md) · [交接契约](docs/v2-handoff-contract.md) · [私聊核证](docs/g8-private-approval-install.md) · [Run 异常补报](docs/tencent-run-reporter.md) |
| 建岗与组队 | [工作区接入](docs/deploy/workspace-squad-onboarding.md) · [角色库](docs/role-library.md) · [运行时选型](docs/harness-role-guide.md) · [协调员 Mike](docs/harness-role-guide.md#工作区协调员-mike) · [小队专精](docs/squad-specialization.md) |
| 复用小队方法 | [开发](docs/development-reuse.md) · [质量](docs/quality-review-methods.md) · [运维](docs/ops-squad-index.md) |

## 部署与维护

| 范围 | 入口 |
| --- | --- |
| 自部署 Multica | [全链路升级清单](docs/multica-upgrade-checklist.md#通用执行清单) · [腾讯云升级与回退](docs/tencent-upgrade.md) · [本地 CLI](#本地-multica-cli-升级) · [unblock 兼容](AGENTS.md#unblock-版本兼容) |
| 后端调用 | [后端 Skill](skills/multica-backend/SKILL.md) · [认证与调用](skills/multica-backend/references/access.md) · [知识库](skills/multica-backend/references/knowledge-base.md) · [v0.16.0 CLI](skills/multica-backend/references/cli-v0.16.0.md) |
| MCP 与云端插件 | [服务端与契约测试](mcp/README.md) · [装配素材](plugin/) · [部署手册](deployment/multica-backend/README.md) · [接入决策](docs/backend-integration.md) · [兼容约定](docs/decisions/005-upstream-compatibility.md) · [工程验收](docs/multica-backend-tasks.md) |
| 原生接续 | [从零部署](docs/deploy/adr-009-from-scratch.md) · [ADR-009](docs/decisions/009-native-continuation-and-shadow-checkpoint.md) · [接续预览](deployment/continuation-preview/README.md) · [生产接续](deployment/production_cycle/README.md) |
| 项目记忆 | [Skill 发布与回退](deployment/hindsight/README.md) · [win-work 接入](docs/win-work-hindsight.md) |
| 签名与网络 | [PowerShell 签名](deployment/workspace-signing/README.md) · [Multica Go 与 iPhone IKEv2](docs/tencent-multica-go-ikev2.md) |

[交付与解阻图解](docs/share-doc/README.md) · [v3 4+1 架构视图](docs/share-doc/v3/README.md) · [协作验证地图](docs/share-doc/v2/verification-map.html)及[维护说明](scripts/verification-map/README.md) · [Squad 参考图](https://kejun.github.io/squad-verification-map/)

## 历史资料

已退役的清单和提案链接到固定提交。其余历史资料在 [docs/archive](docs/archive/) 按主题只读归档。新操作按上面的现行入口办理。

| 时期 | 保留依据 |
| --- | --- |
| 插件 v0.1 | [能力范围](https://github.com/CF-FE/multica-4-dot/blob/7a3f27e4fa6232db9727b532448355b3c7ae0da4/docs/plugin-inventory.md) · [初期验证门槛](docs/archive/插件与升级/validation-plan.md) |
| 2026-11 | [v0.11 工作流与旧桥退役](docs/archive/工作流与接续/workflow-reporting.md) · [候选版隔离验证](docs/archive/插件与升级/multica-backend-candidate.md) · [两台工作机记忆安装报告](docs/archive/项目记忆/hindsight-installation-report-2026-11-20.md) |
| 2026-11-29 至 12-02 | [旧决策自动交接的上线与退役](docs/archive/工作流与接续/decision-handoff.md) |
| 2026-12-03 | [补报与接续提案](https://github.com/CF-FE/multica-4-dot/blob/7a3f27e4fa6232db9727b532448355b3c7ae0da4/docs/decision-reporting-and-run-continuation-proposal.md) · [私聊批准试验](https://github.com/CF-FE/multica-4-dot/blob/7a3f27e4fa6232db9727b532448355b3c7ae0da4/docs/g8-private-approval-proposal.md) |
| 2026-12-12 | [生产接续分期规划](docs/archive/工作流与接续/production-continuation-plan.md) · [当期验收](docs/archive/工作流与接续/production-continuation-acceptance.md) |

本地历史资料和回放脚本按主题存于 `docs/archive/本地/`，从其中的 README 查阅。仅迁移测试依赖的三个入口保留在 `docs/v2/`。这两处本地内容均不随仓库分发。

## 本地 Multica CLI 升级

适用于 macOS 上通过 Homebrew 安装的 Multica CLI。在仓库根目录运行以下命令。[升级脚本](scripts/upgrade-multica-cli.sh)

```bash
# 只读检查当前 CLI 版本、官方 tap 同步状态和本地配方版本
./scripts/upgrade-multica-cli.sh --check

# 更新 Multica tap、升级 CLI 并显示升级后的版本
./scripts/upgrade-multica-cli.sh
```

脚本保留旧版 CLI。系统启用静态 PAC 时，Git 和 Homebrew 使用其首选路由。使用按域名分流的 PAC 时，可以通过 `MULTICA_UPGRADE_PROXY` 指定下载代理。`NO_PROXY` 和 `no_proxy` 沿用调用环境。Daemon 的代理与内网直连规则由宿主启动配置提供，按宿主升级清单读回。[宿主 CLI 和 Daemon](docs/multica-upgrade-checklist.md#2-宿主-cli-和-daemon)
