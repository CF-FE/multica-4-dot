# 登记一个项目并核收解阻事项

**升级按[版本兼容规范](../AGENTS.md#unblock-版本兼容)办理。** 依次核对具名 profile、API origin、原卡范围、只读预览、一次真实提醒和同键重放；记录实测版本及具体缺项。

从仓库根目录运行 `python3 -m unblock`，Python 3.11 及以上。以下命令中的 `cases.json`、`snapshot.json` 和 SQLite 均为操作者私有文件；案例使用占位标识。本地方案、隔离回执和真实业务验收分别登记。[设计](project-unblock-loop.md) · [ADR-006](decisions/006-project-unblock-loop.md)

## 准备与发布摘要

1. 从已核的项目任职和原 Issue 登记实例、工作区、项目、协调员及有权方；为不同事项选择本件需要的证据。为固定线程记录原卡和根评论 UUID。同一项目的岗位、客户端绑定和权限依据可复用。`cases.json` 采用以下外层结构，`defaults` 与单卡字段互斥。实际字段、岗位和证据示例分别见[摘要格式](unblock-record-format.md)与[原生接入](unblock-native.md)。

   ```json
   {
     "projects": [{
       "defaults": {
         "instance_id": "<实例>", "workspace_id": "<工作区 UUID>", "project_id": "<项目 UUID>",
         "coordinator_id": "<协调员 UUID>", "roles": {},
         "cli_path": "<multica 绝对路径>", "cli_profile": "<具名 profile>",
         "origin": "<已核 API origin>", "expected_user_id": "<操作者 UUID>"
       },
       "cases": [{
         "issue_id": "<原卡 UUID>", "thread_id": "<根评论 UUID>",
         "required_evidence": ["technical", "business", "isolation"], "notifications_enabled": false
       }]
     }]
   }
   ```

2. 协调员核源证据后准备快照。用下列命令校验并生成静默备注，再以**协调员本人原生 Agent 身份**在原线程发布；精确读回作者、根评论、修订号和目标。单调增加修订号，保留原备注。同一核收事项沿用检查点 ID；确有独立的下一项工作才取新 ID。

   ```sh
   python3 -m unblock prepare-note --config cases.json --issue "$ISSUE_ID" --snapshot snapshot.json
   ```

3. 原生读取只用已登记的服务和身份。把专用凭据从获准的环境入口提供给运行进程。绑定信箱时核原 job、原摘要、收件人和协调员已核的原结果版本。源不可用或有歧义的卡单独显示待核。普通文本、接口入箱和资源绑定都不能签发岗位任职或业务许可。

## 日常入口

```sh
python3 -m unblock summary --config cases.json --issue "$ISSUE_ID"
python3 -m unblock g8 --config cases.json
python3 -m unblock tick --config cases.json
```

`summary` 返回最近一次由协调员核收的摘要、原评论、各项条件、责任人及来源增量。`basis=coordinator_reviewed_summary` 表示程序核了摘要作者和原线程，并根据登记与引用计算下一步。实际业务授权、产物来源和验收由有权人对照原件核准。`g8` 是登记范围内的只读查询，按现有 v1 字段筛出待接手、待核及跨端跟进项。G8 查交办进度、回收结果和反馈以原 Issue、原请求和原 `job_id` 为准。旧回执中的责任人和复查点由协调员按现任分工在原线程补新修订。字段释义见[摘要格式](unblock-record-format.md#cli-消费评估结果)，角色分工见[协作规范](../skills/workspace-coordination/SKILL.md)。

`tick` 默认预览。在另行获准的项目，将指定登记的 `notifications_enabled` 设为 `true` 后，才使用下列实际通知命令。可以挂到现有调度器，每次完成就退出。单卡试点使用 `--issue`，保存同一私有 SQLite 的绝对路径。

```sh
python3 -m unblock tick --config cases.json --issue "$ISSUE_ID" --db "$LEDGER" --apply
python3 -m unblock recover --config cases.json --issue "$ISSUE_ID" --checkpoint "$CHECKPOINT" --db "$LEDGER"
```

原线程补件、信箱新版本和到期是同一回合的触发线索。`tick --apply` 的写入是给所属工作区现任协调员创建一次性原线程唤醒。原卡已有执行或合适的在途唤醒时显示 `deferred` 及原因，常规预检不会消耗本轮认领。结果不明先 `recover`，用原通知和实际开始的精确 Run 确认投递，再取协调员的接手回证。输出中的 `source_reads_complete` 表示数据覆盖情况，`notifications_unconfirmed` 计数仍待核的发送。新的账本文件会丢失旧认领历史，须保护并备份原文件。判定可恢复时，项目负责人核对最新授权和在途，沿原卡执行。

## 腾讯协调端与 G8 原卡交接

腾讯 VPS 的 [systemd 定时器](../deployment/unblock/multica-unblock.timer) 在上一轮结束约一分钟后检查登记项和已启用的工作区。原生 API 走回环，各协调员所属的 Daemon 领取 Multica Run。Windows 原启动脚本保留只读操作。

腾讯写入口使用 `cases.json` 顶层的 `"appointment_ssh_config": "/etc/multica-unblock/appointment-ssh.conf"`。任命只在 jp-vps 的云网关办理。腾讯端的[受限 SSH 入口](../deployment/unblock/appointment-ssh.md)须对准当前网关的运行凭据。同一工作区的卡共用最近一次核实的任命，缓存位于原 SQLite 账本的 `unblock_appointment_cache` 表。没有启用卡或已缓存且原卡线索未变的空扫不会连接 jp-vps。首次缺缓存，或原生摘要、受信交接出现较新的不同协调员时，按工作区刷新。线索本身不能指定提醒对象。

真正新建提醒前实时核对工作区、协调员、网关运行代次及激活时刻。查询失败或发现换任时，本次发送暂缓；只有确定未进入原生 POST 才释放本轮空认领。网络恢复后，下次巡检使用原检查点重新核验。已发提醒沿原 marker 和原 Run 对账。新增工作区时按[只读身份说明](../deployment/unblock/appointment-ssh.md)登记可读范围。

换任后由新任在原线程核收并签发摘要，原检查点和 SQLite 账本继续使用。网关没有逐工作区的任职生效时间，因此取本次网关激活时刻作为可证的最早时间；即使人员未变，网关重启前的旧摘要也需要重新核收。已经提交给 Multica 的唤醒由平台继续处理。严格交接时先停止该范围的新提醒，核清旧任仍在途的规则和 Run，再使新任命生效。客户端的最后一次查询与平台收件跨越两个服务。

1. 对获准接收巡查交接的卡，在登记增加 `handoff_member_id`。从一次网关静默备注的原生作者读回成员 UUID。协调员先在固定原线程发布带检查点的摘要。网关备注作者、接收提醒的协调员、运行该协调员的宿主分别核对。
2. G8 核到新阻塞时，用现有 Multica 网关的 `add_issue_note` 在原卡留顶层静默备注。请求沿原实例、工作区、项目、Issue 和固定 `request_id` 办理。`content` 为 `unblock.handoff.v1 ` 加 JSON，包含 `instance_id`、`workspace_id`、`project_id`、`issue_id`、`thread_id`、`coordinator_id`、`checkpoint_id` 和 `evidence_ref`。工具自动添加 `/note `。原执行端读回 `comment_id`；响应未知时沿同一请求对账。
3. 腾讯端核对作者、原线程、检查点和创建时间。日志里的 `patrol_handoff:<评论 ID>` 可以追到本次提醒的输入。用原生 wakeup 的触发记录核对实际启动的 Run，再读 Mike 的原线程回证。多个客户端共用网关身份时，具体是哪一次 G8 巡查写入，还须与 G8 自身回执关联。
4. 验证因果关系时，隔离卡的 `due_at` 设为 `null`，先观察一次自然巡检得到 `quiet`，再发静默交接。下一轮和后续重放应取得同一提醒、Run 和服务端启动时间。新增业务卡须登记实际授权、协调员及原线程。

部署入口在 [deployment/unblock](../deployment/unblock/)。升级 Multica 后运行 `sudo /opt/multica-unblock/sync-cli`，再按版本兼容规范复验。停用腾讯端可执行 `sudo systemctl disable --now multica-unblock.timer`，等待当前服务退出并核查在途提醒。切回其他主机时，先停原发送端，转移并核验**最新** SQLite 账本，再启用一个发送端。

## 字节验收与回退

只在实际获准的主机和路径使用下列命令。目标副本已存在即可读验；工具只产生内容证据。第一件、整批迁移和整卡的业务验收分别由指定人确认。[校验字段及系统差异](unblock-artifact.md)

```sh
python3 -m unblock verify-copy --source-root "$SOURCE_ROOT" --source-relative "$SOURCE_FILE" \
  --target-root "$TARGET_ROOT" --target-relative "$TARGET_FILE" \
  --expected-bytes "$EXPECTED_BYTES" --expected-sha256 "$EXPECTED_SHA256"
```

停用时先停止相应调度并关闭该登记的新通知，核对在途的原生唤醒及 Run。已存在的原生规则按[接入说明](unblock-native.md)核对或停用。保留账本和原回执，继续用 `recover` 或原生只读入口核对。项目负责人沿原卡续办，协调员协助落实对口，G8 沿原委托查询和收回结果。

## 工作区新增漏接复查

云端 Dot 与本机复查共用原账本认领。部署顺序、跨端停写、检查未知预约与回退见[原生唤醒接入](native-wakeup-cloud.md)。不得在云端仍有写权时单独降级本机复查服务。

2026-12-12 起，cloud-work 在原 multica-unblock.timer 每轮结束后调用 [pickup.py](../deployment/unblock/pickup.py)。这与逐卡登记的旧检查点共用一个 systemd 服务、原生身份及 SQLite 通知认领。旧登记卡（含已停提醒的登记）整卡让路。工作区规则只提醒现任协调员查原件，任何业务动作仍须核当前授权、实际承接与原卡约定。没有后台模型巡聊、循环重跑失败业务或业务许可继承。

### 项目如何继承

工作区可见、未归档、未停用且已有 Agent 负责人的项目自动进入**回件复查**。项目缺任命时另走[主责复查](#主责复查)。各项目按原生状态类别识别。既有在途、排队、目录等待、原生唤醒和旧提醒主体优先。阶段前置未完时仅核已经发生的独立交接回件。普通依赖未清、明确暂缓、待外部许可等沿原等待。

1. 原卡先走原生具名交接。退出时用[退出与空闲复查](../skills/workspace-coordination/references/continuation-triggers.md#退出与空闲复查)检查同父补帖、触发和补充评论。交付须另查原件。已签收、已采用、等待及未决原因分开记录。单一写者沿原号补缺。
2. 腾讯定时器核对工作区及卡片变化。新回件先留三分钟给原执行链。原负责人实际委托的下游有回件却缺接手，或原操作者具名请求绑定的负责人 Run 失败且没有后续办理时，核有无真实缺口。仅带附件或只写在办不构成派发依据。漏提及时需有明确回程语义与实物，静默回件用下述标记。校验失败的卡保留待核。
3. 原受派下游确需静默回件时，随附件在原委托下首行写 `/note continuation-return.v1`。受信操作者或现任项目负责人在原卡补交清单所需实物时，首行可写 `/note continuation-return.v1 <条目ID>`，替换为实际 ID。清单须前置齐备，待接、待办项也可在依据中直接引用该原评论或附件 ID。普通归档不加标记。不要在静默交件后为同件再部署第二个发送端。
4. 仅有新事实才取当前协调员任命。发前再读权限、版本、原件、Run 及原生唤醒。原库先持久认领再发一次原生条件唤醒。按原派发与下游 Run、失败源评论或清单行摘要区分事项。后到的同项补件、回执丢失及重启均沿原通知核账。未证实受理的请求保留 unknown。协调员读原件核实，仅确认真实漏接且在既有授权内才沿原帖恢复一次。其他例外仍由原每日查漏处理，不按卡上没有 Run 的时长推断授权。

### 主责复查

可选的 `ownership_since` 启用[快速检查](../unblock/pickup.py)，复用工作区目录、原账本和现任协调员任命。先处理原回件，再看以下两类责任线索。只有可访问、未暂停的项目、受信操作者创建的顶层未阻塞卡能作为提醒入口。跳过旧登记、带受管元数据、属性、请求人或已有执行、评论、唤醒记录的入口。

| 线索 | 去重范围 |
|---|---|
| 启用后创建，待办或进行中，未指派且描述为空 | 每卡一次。含自由文字或清单时可能已有约定，交人工核实 |
| 项目负责人类型与 ID 均为空，且有合格的活动卡可供核查 | 每个项目一次，选一个合格入口。成员任主责不视为缺位。无项目归属、无可用入口或读权不足时不自动派发 |

首次观察后给三分钟正常接手时间，无关编辑不重置。每轮至多展开八个入口，每个缺口至多两个。仅用真实 Issue 级一次唤醒，父评论为空。写前重核任命、权限、版本、原生历史及跨端认领。协调员只核查主责，无权藉此解除暂停、代签或启动生产。

原库 `unblock_owner_watch` 记录本次空缺的首次观察、到期点和选卡位置。恢复指派或项目任命后再次出现缺口才重新计时。通知账 `ownership:` 前缀保留投递凭据，未知时沿原号只查。正常未解决项十五分钟后复查，发送暂缓时三分钟后查。到期不重复发送。日志中 `verify_handoff` 要求查实际承接，`unknown_delivery` 要求查旧号，`manual_review` 和 `no_project` 留给[每日兜底](v3/project-collaboration-implementation-plan.md#工作区主责巡查)。负责人在原卡核接手、恢复与验收。发现、通知、接手耗时分别记录。

### 有主任务的接续复查

腾讯原服务在回件判定之后检查有主卡。配置 `continuation_since` 为独立生效时间，必须带时区，不早于原 `since`。按来源评论时间排除历史事项。先保留旧登记、受管交接、原回件和有效唤醒，卡面或线程信息不全时保留人工核查。只查对工作区可见、有效 Agent 负责人本人受派的 `in_progress` 卡，要求无阶段和原生阻塞、清单有效、有未完成且清单前置已齐的行。规则见 [continuation.py](../unblock/continuation.py)。

| 可查线索 | 必要依据 |
|---|---|
| 有主无下一步、等待许可未见请示 | 现任负责人在真实完成的 Run 内直接回受信操作者的定向委派。仍有待办或待接，或等待行明确涉及许可。核同轮交接、请示及暂停等例外 |
| 答复未见续办 | 受信操作者在负责人具名请示下直接给出可识别的完整短答，没有后续实办回证。仅提示核账，不作授权判断 |
| 复查已触发但未见回件 | 同一来源评论绑定的负责人一次性定时规则已触发，能核到该 Run 终态，无新回证。仅写了时间不视为已执行 |

保留三分钟交接宽限。进行中、排队和目录等待期间不发送。有效唤醒让路，候选按下次触发和宽限安排重查，缓存不永久吞掉静默到期。无关归档不改变原来源。唯一键按实例、工作区、项目、原卡和来源合并，防重与丢回执沿原账和 `wakeup_gate` 办理。只提醒现任协调员核原件，提醒、接手、实际执行与交付分别核实。检查不判权限，不替原负责人请示。

**覆盖边界。** 缺清单、非负责人受派、复杂或带点名的长答、无父评论绑定的定时器、自由文字表达的独立分支及有冲突的证据，不能依靠分钟规则完整识别。停令和条件筛查只能识别部分表达。正常外部等待、已请示待回复由原主责接回，日巡查实际履约。不要把“零提醒”报告为“没有遗漏”。

### 实派失败复查

负责人优先用原生一次性终态唤醒。现有计时器的 `failure_since` 只查启用后创建的直接实派 Run。复用原回件路径优先级和原卡保护。限可见、无阻塞、未分阶段的在办卡，清单有前置已齐的待办、待接或在办项，原生实派和当前非项目负责人岗位相符。失败或超时可无评论。completed 还须有同 Run 同终态时刻的原始顶层工作区失败回件，明确未执行。成功、取消、来源不清、停令、受管保护、已有接手或在途均让路。不能从普通文本判断是否获准。

宽限三分钟。通知沿原 `continuation:` 认领和 `wakeup_gate`，按实际 Run 防重，写前重核。仅提醒现任协调员核实。无评论时沿 Issue 级入口，不伪造回件。丢回执只查原号。未反映在目录活动时间或修订的无评论终态、没有清单、复杂报告和普通评论委派不保证分钟级覆盖。依靠原生终态回程和日巡补查。

2026-12-20 14:13:22（北京）在 cloud-work 启用 `pickup-03adc8a341d3654f`，清单 SHA-256 为 `03adc8a341d3654f675c0f1776141a5051495f2af988ce0ec732d62d712c1266`。原身份 `pickup.py preview --preview-failure-since 2026-12-20T03:55:11Z` 核三项目、20 张活动卡，未出现新提醒或读取异常。原有一条主责任命人工核查保留。真实时间线与回件截到故障时，重建当时受派人并以当前清单回放，45 秒仍在宽限，假设 241 秒无人接回才命中。现场已有人接手不提示。未人为制造线上故障。

单停本项移除 `failure_since`，保留新程序对账。整体回退先用本版 drain，确认通知与唤醒认领两账均无未决，核无并发配置变更后，在服务空闲时恢复 `pickup-56fb924caf105a3b` 及 `/etc/multica-unblock/pickup.pre-failure-03adc8a341d3654f.json` 对应原配置，保留账本。未排空不能用旧版恢复无评论提醒。

### 发布和回退

从仓库根目录运行以下检查及构建。包内只有清单列出的源文件，issue_checklist.py 取公共 Skill 同源正文。复核宿主原登记、单一发送端及当前权限，使用原服务账号和原凭据来源。其他工作区如需启用，先核该工作区的明确委托、原生操作者绑定和现任协调员读取入口，不复制本工作区配置或令牌。

```sh
py=../decision-service/.venv/bin/python
PYTHONPATH=mcp "$py" -B -m unittest discover -s tests -p 'test_pickup*.py'
PYTHONPATH=mcp "$py" -B -m unittest discover -s tests -p 'test_unblock*.py'
PYTHONPATH=mcp "$py" -B -m unittest discover -s tests -p 'test_*continuation*.py'
"$py" -B -m unittest discover -s tests -p test_issue_checklist.py
"$py" -IB deployment/unblock/build-pickup.py "$NEW_DIRECTORY"
```

- 在腾讯 `/opt/multica-unblock/rollouts/pickup-<摘要前16位>` 解包，核 SHA256SUMS 及其完整摘要。系统管理目录由 root 持有。链接 `/opt/multica-unblock/pickup-current` 指向已核发行。沿原 systemd 服务加载 [20-workspace-pickup.conf](../deployment/unblock/20-workspace-pickup.conf)，daemon-reload 后核原定时器，不启动第二个计时器。
- 原服务从 `/etc/multica-unblock/cases.json` 提取唯一操作者连接。原子更新 `/etc/multica-unblock/pickup.json`，保留 root:multica-unblock 0640、instance_id、workspace_id、since 和 mode。用同一服务身份与凭据执行候选 `pickup.py preview --preview-ownership-since <带时区时间>`，只读核范围和异常。核无未决认领后，按实际启用时点写入 `ownership_since`。原回件水位 since 不变。移除新增键可单独停新，当前发行仍对账。切回旧发行前先核完未决，两端共享防重规则保持不变。
- 查看 `journalctl -u multica-unblock.service` 的 projects、open、grace、busy、inspected、checks 和 unknown。discovery_reads 是发现阶段本机 API 读取次数，不含写前复核、原号对账或模型调用。未启用旧登记的日志与新检查结果各一行。核实原生 wakeup ID、父评论、唯一启动 Run 和具名回件后才确认恢复。无新事实时保留每日兜底。
- 有主接续可先用候选 `pickup.py preview --preview-continuation-since <带时区时间>` 只读核对。启用或移除 `continuation_since` 均须原子保留其余配置。单独停新后保持新版运行，按原号对账 `continuation:` 未决记录。确认 `receipt_json` 未决和跨端未决都清零再撤新版，保留账本。仅看到 gate 完成不能证明 Run 已启动。
- 停新将 mode 改为 drain，读回本轮退出及正在交接的原号。原服务继续核未决回执。停发不撤已投递的唤醒，也不停止旧登记。已确认排空后切回上个发行。首次发布需停用时只撤本次 drop-in 并 daemon-reload，保留原 timer 和 `checkpoints.sqlite3`。不要恢复旧库覆盖新认领。Skill 回退先撤正文新调用说明，再按原 ID 与最新修订还原引用和脚本，保留其他岗位和附件改动。

### cloud-work 接续复查发布（2026-12-20 北京时间）

11:55:10 沿原计时器切换至 `pickup-56fb924caf105a3b`。清单 SHA-256 为 `56fb924caf105a3b0912c61aeb407fc66a34cc8f2f91ad57180456430257e56d`。新增生效时间 `2026-12-20T03:55:10.797697+00:00`，原两项水位与其他配置保留。回退目标为 `pickup-7ce6fa57de6ef7ee`，原配置备份 `/etc/multica-unblock/pickup.pre-continuation-56fb924caf105a3b.json`。

同身份预演覆盖 3 个项目、20 张活动卡，展开 8 张，无待发送候选和读取异常。原主责检查仍保留 1 条人工核查。切换前核原任命、服务空闲及两类未决均为零。11:56 至 11:58 三轮自然运行均成功，发现阶段读取次数 20、5、5，后两轮识别在途。无新提醒、无未决。隔离测试覆盖并发、防误催及失联恢复。自然漏接后的首次投递、接手和实际恢复尚待验证。

### cloud-work 主责复查发布（2026-12-20 北京时间）

腾讯自部署 v0.16.0 的 `internal/service/issue_wakeup.go` 允许空父评论，只有提供父评论时才核归属。隔离 HTTP 测试覆盖无评论新卡、项目缺任命合并、并发认领、冷却、换任、停新和丢回执。用服务原身份只读预演，未见自动发送候选。08:32:22 在原服务空闲、通知和两端认领均无未决时启用。原 `since` 未改，`ownership_since` 为 `2026-12-20T00:32:22.982703+00:00`。原配置在 `/etc/multica-unblock/pickup.pre-ownership-7ce6fa57de6ef7ee.json`，上版为 `pickup-fc1742efb22ee416`。

现行发行清单 SHA-256 为 `7ce6fa57de6ef7ee250ba0630164b3166d5e00f49234d390c5c6aa652b4e1354`。08:33:01、08:34:03 原 timer 自然执行成功，覆盖 3 个已任命项目、18 张活动卡，发现读取分别为 12、6 次。CLOU-11 保留人工复核，零新提醒、零读取异常。无评论触发至真实协调员接手尚待自然样本，不制造无主卡验证。

### cloud-work 验收记录（2026-12-12 北京时间）

工作区 `e25be43b-82b6-419d-9085-bb5c5700b1af`，原 workspace-coordination 修订 50 → 53（1.25.13），已读回全部十个文件和两位不同项目负责人的挂载。原腾讯 multica-unblock 服务 16:42:40 预演，三个项目、20 张在办／待办／审核类原卡，窗口内六张读原件，无异常、无提醒。另三张 backlog 只随每日查漏。16:42:55.814108 启用新增范围。原 Mike 每日 16:00 的计划与云端巡查未提频，旧登记和原确认账保留。

| 受控原件 | 已核事实 |
| --- | --- |
| [CLOU-167 静默实物](http://10.207.56.3:3000/cloud-work/issues/CLOU-167#comment-01a2696b-b8b4-77b4-86b7-3368a8ecd9c1) | 16:43:17，协作路由隔离验证项目。无指派、无原生点名、初始 Run 和规则均零。附件 pickup-receipt.txt 71 字节，原清单 receipt 待接。 |
| 原 timer | 16:43:41、16:44:43、16:45:44 处于宽限，四次本地目录读取／轮，无模型。16:46:50.993649 产生一次规则 `01a2696e-fc71-729d-a720-3b09bb83330d`，对应原补件。首次 receipt_pending，下一轮按同一 marker 确认，未重发。 |
| 原生接手 | 现任协调员兼本项目负责人 Mike 的 Run `01a2696f-5426-7382-881d-10dabdeb67cd` 16:47:15 启动。消息 21、22 核当次挂载脚本运行 exit，下载原附件，按本次触发父帖回证。 |
| [具名回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-167#comment-01a26970-9c37-766f-b7b6-153287543163) | 16:48:37，回件源 Run、作者、直接父帖、字节数和 SHA-256 `9352a786ebab8bb750e23cb67980dd15f2de84ec61a6b3f2b3ba1701a32b11c0` 均相符。16:48:43 完成。补件到启动 238 秒，到回件 320 秒。原件各一份，受控样本 n=1，不能推定长期 P95。 |

实卡首次触发由发行 `cad3cc0e5929b33d` 完成。核到账中一笔已确认、无在途后，在 drain 下切到 `1406ff79a99e9379`，沿用原切换时点和原账。后者也识别原执行附件由负责人在同一 Run 另帖交付、委托和审核回件同时引用该原件的情形。两个版本均保留在 rollouts 下。

**历史数据回放。** 在腾讯侧按原下游完成时点截取同卡真实评论及终态 Run，在内存重放漏接判定，再带齐后续实际交接复核。两次输入分别为 [121 技术核验](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a267eb-b570-7a5a-bfa8-b82a6c45b998) 引用同一执行帖实物、[123 独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a2682f-65b6-79b0-be59-ae5a03c0f403) 自带附件。原点均能定位漏接，带齐回件后均无提醒。回放只验证信号判定，不替代现场核权和写前复查。未重开历史件，未调用任何录制、装配、业务审批或付费模型接口。

**覆盖边界。** 单个工作区只需一份有效操作者绑定。实时核任命、授权和原生可见性。静默文字没有可绑定原件、任命缺失或同一动作证据冲突时不主动派发。具名发件人和接续人退出检查仍依赖真实 Run 执行 Skill。系统级硬拦截和无条件重派都未启用。实际样本是补件触发原项目负责人，两个不同岗位之间的自然漏交恢复仍需新原件核证。

**最终读回。** 16:52:05 正式发行 `1406ff79a99e9379` 由原定时器再次核读仍开放的 CLOU-167，已过回件宽限。实查一张、无提醒、无异常，账本一笔且已确认。同一 Run 的 71 字节核验及明确回件已核。16:52:17 后由发起人回填清单并按原工作流关闭，关卡读回 done，仍为一个 Run、一条已消费规则。原三项目继续按新增事实接入。全量 tests 发现 463 项，458 项通过、5 项跳过。32 项新增信号及传输回归含并发、丢 ACK、换任、投递前停新、旧项回放和跨项目隔离，未另计入总数。
