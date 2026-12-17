# Multica v0.16.0 CLI 与服务端差异

腾讯云目标版本 [v0.16.0](https://github.com/multica-ai/multica/releases/tag/v0.16.0) 对应提交 `122478446817690efd8a94fa4af77927ed048be3`。以下按[固定提交的 CLI 手册](https://github.com/multica-ai/multica/blob/122478446817690efd8a94fa4af77927ed048be3/CLI_AND_DAEMON.md)、服务端代码和 Mac 0.16.0 CLI 帮助核对。既有任务派发与回执见 [v0.14.2 差异](cli-v0.14.2.md) 和 [v0.14.0 基线](cli-v0.14.0.md)。具体宿主的运行版本和实际权限分别读回。

## 工作流与派发

- 先用 `project workflow get <project>` 核对生效步骤。腾讯自部署 `cloud-work` 的三套复审在切换时均由质量团队按说明判断。以当下读回的处理人和步骤说明为准。引用 `{{status:<key>}}` 提示可选状态，实际推进仍需具备权限的接手人更新原卡。Run 结束不会自动过关。
- 获准修改交接时，先核 `workflow get <workflow>` 的 `project_ids`、在途任务和原配置。仅 Agent 或 Squad 可用 `workflow handoff set <workflow> <status-key> --route-by-instructions`，会清空固定去向。单独传 `--next` 或 `--back` 会切回固定路由。`--copy-for-project` 成功时已创建副本并切换项目绑定。写后核项目绑定、处理人、说明、`route_by_instructions` 和 next/back 字段。
- 交接后先核 `run_outcome` 和 `issue runs <issue> --output json`。遇到 `coalesced` 查被复用的 Run。按触发来源、步骤、实际执行者和候选核对，包括延迟和等待目录的任务。改派可能取消或调整尚未领取的普通指派 Run，已领取的 Run 仍可能继续。评论回复、小队和唤醒另查。没有新增 Run 或提示未触发时先查原交接，勿直接补发。

## 按具体事件复查

先查原卡 `issue wakeup list`、`issue runs`、父评论和已有提醒。正常交付由具名回件接续。已有成功回程但失败可能漏接时，可用一次性失败、取消事件，绑定正在执行的具体 Run。以下示例的期限按任务调整。先核该 Run 属于此卡和原触发评论，负责人仍在任。

```sh
multica --workspace-id "$WS" issue wakeup create "$ISSUE" --parent "$PARENT" \
  --agent-id "$LEAD" --task-id "$RUN" --event task.failed,task.cancelled \
  --mode once --expires-in 24h --on-timeout end \
  --instruction "核原执行与回件；已接手、已交付或主动暂停时不补派。仅对账，禁止自动重跑或发布。"
```

创建后读回目标、原父评论、事件、任务过滤、次数和到期时间。响应不明先沿原号读回。正常完成后核交件，事件不可能再发生的规则可按原权限停用或让其到期。跨卡等完工用 `--until-issue "$UPSTREAM" --until-issue-state done`，不把取消算完成。成员接手没有对应 Run 时，沿原登记的约定时刻查账，缺覆盖才用一次性 `--kind at --at "$CHECK_AT"`。不要将任意新评论视为同一发布的接手信号。

### 外部等待复查

用 `multica issue wakeup events` 核本机支持的条件。GitHub Issue 回复不会触发本站 `comment.created`，关联 PR 的 `--until-pr` 也不监听普通 Issue。先核原卡、关联卡的 Run、启用规则、已触发历史及既有通知。由原经办选一张跟踪卡和一位能读原件的回收人。先确认父评论、目标身份、实际访问范围和最晚复查时间。回收不依赖原指派或发起 Run 持续运行。

有可靠回调优先复用；否则用一次性 `--kind at --mode once --at "$CHECK_AT"`。只有已获准的限次复查才替换为下例的周期参数。按当前生产受阻、后续任务受阻、普通等待、明确获准长期观察选择 1h、4h、12h、24h。无阻塞且仅等自然样本时无需轮询。不要同时建两条。

新建前设置 `TIER`，`LIMIT` 为本次获准的剩余次数（1–4）。示例留 15 分钟调度余量，业务截止更早时缩减次数并改用 `--expires-at`，不能在截止前执行时交主责核风险。

```sh
case "$TIER" in
  production) hours=1 ;;
  downstream) hours=4 ;;
  ordinary) hours=12 ;;
  observation) hours=24 ;;
  *) exit 2 ;;
esac
case "$LIMIT" in 1|2|3|4) ;; *) exit 2 ;; esac
ttl="$((hours * LIMIT))h15m"
instruction=$(printf 'external-wait.v1 %s\n%s' "$REF" "$READ_ONLY_PLAN")
multica --workspace-id "$WS" issue wakeup create "$ISSUE" --parent "$PARENT" \
  --agent-id "$OWNER" --kind every --every "${hours}h" --mode continuous \
  --max-fires "$LIMIT" --expires-in "$ttl" --on-timeout end --instruction "$instruction"
```

从创建回执取原 ID 设置 `WAKEUP`，结果不明先只读对账。

```sh
multica --workspace-id "$WS" issue wakeup get "$ISSUE" "$WAKEUP" --output json
multica --workspace-id "$WS" issue wakeup runs "$ISSUE" "$WAKEUP" --output json
```

`REF` 为稳定公开链接或非敏感原号。计划写明已核回复、核查入口、实际恢复标准、变更回传对象、末次无结果处理和禁止事项。核对 enabled、parent_comment_id、agent_id、instruction、kind、mode、interval_seconds、max_fires、fire_count、expires_at 和 next_fire_at。响应不明先查列表和历史，不重建。遇到合并查 last_task_id。解决或终止后按原权限 `issue wakeup disable "$ISSUE" "$WAKEUP"` 并复核，已触发的 Run 单独对账。限次结束不自动续期。

**调档**。原生 CLI 的 `wakeup update` 完整替换并重新启用。仅对已启用、无在途、尚未触发、原登记人获准调整的周期规则，用 `update "$ISSUE" "$WAKEUP"` 代替上例的 `create "$ISSUE"`。写前重读修订、状态与历史，原样带回父评论、目标、指令和超时动作，期限不越原截止。读回同一 ID、修订、实际下次时间和唯一覆盖。已有触发时先确认平台重置或保留计数的语义，再按同一等待累计至多四次核算；不明时保留原规则，不重建。云端更新工具不能调间隔。

## 项目与文档可见性

- `project create` 默认对工作区可见。私有项目用 `--visibility private`，可重复传 `--member` 添加成员。更新项目时指定成员会添加成员。查不到目标时先核对工作区、身份和项目成员资格，避免重复建项。
- `doc list`、`doc search` 和 `doc folder list` 接受 `--scope workspace|private|all`。操作者默认查全部可见文档，任务令牌默认只查工作区。只有在授权涉及个人文档时才指定私有范围，实际读取仍受服务端身份校验约束。共享交付前排除私有草稿及摘要。
- `doc create` 和 `doc folder create` 可指定 `--visibility workspace|private`。在符合身份要求的单聊或私有文档讨论中，新建内容可能默认私有。核对上级目录、可见性和实际读回结果。通过 `doc move` 或 `doc folder move` 切换可见性限操作者身份，Run 不可代为发布。[服务端文档权限](https://github.com/multica-ai/multica/blob/122478446817690efd8a94fa4af77927ed048be3/server/internal/handler/doc_access.go)

## 宿主与工作目录

- 无本机浏览器时可用 `login --remote`，由账号持有人在可信设备授权，验证码只输入原终端。已有登录沿原 profile 核验。
- `repo checkout --sparse-paths` 可按仓库相对目录检出。首次检出时 `--no-sparse` 优先于命令行路径、项目资源和工作区仓库默认值。已有检出保留原稀疏设置。检查缺失目录时先核实稀疏范围，`--fresh` 会丢弃未提交改动。
- 用 `daemon gc --dry-run` 预览回收范围。默认工作区容量上限为 50 GiB，已结束任务的工作目录及开放任务的未改动检出都可能被回收。交付时核实产物已保存到获准的持久位置。实际清理按单独授权办理。
