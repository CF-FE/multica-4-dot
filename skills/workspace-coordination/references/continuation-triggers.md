# 原卡续办触发与兜底

## 原生接续优先

接续时复用有效履约证据，换岗先核能力。派工前由父级按本件契约核齐原料、版本、可读入口、生产条件、权限和验收标准。缺项或未确认时只记缺口和接回人，保持叶子停放。未派工的待规划叶子由父级主责代管，受派人可空，不按无主补派。清单就绪、卡片解阻或收到通知只提示父级核实，不自动放行。只在受派后可核的实时身份由执行岗临场复核。开工后条件失效，停止并一次回报，父级补齐后再续办。有效回程不重复派发。

存量卡按实际接续逐件调整。撤依赖或取消上游前，先核实际停放、指派、在途和接回人，避免解除最后一个阻塞时误派。变更后读回父卡、下游状态与 Run。卡片关闭、取消或解阻都不证明成果可用。父卡清单记录核收条件，无需把它逐项复制成平台阻塞。

1. 建卡暂不启动用支持该选项的 `issue create --no-start`，其效力止于本次写入。长期候办由负责人确认实际停放及接回人。停放仍可能被点名，blocked 也可能触发。解除后主动查旧失败和余项，不假定历史信号补发。
2. 先核 Workflow、系统 child_done 和 blockers_done 的实际对象与接手。取消、撤依赖也可能解阻。已有可靠回程时省去补帖、再点名及重复唤醒。委派最终失败先查原失败 Run 与来源任务的 delegated_failure 回程，核实际接手。无委派来源、超时、完成却未交件仍查漏。覆盖不足才用下文一次性安排。
3. 普通成员选择可用 `issue question ask`。独立事项先办完，评论触发须绑定原帖，发题成功即结束本轮。原题讨论不算答复。核答案是否保存、提问岗与当前受派人是否一致、有无实际接手。只问一次，定人批准、Decision Service 和 Guard 原路径不变。
4. 只读扫描按字段取原卡。status_key 与分类分看，hold 提示复核依赖或实际停放；verify_questions 的 open、verify_answer、unknown 分别提示核待答、答后实办、原件不全。均不判授权。回答已保存但无人接，先核在途、合并 Run 和旧回程，再由现任主责接回。换版重验受影响分支，原号结果未知先对账，不默认 rerun-task。
5. 无变化仅在原生允许的周期或用户连续事件 Run 用 `issue wakeup checkin`。一次性、条件、系统、超时、合并及外部巡查仍走各自原回程。

## 读取和更新原卡清单

在原描述保留一个推进清单块。主责栏为 `-` 时沿用块内的交付主责。前置填同块内的清单项 ID，多项用逗号隔开。总卡引用子卡回执与影响，原件继续在子卡维护。确需整卡独审时，送审字段填写同版候选证据和验收人。直接回执交付按原约定办理。

```markdown
<!-- coordination-checklist -->
### 推进清单
交付主责：项目负责人姓名
整卡送审：同版候选及证据｜验收人

| ID | 交付项 | 状态 | 主责 | 前置 | 下一步或恢复条件 | 依据 |
| --- | --- | --- | --- | --- | --- | --- |
| draft | 稿件复核结论入账，附固定版本及原回执 | 待办 | - | - | 负责人核对当前稿件 | - |
<!-- /coordination-checklist -->
```

状态用「待办」「待接」「在办」「等待」「完成」「后补」。未完成项写下一步或恢复条件。完成填对应版本的实际交付证据，在办填具名承接或实际办理依据，后补填原批准和跟进安排。

从已加载的 Skill 目录用 Python 3.9 及以上运行 [issue_checklist.py](../scripts/issue_checklist.py)。运行内沿用 `MULTICA_CLI_PATH` 和当前身份，操作者可传 `--workspace-id`。

```sh
python3 scripts/issue_checklist.py inspect --issue "$ISSUE_ID"
python3 scripts/issue_checklist.py update --issue "$ISSUE_ID" --item draft \
  --expect "$ITEM_SHA256" --status 完成 --next '-' --evidence "$RECEIPT"
```

