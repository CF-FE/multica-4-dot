# Decision Service v2 原卡交接契约

此契约供现有云端 Dot 定时巡查的 worker 接入。Multica 原卡提供投递及维护人具名回复原件，Decision Service 保管审计待办和审计操作记录。

## Multica MCP

| 工具 | 必传参数 | 结果 |
| --- | --- | --- |
| `read_issue_thread` | `instance_id`、`workspace_id`、`project_id`、`issue_id`、`thread_id`（原线程中已知的评论 UUID） | 返回同一作用域、`thread_id`、`complete: true` 与 `comments`。每项含原生 `id`、`issue_id`、`parent_id`、`author_type`、`author_id`、`type`、`content`、`revision`、`created_at`、`updated_at` 和 `deleted_at`。 |
| `reply_issue_thread` | 同上，另加 `parent_id`（实际回复的评论 UUID）、`request_id`（稳定的交接 UUID）、`target_type`（`agent` 或 `member`）、`target_id`、`content` | 返回作用域、`action`、`request_id` 及 `status`。确认时的 `receipt` 含 `thread_id`、`parent_id`、`comment_id`、`author_type`、`author_id`、`comment_revision`、`target_type`、`target_id` 和可选 `trigger_status`。待核时返回 `status: unknown` 和 `reason`。 |

作用域中的 UUID 由网关与原生项目、Issue、线程逐层核实。线程读取沿当前连接的工作区范围和原生项目、卡片可见性。普通定向回复单独配置 `audit_thread_projects`（获准回复的项目 UUID 列表），T5 专用路由另按绑定校验。写入还需 OAuth `write`、实例 `enabled_writes` 中的 `reply_issue_thread` 和原生账号权限。线程读取沿 OAuth `read`。原有项目列表可用于查现任负责人，场景任命由项目确认。

读取由网关追完原生复合游标并核对所有父链。发生缺页、截断、重复回复、父链断裂、根不可用或超出 40 页上限时返回 `error.code`，原生截断对应 `incomplete_response`，游标或分页不一致对应 `incomplete_thread`。此时保留待核，完整读取前不据缺项报无投递或无签收。历史已删除评论保留祖先关系，内容为空。

发前在审计账持久保存所有入参。正文提供本次动作、版本和签收格式，网关会加唯一原生提及和交接标记，正文不嵌入其他提及或 Skill 调用。需要对账时使用相同请求号和参数。首次请求的原生写入使用稳定 `Idempotency-Key`。写后丢包，沿原键只读查回原线程唯一匹配。若无法确认，保持待核，交有权人依据原件处置。原生键的保留期有限，已认领的未知请求保持单次写入。排队、Run 启动和评论保存均单列。

## 具名签收

要求维护人在原投递评论下直接回复，首行使用以下格式，下一行可补充说明。将占位值替换为实际交接 UUID、动作、版本和下一步。

```text
audit-handoff-accepted {"handoff_id":"交接 UUID","action":"接受的动作","version":"接受的版本","next_step":"下一步"}
```

worker 只处理最新完整线程中的普通、未删除原生评论。校验直接父评论为本次投递、原生作者类型与 ID 为当前指派的目标、首行 JSON 严格匹配交接号及冻结的动作和版本，并核对非空下一步。作者身份取原生字段，正文中的署名不参与认证。转介绍、不同动作或版本、旧任迟到回复只作为原件线索。发现多条符合但存在分歧，保留待核。回填同一签收时复用签收评论 ID、评论修订和稳定审计操作号。

### T5 的签收兼容

标准业务请示（`business.approval-relay` 且终点为 `accepted`）获批时，Worker 仍以普通回复点名负责人。负责人直接回复该投递，只发一行，保留开头的 `/note `，按原模板填实际下一步。

```text
/note audit-handoff-accepted {"handoff_id":"交接 UUID","action":"business.approval-relay","version":"冻结版本","next_step":"负责人按原入口核对批准范围并更新记录"}
```

这条回复只留签收证据。Multica 不会唤醒该行中提及的人。Worker 仍核原投递触发的负责人 Run 和签收原件。签收不证明业务已办。已授权的业务由原流程续办，当前负责人能办的直接办，确需换手且没有在途时另用普通回复原生 @ 一名接续人。不要为确认收悉再发普通回复。拒绝、仅通知、需验收成果及其他审计协议保持原规则。

2026-12-09 公子同意 T5 通用接续另收一种格式。第一行须明确说明本人已签收，第二行是唯一的 `audit-handoff-accepted` 结构化行。说明提及下一步时须和结构化行一致。否定、示例、歧义、多标记、重复字段或占位下一步均留待核对。仍核直接父评论、现任作者、交接号、动作、版本、非空下一步、原生来源 Run 与终态。保留原评论，禁止为格式重新派工或要求重复签收。其他审计流程保留原首行约定。

## 接入定时计划

以 Dot 自身的项目授权调用 Decision Service。用 `list_v2_audits` 完整分页获取待签收和当前具名承接者已签收未完事项，用 `assigned_to_me=true`、`pending_only=true` 过滤，以 `get_v2_audit` 核对单笔指派、修订和待办事实。用 `advance_v2_audit` 显式签收及回填阶段、投递和维护人签收，回包超时先读回同一审计及操作号。用 `list_v2_registrations` 对账到期欠项，按授权用 `open_v2_audit` 登记主动审计。具体 Decision Service 参数以其 MCP 工具 schema 为准。

使用 `record_v2_poll` 记录本轮审计与反馈实际覆盖。仅当所有审计分页查完时记本轮审计查询成功。任何一页不完整都保留已确认进展，下一轮从待签收和已签未完事项重查；保持现有 Multica 和信箱巡查各自的覆盖记录。Web 意见和审计回件仅追加审计证据。原调用者沿原身份回传业务采用、结果和修订。

依据 [Multica v0.13.0 评论处理](https://github.com/multica-ai/multica/blob/35b54a3742bb51bdf5ffa688655367ec98044862/server/internal/handler/comment.go)及[原生幂等查回](https://github.com/multica-ai/multica/blob/35b54a3742bb51bdf5ffa688655367ec98044862/server/internal/handler/comment_idempotency.go)。云端计划连接与具名签收需要获准的实卡无在途 Run 验收。

## T5 请示与原信箱回程

沿[巡查指令](g8-project-patrol-prompt.md)和[私聊核证步骤](../plugin/multica-backend/skills/multica-dot/references/private-approval.md)关联原 job、项目、请示、父评论和结果版本。G8 按目标项目核权，只核证亲见的明确答复。业务许可与项目经办权分别核查。

按[部署和切换手册](../deployment/t5-handoff/README.md)确认接入项目、标准类别、生效边界和原写入方停写证据。切换后符合条件的新单默认由 Worker 经原 Backend 下发并向原 job 回报。待绑定期间两条巡查保持只读，缺绑定、摘要落后或超时均不触发人工补发。Worker 在两端读回一致的绑定并核清在途后才可写入。已投递则沿原号核账，缺回报只补回报。

历史在途、未接管和非标准事项沿原经办路径办理。只获单笔测试许可的项目不自动转为常规接管。停新时保留旧绑定和待回报责任，明确交回后才恢复原方写入。配置已生效、受控实卡通过、自然业务完成分别记录。
