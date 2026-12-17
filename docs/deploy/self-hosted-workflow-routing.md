# 自部署 Multica v0.16.0 工作流运行手册

2026-12-16 · [ADR-010](../decisions/010-self-hosted-workflow-routing.md)。三套原生复审已全量切换。**配置核验通过，新的真实复审和返工结果待验。** 所有结论以对应项目看板、原 Issue、原 Run 和具名验收人为准。

## 1. 切换回执

腾讯云自部署 [v0.16.0](../tencent-upgrade.md#升级回执)，上游提交 `122478446817690efd8a94fa4af77927ed048be3`。`cloud-work` 是腾讯实例中的工作区名。使用现有 Web 和 CLI，无 Multica Cloud 依赖。

| 工作流 UUID | 共用范围 | 北京时间 | 复审说明字符数 |
|---|---|---|---|
| `422a6ad6-9fd3-4d77-bebf-f394d439fa12` | 协作路由隔离验证 | 10:19:53 | 2705 → 2842 |
| `6bae7989-b4f7-4e05-bc27-72b86fafd449` | cloud-work Default，含两个归档项目的绑定 | 10:19:54 | 2354 → 2491 |
| `4a2e1770-6805-458e-9fca-13a026a21a6d` | fanren-work 与 Multica 运行时验证 | 10:19:55 | 3312 → 3449 |

- 在两个工作区逐项核对，所有可按说明路由的既有步骤均为上表的 `in_review`。质量团队 ID `a6e2a426-e1d8-4e2d-ae90-118567d5f536` 未变。原说明末尾统一增加四个原生步骤引用，`route_by_instructions=true`，移除固定 `next_status_key=done`，无 `back_status_key`。配置通过 CLI 及数据库独立核对。
- 其余步骤、原负责人、项目绑定及星载-动环 Default 未改。无处理人的步骤不支持此开关。执行与回执交付保留原去向，避免改派。未重启服务或触发业务任务。
- 168 张卡的状态、项目、受派人、受派类型、修订号在切换前后一致。22 张非终态卡，CLOU-142 与 CLOU-148 仍在审核，修订分别为 20、34。前后任务队列记录均为 4,381 条，在途 Run 和未结束的自动化均为零。此处的零新增只覆盖切换窗口。
- Mac 私有备份 `~/.multica/ops-backups/20261216-workflow-010/` 保留各工作流的 `<UUID>.before.json`、`<UUID>.txt` 及 `issues.before.json`。仓库切换前维护源见 [830cfff](https://github.com/CF-FE/multica-4-dot/blob/830cfff4ad392d9ac07a02d92ccbe13ae239f82c/deployment/workspace-prompts/review-workflows.json)。不向仓库提交私有快照。

### 四轮升级如何取用

| 版本 | 采用方式 | 验证边界 |
|---|---|---|
| 0.14.3 | 允许用附件补充当前运行，收件箱可聚合通知 | 核 Run 的实际追加记录，候选变更后重新核版本。通知条数不能证明已接手 |
| 0.15.0 | 用 Issue 动态、完整日志、原生 Docs 与附件保存证据 | 预览 GC，避免唯一交付物只留在临时目录。共享文档限定工作区 |
| 0.15.1 | 步骤引用、按说明判断、未触发其他 Agent 的提示 | 核对实际简报和接手人。普通交接核 Run，静默备注本就不要求唤醒 |
| 0.16.0 | 核对当前 CLI 和实际入队、领取行为 | 已合入的等待任务修复只按适用范围验。不能假设同卡同 Agent 多线程并发可用 |

依据为[中文更新日志](https://multica.ai/zh/changelog)、[等待任务修复](https://github.com/multica-ai/multica/pull/12688)、[领取与交接竞态修复](https://github.com/multica-ai/multica/pull/12707)、[同卡并发回撤](https://github.com/multica-ai/multica/pull/12708)。发行说明只证明上游提供能力，业务有效性按下文取证。

## 2. 原生步骤与业务规则

| 入口或结果 | 谁做什么 | 必须读回 |
|---|---|---|
| 执行中 `in_progress` | 保留实际执行者。写 `review_submission`，提交候选 Run、产物摘要和回报 ID。普通送审只切 `in_review`，具名例外同时指定审查人 | 原卡、候选版本、真实接手人和对应 Run |
| 审核 `in_review` | 质量团队队长核独立性，具名审查按原约定。审查者先以 /note 留报告，再维护 `review_loop` | 审核者未参与本版制作，报告 ID、候选、计数和结论一致。沿原约定用 JSON 文本字符串保存元数据 |
| 通过 | 全部必验项通过、候选未变、报告已落卡且有权结束时更新 `done` | 有人工签认要求时先等签认。限定范围关卡单列授权与保留项，禁止写成全项通过 |
| 可修正 | 同一候选未退过，原执行者可用且无同一返工在途，次数小于 3。审查者记录一次退回，单次更新原执行者和 `in_progress` | 原执行者收到具体缺陷，只有一次有效返工。新候选重审，旧候选不重复计数 |
| 无法继续 | 第三轮修正仍失败、执行者不明、独立性不成立或确需外部授权时，记录原因并转 `blocked`，原卡交具名接续人 | 接续人、解除条件和真实交接。业务取舍优先由现任负责人沿[原入口](../decision-recall-loop.md)处理，不启用历史 `started_2` |
| 回执交付 `started_3` | 仅回原卡或原信箱的委托在入口指定执行者。保留负责人，按约定回件 | 指定验收人核原件和版本。误入审核时停审并沿原路说明，不能由审核人代签 |

`backlog`、`todo`、`cancelled` 沿原流程。没有新增“决策”“等待验收”列。确有未决验收时留在约定步骤，仍可推进的部分继续做。已有同一动作的有效请求或在途 Run 时只核对。交接成功后不再额外 @、重跑或新建任务。依据为[岗位协作规范](../../skills/workspace-coordination/SKILL.md)和[现行工作流说明](../archive/工作流与接续/workflow-reporting.md)。

## 3. 运行检查与维护

维护者在仓库根目录使用已登录腾讯实例的操作者身份。先核目标 origin、工作区与权限。以下为 Bash 只读命令。审核说明由[共享段落和各工作流的段落顺序](../../deployment/workspace-prompts/review-workflows.json)维护，勿将任一整份说明复制到其他工作流。

```bash
set -euo pipefail
WS=e25be43b-82b6-419d-9085-bb5c5700b1af
mc=(multica --workspace-id "$WS")
multica version
python3 -IB deployment/workspace-prompts/review-prompt-source.py check
"${mc[@]}" workflow list --output json | jq -c '
  .[] as $f | $f.steps[] | select(.handler.type=="squad" or .handler.type=="agent")
  | [$f.id,$f.project_ids,.status_key,.handler,.route_by_instructions,.next_status_key,.back_status_key]'
```

检查器核两名审核岗的原指令、模型与描述，核三套复审说明、质量团队、路由开关、固定字段和引用目标。核对清单是否出现新的处理步骤或项目绑定。处理人切换为非 Agent、非 Squad 会丢失说明路由，显式传入 next 或 back 也会关闭它。编辑时先查生效的 workflow ID 及所有共用项目，再核负责人、待唤醒项和完整 Run 历史。不要用复制工作流当预览，`--copy-for-project` 会立即改变项目绑定。

## 4. 验收与取证

**下一步由原项目负责人跟踪自然交接。** 优先核 CLOU-142、CLOU-148 有无切换后新 Run。若无，保留原等待条件，不人为唤醒。首次进入审核的自然任务要查本次 Run 实际简报、接手人和下游动作。切换前已产生的审核结论单列。历史 [CLOU-70 回执](../archive/工作流与接续/workflow-reporting.md#小队审核路由怎么切换和验收)只能作为原流程对照。

以下为验收清单，初始均待验。自然样本不足时，可在已有试验授权下用协作路由隔离验证项目 `89b40951-f5ce-4e55-9764-93e1fc6b42b3` 的专用测试卡补证。Mike 为核验时负责人，执行前再查现任。项目与生产共享团队，避开业务在途，禁止改用 CLOU-129 或已完成的历史卡。样本为首行应等于 `release=ok` 的 UTF-8 文本，T2 先提交 `release=bad`，修正后交新版。各版附实际 SHA-256。未获准时不造单、不触发真实外部消息。

| 用例 | 触发与预期 | 拒收条件 |
|---|---|---|
| T1 正常通过 | 正确候选进入审核，独审者核实际附件、留报告，按测试授权完成 | 无报告结束、自审、候选摘要不符 |
| T2 一次返工 | 错误候选送审，原执行者修正后交新版。核两份报告、一次退回、新旧 Run 和最终签认 | 只退状态、换错人、同版重复计数或尚未复审就完成 |
| T3 返工边界 | 在限定试验卡依次提交四个不同的未通过版本，前三次各退回一次，第四版仍不通过则阻塞。每次实际记录新候选 | 第四次返工、重置计数、把阻塞当完成 |
| T4 业务取舍 | 样本缺一项必须由指定验收人决定的许可。由项目负责人在原卡核清剩余动作与接续人。许可确实阻断工作时转 blocked，沿同一请求收回测试答复后复核 | 推测授权、误唤醒真实业务岗、重复请示、只有回复就算复工 |
| T5 回执交付 | 在 `started_3` 指定执行者，只要求原卡回件。验收人核附件后按约定收尾。另模拟误送审并检查停止审查 | 自动送审、执行者代签、丢失回件或误入生产信箱 |
| T6 排队与交接 | 在隔离的 Agent 指派场景观察未领取 Run 改派、同人进入新步骤；另观察质量团队接手。逐条记录 claim、状态变化与实际执行顺序 | 旧步骤执行新动作、同一交接重复执行。未观察到排队窗口则记未覆盖，不能停共享 Daemon 制造条件 |
| T7 交接缺口 | 测试卡先留 /note，再由指定发送者普通交接。回读原生提及、接收者 Run 与回报。模拟写后丢响应时先按原 ID 对账 | 把静默备注当派发、原请求未知就重发、只看提醒就结案 |
| T8 版本与身份 | 指定独审者，审核期间提交新摘要；再测执行者身份缺失。旧版报告不能签认新版，身份无法核实则阻塞 | 队长与具名人重复审、旧报告覆盖新版、猜测执行者 |

T6 的普通 Agent 路径与 Squad 路径分别记结果。没有专用身份时保留该项未验，不改共享小队或停用生产节点。已领取任务可能继续旧步骤，须核它是否实际写入了过期结果。原生修复未覆盖的评论回复、唤醒和队内委派各自对账。不得以 Run 总数等于一作为唯一通过标准。

每张卡沿原线程取证。设置 `PROJECT` 和 `ISSUE` 为核验目标的项目 UUID 与原卡 UUID。以下命令依赖第 3 节的会话变量。

```bash
: "${PROJECT:?请先指定项目 UUID}"
: "${ISSUE:?请先指定原卡 UUID}"
"${mc[@]}" issue get "$ISSUE" --output json | jq -e --arg p "$PROJECT" \
  'select(.project_id==$p)|{id,identifier,status,assignee_id,revision}'
"${mc[@]}" issue runs "$ISSUE" --output json
"${mc[@]}" issue metadata list "$ISSUE" --output json
"${mc[@]}" issue comment list "$ISSUE" --full --output json
```

对照原卡完整日志和附件核实结果。原卡记录可采用下表，每个候选一行，不复制密钥、私人正文或未脱敏日志。

| 工作流与用例 | 原卡、触发评论、候选 Run 和摘要 | 审查人、报告、退回次数 | 状态与负责人前后值、实际下游 Run | 越权、重复、漏接、人工修正 | 验收人、结论与证据 |
|---|---|---|---|---|---|
| 待填 | 待填 | 待填 | 待填 | 分别计数并列样本数 | 通过 / 失败 / 未覆盖 |

**判定。** 同一原卡、候选版本和具体动作只计一次业务执行，成员分工、队长汇总和重读原件单列。用原约定的响应窗口判断漏接，未到期或未约定时记待核。逐项记录适用样本、成功数、失败原件与未覆盖项。项目负责人汇总，指定验收人签认。配置正确、Run 完成和业务验收分别记录。单次成功不能证明长期故障率下降。

## 5. 异常处理与回退

出现越权完成、错派、漏接、重复业务动作或证据丢失，先暂停受影响流程的新交接。沿对应原卡核候选、已领取 Run、延迟任务、队内委派、唤醒和回件。保留失败现场，确认与本次切换的关系。由有权维护者恢复受影响工作流，禁止为测试停止共享 Daemon。没有收益数据本身无需触发回退。

**回退单位是整套工作流。** 恢复 4a2e1770… 会同时影响两个项目。先协调所有共用项目，确认无在途、无他人修改且具备回退授权。设置 WF 为上表单个完整 UUID。使用第 3 节同一 Bash 会话。先只读验证备份与线上版本，任何一步不符即停止，按实际差异重新核对。恢复会撤回共同追加段，重新指定 done，保留原接手人。不得用当前仓库渲染结果覆盖原始备份。

```bash
: "${WF:?请指定待回退工作流 UUID}"
backup="$HOME/.multica/ops-backups/20261216-workflow-010"
before="$backup/$WF.before.json"
original="$backup/$WF.txt"
jq -e --arg id "$WF" --arg ws "$WS" --rawfile text "$original" '
  .id==$id and .workspace_id==$ws and any(.steps[];
    .status_key=="in_review" and .instructions==$text and .next_status_key=="done"
    and (.back_status_key|not) and (.route_by_instructions|not))' "$before"
"${mc[@]}" workflow get "$WF" --output json | jq -e --slurpfile old "$before" --slurpfile source deployment/workspace-prompts/review-workflows.json '
  .id==$old[0].id and (.project_ids|sort)==($old[0].project_ids|sort) and
  .steps==($old[0].steps|map(if .status_key=="in_review" then
    del(.next_status_key) | .route_by_instructions=true |
    .instructions+=("\n"+$source[0].paragraphs.review_routes) else . end))'
```

以下写命令只用于已授权的单套回退。命令超时或结果不明先读回，不反复提交。

```bash
"${mc[@]}" workflow handoff set "$WF" in_review --instructions-file "$original" \
  --next done --back '' --output json
"${mc[@]}" workflow get "$WF" --output json | jq -e --slurpfile old "$before" '
  .id==$old[0].id and .steps==$old[0].steps and
  (.project_ids|sort)==($old[0].project_ids|sort)'
```

恢复后核所有受影响卡片和新 Run，逐项对账历史外部动作。回退配置不会取消旧 Run 或撤回交付。记录撤回时间、对象与负责人，按实际保留的路由同步维护源和检查器；同步前全量检查应报告该项偏差。不得将旧快照写回 Issue。参见[原生参数](https://github.com/multica-ai/multica/blob/v0.16.0/server/cmd/multica/cmd_workflow.go)。

## 6. 退役与只读归档

| 对象 | 处置与理由 |
|---|---|
| 固定复审去向与旧试验流程 | 三处固定去向已移除。删除草案的分组试验、创建副本和反复切换脚本。只保留一条故障回退路径 |
| 历史待决策自动交接 | 三套工作流均无 `started_2`。删除过时操作指引，[原卡证据](../archive/工作流与接续/workflow-reporting.md#历史试点运行时验证项目的按需决策工作流)、[历史部署](../unblock-route-selection.md#2026-11-29-历史部署回执)、[恢复记录](../decision-recall-loop.md#2026-12-02旧发件入口退役回执)标为只读归档。保留历史状态键供追溯 |
| 运行代码 | 旧固定去向由上游工作流字段提供，仓库没有另一个对应的执行器可删。原执行者核对、回件恢复、原信箱、补报、解阻仍有独立职责。保留现役检查器并核验新开关 |

只读归档是维护标记，不变更线上对象 ACL。历史指令不作为现行操作入口。退役候选先核调用方、宿主部署和未结回件，只有确认无活跃消费者且不再用于恢复时才删除执行入口。

## 7. 可独立推进的检查

| 优先级与负责人 | 后续动作 | 交付与处置 |
|---|---|---|
| P0 · 宿主管理员与产物负责人 | Mac 与 Windows 默认 profile 各用 `multica daemon gc --dry-run --output json`，Windows 审核用 `multica --profile fanren-review daemon gc --dry-run --output json`。先比对实际 Daemon ID 与工作目录 | 核候选、日志和唯一副本。风险产物先按授权保存到持久位置并复核摘要。预览不执行清理，不改全局 TTL |
| P0 · 知识库负责人和现有网关维护者 | 共享场景用原生 `doc list`、`doc search`、`doc folder list` 的 `--scope workspace`。核既有网关列表、搜索和按 ID 读取的范围 | 现有 PAT 默认可能包括账号自己的私有文档。隔离测试用合成共享与私有样本，未核实时避免在网关账号存放私有材料。若需改代码另按原发布流程办理 |
| P1 · 项目主责与运行维护者 | 对照 T6、T7 与自然样本，分别核 pickup、unblock 和补报器实际补了什么 | 记录原生触发、补偿触发、真实接手和结果。未证明同一故障已覆盖就保留既有机制 |
| P2 · 渠道负责人 | 先在自部署实例查飞书相关能力、可用权限和附件回传条件 | 可用时再提出隔离验证。外部云产品权益、个人账号和跨系统唤醒均不作为工作流依赖 |
| Todo · 官方 MCP | 暂缓 | 不接入、不迁移、不作为本轮验收条件。现有网关保持原职责 |

依照[自部署工作流文档](https://github.com/multica-ai/multica/blob/v0.16.0/apps/docs/content/docs/workflows.zh.mdx)、[CLI 与 Daemon](https://github.com/multica-ai/multica/blob/v0.16.0/CLI_AND_DAEMON.md)及[项目升级清单](../multica-upgrade-checklist.md)复核版本差异。