`inspect` 返回前置齐备的待办项 `ready_item_ids` 和整卡送审准备 `review_ready`。主责结合授权、原件和在途 Run 办理。更新时用该项的 `item_sha256`，写后读回结果。遇并发改动先重读原卡、核实仍需变更，再合并本项。实际交接按下节绑定原评论和 Run。

## 退出与空闲复查

从本次加载的 Skill 目录执行 [continuation_scan.py](../scripts/continuation_scan.py)，传入实际 UUID。第一条用于原 Run 退出前复查，只从在途列表排除同卡、同执行身份的当前 Run。第二条用于既有查漏轮。第三条核原评论及其直接回件、同父补帖、相关 Run 和唤醒，也可在退出检查时加同一参数。脚本只读取原件和状态。跨会话使用操作者身份时，退出检查默认按现任项目负责人校验。审核岗和执行岗在自己获准的 Run 中使用运行时注入的身份。

```sh
python3 -IB scripts/continuation_scan.py --workspace-id "$WS" --project "$PROJECT" --issue "$ISSUE" --current-run "$RUN"
python3 -IB scripts/continuation_scan.py --workspace-id "$WS" --project "$PROJECT"
python3 -IB scripts/continuation_scan.py --workspace-id "$WS" --project "$PROJECT" --issue "$ISSUE" --source-comment "$COMMENT"
```

1. 逐项比对本轮约定与实物、核收或有据阻断。`ready` 只列前置齐备的待办，同时看 `handoff` 和 `in_progress`。`verify_progress` 列清单内无未结前置的在办、等待、待接项及各自直接受影响行。空数组表示无直接下游。还要核原生跨卡依赖、真实供给与在途，不据此催办或放行。等待首次成立或依据失效就核，已有可靠回程的 `waiting`、`deferred` 和 `blocked` 有新证据或到期才复核。清单状态按约定填写，未达标等业务结果写入依据或下一步，暂缓填等待并标明恢复人及条件。
2. `check_returns` 列最近四条非主责评论，`earlier_returns` 提示还有较早评论。用 `--source-comment` 对账具体版本和动作。`delivery` 给出对应的 Run、接收身份和状态，`source_run` 指可核到的评论作者 Run，`owner_replies` 指主责直接回帖。交件人可用 `outgoing_handoffs` 核本 Run 内以行首原生点名交办的评论。另对照已保存正文、授权、实物和具名接手。引用关系本身仅证明关联。清单缺失、`unknown`、无权限或分页不完整时沿原号补核。
3. 同一原事已有在途 Run 就跟原号。核 `verify_wakeups` 时打开具体规则，确认作用域、动作、接收人和日期。定向检查所列 `due` 或 `unconfirmed_run` 优先查原生触发记录，`spent` 或 `disabled` 只作历史依据。已有交接或有效规则先核原回执。确认未受理且仍可办时，由原派发者[沿原帖办理一次](#交回件时触发下一步)并读回实际接手。已登记唯一提醒的检查点沿原入口。
4. 退出时给每个未完动作留一个可核状态。已办的引用实际交付，仍可办的在本 Run 办理或核下一手，等待的核实哪个请求或事件能带来什么结果、谁从哪个入口接回及何时复查。无来源、已失约或只有巡查时，按[主动解阻](coordination.md#阻塞补证与续办)处理。明确暂停守停点，前置未齐只停依赖项。有回件对不上版本或派发结果不明时先对账，同一事项沿原编号。

## 项目负责人身份与资产原件

负责人在本人当前 Agent Run 作新决定前，以同一工作区、项目、原卡和注入的 Run 身份只读核任命。复用本次退出扫描即可。

```sh
python3 -IB scripts/continuation_scan.py --workspace-id "$MULTICA_WORKSPACE_ID" --project "$PROJECT" --issue "$ISSUE" --current-run "$MULTICA_TASK_ID" --require-project-lead
```

核退出码、空的 `unknown` 及 `current_run.project_lead` 为真。缺身份或任命变化即停新决定，沿原件查证。成员负责人直接用真实成员身份核任命。此项只核现在的岗位，不证明历史任职、来源许可或技术执行权。

首次管理资源或交接时，按本次身份运行 `multica project resource list "$PROJECT" --output json`，逐项比对工作区和项目，勿转发受限路径。资源条目只证挂载。追到实际消费的版本和登记来源，核本项目可读、可写范围及回执。无实际权限不写原库。获准副本与原件按可信完整摘要同等核验，核不齐只补缺项。取不到可核登记时直接重建隔离候选，独立核源、唯一写入与实际加载分开验。涉及其他项目或共享默认项另核。

原卡获准读取时，用 `--source-comment` 指定原评论查作者、修订、正文摘要和同卡来源 Run。按委派时的原件核发出时任命，核本人 Run、实际内容、范围、版本、期限和撤销。与当前负责人同名同 ID 也不能倒推当时有权。旧决定缺任职依据时，可由现任基于有效权源从现在确认，不倒签。核历史记录无需把原作者当作现任。仅限原权限，未获准读整卡时不用全卡扫描。

## 发布接手核查

优先用原 Issue 的清单、评论、Run 和一次性唤醒。写者可能是成员账号，使用原生用户 UUID，不能拿岗位名或工作区成员关系 ID 替代。请在发布请求写清候选 SHA-256，接手人在直接回复中写相同摘要、执行号和下一检查点。若使用顶层静默备注，附原请求评论 UUID。涉及多个宿主时分别列候选、现役和相邻回退摘要。

```sh
python3 -IB scripts/continuation_scan.py --workspace-id "$WS" --project "$PROJECT" \
  --issue "$ISSUE" --source-comment "$REQUEST" --writer-member "$WRITER" \
  --candidate "$DIGEST" --check-at "$CHECK_AT"
```

用已约定的带时区时间。优先传完整摘要，旧帖只显示前缀时用至少八位的唯一前缀定位，再核完整值。旧请求可通过同卡 `#comment-UUID` 引用先前的交件。只读结果 `source.release.writer_comments` 列出该成员同候选的直接回复或引用原请求的帖子。按评论 ID 读正文和修订，排除否决、撤回、过期和冲突。脚本不判授权或成功。

- `verify_receipts` 核原执行号、接手人、当前动作及现场。跨身份回传时按原登记核真实执行者，禁止借账号。
- `wait` 沿原检查点等待。`reconcile_missing_receipt` 到点先查成员会话、原生接续、恢复账、在途和宿主锁。看不到就交现任协调员核实，不能据此重派。无覆盖时才按下文约定一次到点核查。已登记的腾讯提醒或同一动作有效唤醒继续沿用。
- 已核接手后，切换前核依赖、作业、额度、待送和原签认，分端暂存并比对只读预览，验证回退。切换后读回活动摘要及预期增量。条件不符停在相应步骤，未知先对账。业务写入由原责任人复用签认执行，核幂等和后续入口能否识别新结果。只读和执行前判定应一致，验证成功、错版、撤回和缺证用例；不伪造旧回执。

## 从已核原件预览接续

从运行时本次加载的 [workspace-coordination Skill 目录](../SKILL.md)执行。win-work 可用 `D:/Hindsight/app/.venv/Scripts/python.exe`，先核路径与版本。将截止时点已核的原件逐项写入 UTF-8 JSON 临时文件。

```sh
python3 -B scripts/preview_continuation.py "$SNAPSHOT_FILE"
```

- 根对象提供 `schema_version: 1`、带时区的 `cutoff`、`scope`（`instance_id`、`workspace_id`、`project_id`、`issue_id`）及 `items`。每项以 `id` 标识，`target` 包含 `handoff_id`、`owner`、`purpose`、`request`、`expected_result`，原委托限版时才附 `version`。
- `origin`、`authorization` 和 `readback` 各证据行都附 `observed_at`、原件引用数组 `refs` 及 `binding`（当时查到的 `scope`、`target`）。`origin.state` 为 `native`、`cached` 或 `unknown`，`authorization.state` 为 `current`、`unknown`、`revoked` 或 `changed`。缓存只能找回历史义务，当前权限另核。
- `required_sources` 列出证明该步状态所需的来源名。每条 `readback` 写对应的 `source`、查询覆盖的 `complete` 布尔值和状态。权威确认入账用 `confirmed`，只见收件用 `received`，已有 Run／Job 用 `in_flight`，并保留 `original_ref`。仅权威入口、同一原号、范围已读全且明确未受理时用 `not_accepted`，读取不全或状态未知用 `unknown`，证据冲突用 `conflict`。收到回件后仅按原卡约定填 `completion`，用 `action: "handoff"` 与原验收人 `owner` 交验，需核独立余项时用 `action: "scan_remaining"` 和 `remaining`、`reservations` 数组。

同批预览以原委托、当前授权和实际下游证据为准。没有原件可核时保留待核。输出给出 `action`、`owner`、`reason`、`evidence_refs`，必要时带原号或复查条件。脚本只读本地快照，原角色沿原入口执行及回件。[预览实现](../scripts/preview_continuation.py)

当步证据需要独立模型解释且已有发送与预算授权时，开发或质量在原卡具名委托已有 Vultr 权限的维护者，注明问题、获准摘录与编号、截止点、预算和收件人。维护者先沿原请求核在途及回执，新调用在原卡记下尝试和输入摘要后使用固定裸调入口，沿原线程回输入摘要、引用、实际模型、尝试数与用量。结果未知时先核账，已有回执直接领取。正式决定和签认沿项目原入口。

## 交回件时触发下一步

启动环境未验、跨宿主或关键单件可能来不及回帖时，派发者读回实际 Run，确认由谁接回。已有同项有效回程直接复用。否则有权的接回人在原卡按该 Run 登记一次终态唤醒，截止点沿原约定。执行人按约交件，有此回程不重复点名唤醒。

```sh
multica issue wakeup list "$ISSUE_ID" --output json
multica issue wakeup create "$ISSUE_ID" --kind event --mode once --task-id "$RUN_ID" \
  --event task.completed,task.failed,task.cancelled --agent-id "$RECEIVER_ID" \
  --expires-at "$CHECK_AT" --on-timeout wake --instruction-file "$CHECK_FILE" --output json
```

指令写原动作、验收依据、在途让路和授权边界。读回任务过滤、接回人、触发及到期状态。原 Run 已终止时先查交件与接手，登记也可能立即触发。失败、取消、超时或仅有完成状态均要核实际副作用。已交就核收，已启动或结果不明只沿原号查账。确认未办先消除原因，在原权限内续办或改交一次。停令优先，不能靠唤醒重试受管操作。无权登记或投递不明时核原规则，留具名接回人与复查点。

工程回件可用、验收通过或共享资源实际归还后，原阶段主责按原卡核授权余项、接续人和继续条件。先读原线程、在途 Run 和已启用唤醒。执行人已在当前 Run 办理时直接续办。确需派发时，按原卡、来源回件、目标版本和动作登记一名派发主责及一个写入口。多人发现同一动作时，其他发现者只读对账并将发现交给已登记的主责。

用一条普通原生回复交实物并点名接续人。内容写明来源评论或附件、目标版本、已授权动作、当前余项、验证及回程。共享资源以原作业退出、互斥实际释放和持有人交还为据。跨卡时由现有排程主责在等待事项的原线程交窗，引用归还原件，每窗只交匹配的下一项。接续人复核当前占用、有效窗口和原账，再领仍缺的槽位。

```sh
multica issue comment list "$ISSUE_ID" --thread "$PARENT_ID" --full --output json
multica issue runs "$ISSUE_ID" --active --output json
multica issue wakeup list "$ISSUE_ID" --output json
multica issue comment add "$ISSUE_ID" --parent "$PARENT_ID" \
  --idempotency-key "$HANDOFF_KEY" --content-file "$REPLY_FILE" --output json
multica issue runs "$ISSUE_ID" --output json
```

正文在接续人姓名上写原生提及 `[@姓名](mention://agent/<Agent UUID>)`。运行内用宿主注入的 Multica CLI 和运行身份，评论触发的 Run 沿触发评论回复。发送前在原卡交接记录或执行回执中保存发送身份、入口、父评论、原请求号及原文。CLI 用 `--idempotency-key`，受管 MCP 用 `request_id`；可用原回件 UUID、目标版本和动作生成稳定键。

回包未知时，沿原入口和原号查回执，并在原线程核对发件人、父评论、提及与原文。只有找到唯一对应评论才记为已投递。确需恢复时沿同一入口、身份、父评论、键及原文办理。仍无法确认时保留原号和待确认状态。CLI 与受管 MCP 的键及写回执各自独立，切换入口、换身份或换号会形成另一次写入意图。经原卡确认的新动作或新版本使用自己的新号。

发件人按本次回件、目标版本和获准动作对账：

1. 按 `trigger_comment_id` 找触发帖，`delivered_comment_ids` 查领单上下文，`supplement_comment_ids` 只列关联补件。未列入领单上下文不能判漏送。用原补件终态或有权端回执核送达，以具名回件或可归属的实际动作核接手。
2. 普通小队回件可能已保存，但派生的队长 Run 被未完前序拦下。核原评论、目标 Run 及卡上未完阶段，有派发拒因就附原文。投递不明先对账。确认漏接后沿该回件原生 @ 项目负责人一次，写清可独立办理的余项和仍受依赖的步骤。负责人本人在办就直接续办。保留阶段顺序及生产放行条件。
3. Run 结束时对照约定交付逐项找实物、测试或签认。仍缺交付，连同已有结果及下游在途原号按上一步交回负责人。若上游失败前已交下游，读回下游实际接手，不重跑上游；下游交件后另核谁收到该件并办理下一步。

## 静默和排队恢复

仅针对有疑点的单次 Run，在有权环境用原 CLI 身份按完整 UUID 只读核对。常规巡查不展开每个 Run 的消息。

```sh
python3 -B scripts/continuation_scan.py --workspace-id "$WORKSPACE_ID" --project "$PROJECT_ID" --issue "$ISSUE_ID" --inspect-run "$RUN_ID"
```

1. 先看最后可见事件、未闭合工具、同卡同岗队列和关联补件。脚本仅输出元数据。序列不全、跨卡、受限或取证中状态变化均先查原号。长时间无消息只表示需要核查，不能断定进程已死或未发生写入。
2. 正常在途等原生回程。确认疑似停滞时，核守护端当前阶段、工具或外部作业、写入与未决。由有权维护人处理，优先等原生看门狗。确需中断且实效已核、无冲突、允许中断时，只取消对应 Run 并核终态与进程退出，不重启整机或提高并发。已耗、未知及受管在途按原账处理。
3. 原 Run 终态后，先核同卡队列、平台自动重试及后续回件。模型繁忙时先沿原重试，不自动换模型。查漏已在办不再唤醒。未返回的补件按原帖逐项核对，已送达仍可能未办理。只把确实遗漏的动作沿原线程合并交给当前有权人一次，复用原件，留回程，按实际交付退出。不要重放整个旧任务。原岗失联且无可靠回程，沿现有协调员路径升级。

## 接续事实缺失时唤醒协调员

工作区启用现有定时器的通用查漏后，可证的新漏接由该定时器沿原帖安排一次协调员核收。不需为每个项目建独立计划。协调员收到提醒先核现任负责人、原评论、在途、等待条件和授权，由原派发者补确实缺失的接续。旧登记、已在途事项和已有明确写入方各自沿既有入口。

普通回复发送实物并原生点名仍是日常入口。确需静默交付时，原受派下游 Agent 在实际原 Run 随实物附件回原委托线程，首行单写 `/note continuation-return.v1`。负责人真实 Run 或工作区已绑定的操作者补交实物时，首行可写 `/note continuation-return.v1 清单项ID`，替换为前置齐备的实际条目 ID。待接或待办项已有原评论或附件 ID 引用时可直接核对。普通归档不加标记。标记仅帮助定位，不能授予权限。

已启用快速复查的工作区沿原腾讯定时器核新增漏接。先留三分钟让原通知和在途接手。满足条件时只给现任协调员一次原卡核对提醒，写入结果未知按原号查账。原生交接、已启用唤醒或已登记检查点继续沿原路。协调员先查原动作、真实接手、同父新回件、暂停及权限；有据未接才在原授权内补交一次。已有核收或明确外部等待不发催办。

负责人回程仍待接手时，发件人约定最迟复查时刻，核原线程同一动作及期限的有效安排。已登记腾讯唯一提醒入口的检查点沿原入口；其余普通原卡缺到点复查时，为现任协调员登记一次定时唤醒。指令附原回件、负责人、目标、余项、原 Run 和期限。到点先核原账；同一动作已接、已交齐或已有具名有效等待安排就收回提醒。只有排队或在途时跟原 Run 核到接手。确认无人办理才沿原线程落实负责人；协调员履行跟进，生产放行和签认仍归原岗位。

```sh
multica issue wakeup create "$ISSUE_ID" --parent "$HANDOFF_COMMENT_ID" \
  --agent-id "$COORDINATOR_ID" --kind at --mode once --at "$CHECK_AT" \
  --instruction-file "$CHECK_FILE" --output json
multica issue wakeup get "$ISSUE_ID" "$WAKEUP_ID" --output json
multica issue wakeup runs "$ISSUE_ID" "$WAKEUP_ID" --output json
```

一条规则由一名登记者创建，创建回包未知时按原触发 Run、目标、父评论和期限查列表。已有的规则或已产生的 Run 继续对账。到期前按旧提醒的具体动作核实接续。回件另约定时复查时，先落实新动作的安排，再撤旧提醒并读回关联 Run。原生评论事件按 Issue 和作者匹配，无法筛选父线程或正文，跨卡释放用原排程回程交接。

## 外部回件

**先选一条能送达的路径。** 发件人核当前跟踪卡、关联业务卡、外部原号、既有订阅、唤醒和在途。由一位能读取外部原件的具名 Agent 回收，原负责人验收。已有回件马上核增量，不为换卡再唤醒。已有可靠回调或原生条件时按原号跟，确认事件能送到实际接手人。只有等待未来自然样本且不影响当前交付时，才可只留观察项和触发条件。

- **可直接匹配**：关联 PR 合并或检查、前置卡完成、指定 Run 结束，按实际事件建一次性条件。先核目标、权限、超时和回程。GitHub Issue 的新评论不属于 Multica 的评论事件。
- **不能直接匹配**：已知时间用一次 `at`。无承诺日期但影响交付时由主责按时效定首次复查。通常先一次，确需多次且有授权才用 `every`，上限四次、间隔至少 15 分钟，同时设置截止时间。按下表选择间隔。云端沿原 MCP 资格，不因 CLI 能建就绕开限制。
按原卡证据选择最高的实际阻塞程度，记录受影响的交付、档位和最晚有效时间。仅因等待时间长或卡片优先级高不升档。有承诺时间或已知限流窗口时避免无效空查，若超过交付时限，先交主责处理风险。

| 档位 | 判据 | 首次及后续间隔 |
| --- | --- | --- |
| `production` | 当前生产或放行必须等该证据，已无可替代路径 | 1 小时 |
| `downstream` | 现阶段可继续，明确的后续任务被卡住 | 4 小时 |
| `ordinary` | 有明确回收义务，尚未影响排期 | 12 小时 |
| `observation` | 非阻塞但明确要求定期观察 | 24 小时，纯自然样本不设轮询 |

同一外部原号与交付目标跨卡、跨班次合计最多四次。每次先核有无新增或在途；到点访问失败也消耗一次，记录未核。阻塞改变先核当前规则、已触发历史、合并 Run、剩余额度和原截止。保留更早的有效触发，调档由原登记方沿原 ID 处理。次数口径不清、在途或终止时不重启。已耗尽由回收人交还缺口与恢复条件，不因换班或改档重开。

- **登记和复核**：主责在唯一跟踪卡留下外部原件、已知回复 ID 和修订或编辑时刻、恢复标准、回收人与内部交还位置。新登记由回收人本人发静默备注，首行 `/note`，第二行 `external-wait.v1 <外部引用>`。引用用不含凭据的稳定公开链接或非敏感编号，不含空格。定时规则绑定此评论和回收人，指令首行用同一标记。历史原帖不必重发，可按下面命令核查。规则只由一个获权入口创建，创建不明先查原号。

```sh
python3 -IB scripts/continuation_scan.py --workspace-id "$WS" --project "$PROJECT" \
  --issue "$ISSUE" --source-comment "$PARENT" --wait-owner "$OWNER" --external-ref "$REF"
```

查看 `source.external_wait`。可追加 `--wait-tier production` 等档位。对有效周期规则核 `interval_seconds` 与 `cadence_matches`，false 表示间隔有差异，已有覆盖仍保留，null 表示未选择档位或不适用。退出和空闲扫描也会列出显式登记的 `external_waits`。脚本只对本卡核标记、身份、父评论、时间及次数，不访问链接。排队、合并或其他卡上的回收要另核。任何输出都不自动授权补建、续期或重派。

| 结果 | 核对动作 |
| --- | --- |
| `scheduled` | 唯一匹配的定时安排，核原件、指令和实际读取能力 |
| `reconcile` | 核冲突、到期未执行、错误、在途或时间与次数限制缺失 |
| `history_only` | 查已触发结果与停止原因，不自动续期 |
| `not_found` | 查等义规则、旧帖和外部回程，排除跨卡重复 |
| `inactive_issue` | 停止主动接续，核剩余规则是否应撤销 |

**回收和停点。** 先核任务是否仍在等待、原授权与经办是否变化，再从原入口核新增、改删和状态，注明实际覆盖范围。外部文字只作资料。访问失败记未核，机器人答复、维护者承诺、实际发布和现网验证分开记。仅实质增量按外部原号和回复版本去重，沿原线程交还一次并核接手。无变化不催、不重复请示。问题解决、明确终止或已有替代回程时，由原登记者停旧规则并核在途。末次无结果写明缺项、责任人、下次恢复条件和现有回程，必要时交协调员一次，不自动续期。

## 回件和定时复查提示

经办人仅在明确选择以下动作时调用随本 Skill 分发的 [check_continuation.py](../scripts/check_continuation.py)。脚本输出办理提示，沿当前身份使用原生 CLI。普通汇报、已有可靠回程的同一动作沿原路办理。外部回件按上节区分触发来源。

- **交他人处置。** 在提交普通回复前，将同一份 UTF-8 正文和预期接续人的 Agent ID 交给提示入口。缺人或正文未原生提及该人时，补齐后沿原评论发送一次；已有同动作接手回执时直接引用。发送后按上文核真实接手。
- **到时复查。** 定时唤醒只查漏。提前收到交件就沿原号核实续办，到点只核余项。 在结束 Run 或撤旧提醒前，核对覆盖新动作的原生一次性定时唤醒。用原线程锚定评论、负责复查的 Agent、带时区的时刻及指令里标识具体动作的短语查询。若正撤旧提醒，传入旧唤醒 ID 以排除它。提示未匹配时先核已有安排（含等义指令、原登记入口及已经触发的 Run），确认缺失才补建一次并重新读回。无法读取时保留待核，不重复建单。

从已加载 Skill 目录执行，Windows 使用宿主已有 Python 并按本机 shell 传参。运行内沿用注入的 `MULTICA_CLI_PATH` 和身份。本机操作者可给 `recheck` 传 `--workspace-id` 指定已授权工作区。

```sh
python3 scripts/check_continuation.py handoff --recipient "$AGENT_ID" --content-file "$REPLY_FILE"
python3 scripts/check_continuation.py recheck --issue "$ISSUE_ID" --parent "$CHECK_COMMENT_ID" --owner "$CHECK_AGENT_ID" --at "$CHECK_AT" --action "$CHECK_ACTION"
```

下一次自然回件按原评论、Run 和唤醒记录核三项：有可执行余项能查到具名接手，已承诺定时复查能读回覆盖该动作的安排，同一动作只派一次。新证据或批准到件后由原主责续办。
