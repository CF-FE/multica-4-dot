# Vultr 上的 T5 受管签收与对账

宿主为 `vps-herdr`。systemd 在启用后约 15 秒运行一次，之后每次结束 5 分钟后再运行。仅处理 `cloud-dot` 的 `t5-` 入箱事件，按受信项目目录选择观察、接管或收尾。部署文件清单见[从零部署手册](../../docs/deploy/t5-workspace-from-scratch.md)。启动器调用 `sweep.py` 调度，`projects.py` 按项目与原件决定能否写入，`managed.py` 提供核对网关认领、签收来源 Run 和信箱结果的共用函数。不要把候选发送程序、令牌或私聊内容装入该目录。

启动器以 root 调度，子进程分别降到原服务 UID、GID，清空附加组。常规收件、查版本与回报均沿同一受管 OAuth 和原信箱 MCP。Worker 不再加载数据库环境文件。审批读取原服务配置中的项目字段和原目录只读凭据的临时只读挂载。SQLite 主文件只读，审批目录允许原 UID 创建 WAL 辅助文件。网关按实际交接号读动作账和原始参数指纹。服务升级时复核 run.py 中的 venv、信箱发行目录、Backend Python 小版本和原凭据路径。

原请示、项目现任负责人、原父评论中的 job 和 request 引用、原范围、投递主体与签收共同约束匹配。无需逐单填 requests。无法确认的记录保留在 review，旧事实不回退。私账 /var/lib/t5-handoff/state.db 和游标在同一事务保存，进程间用同目录 lock 排他。每轮取一页新事件，未结、异常与新事件优先复查；已匹配项每天抽检一次，有新事件提前核对。单机锁只保护这份私账。matched 表示结果与原件匹配，负责人 Run 终态另查 Multica。原计划保留业务判断、亲见核证与例外处理。仅受管单由 Worker 独写，其他单不自动接管。

## 双服务 OAuth 和写入切换

Worker 只经两个原自有域名 MCP 使用独立 OAuth 注册，GitHub 主体与原 Dot 一致。由公子在 Mac 确认两次。登录时临时用 SSH 本地转发连接两端的 127.0.0.1:18472，回调路径 /callback。oauth.py 只监听回环，入口 /start。校验 state、PKCE S256 和固定资源。两个注册的凭据由 systemd-creds 在宿主加密保存于 /var/lib/t5-oauth，目录 0700。临近过期在原 token 入口刷新。主机密钥与密文在同机，不能防御主机 root 失陷。不得向聊天发送授权 URL、令牌或主机密钥。更换注册必须同步更新两端客户端绑定，旧注册先撤销。

两端按已验签的下游 OAuth client_id 区分写者，不能使用上游 GitHub 用户号代替。Backend 的 70-t5-writer.conf 用 LoadCredential 读取 /etc/multica-backend/t5-reply-fence.json。Task Mailbox 服务启动时读取 /etc/task-mailbox/t5-writer.json。前者仅放行指定主体、原父评论、目标与交接号，后者仅放行指定 job，其他客户端不能再写该交接或该结果。服务换版后用原连接核读，再用 Worker 连接核对 list_instances 的 t5_writer 与 whoami 的 t5_writer_job_id。任何一端缺失都不得切写。

## 项目接入

### 新增标准业务决定

现行工作区委托见下节 T5.6。下列 T5.5 分类限制仅约束原版 workspaces 规则，不适用于新 workspace_relays。

T5.5 沿用正式审批和原 G8 项目权限。Decision Service 主配置只指定 t5_relay_policy_file，由 root 在 /var/lib/t5-relay-policy/policy.json 维护明确登记和分类，目录 root:decision-service 0750，文件 0640。projects 以项目 UUID 为键，显式项含 t5_relay.enabled=true 和 t5_relay.instance_id。workspaces 缺省为空。仅在可信维护方已登记 formal 类别、具备该工作区原身份及双计划停写证据时，才可在对应工作区配置 enabled、instance_id、excluded_projects。明确拒绝、验证类、原试点、归档或缺 G8 权限不自动接管。当前宿主只有一个已验证的工作区，其他工作区不得复用此身份。

原经办在有 decision_service.dot_poll 运行依赖的环境中使用现有 DECISION_SERVICE_URL 和 DECISION_SERVICE_TOKEN，权限为该项目 approval_open 和 approval_read。CLI 从原卡取得工作区和项目，经 get_t5_enrollment 读回范围。旧 --enrollments 仅配合 --preview 校对冻结行。经办程序不持有核证凭据。

1. 在仓库根执行 `python3 -B -m t5_handoff.standard <原卡号> < 请求.json`。输入仅含稳定原项键 request_key、业务版本 version、对象 subject、拟请示动作 business_action 和范围 boundary。额度或限制写入 boundary。无需填写负责人、交接号、job 或配置服务。原卡必须属于该项目且仍可办理。
2. 经办人把返回的 parent_line 原样放入该卡唯一原请示评论，保留评论 ID。已有原件从下一步恢复。相同 request_key 不因换 Run 或重传而变化，实质变更重新冻结并另取原项键。勿把普通私聊、旧卡缺凭据或专用音频范围改写成标准请求。
3. `python3 -B -m t5_handoff.standard <原卡号> --parent <原请示评论UUID>` 从原生完整线程恢复 open_approval_request 和 submit_job 两套参数。项目原登记端可调用 `t5_handoff.host.register_standard`，传入原经办 Decision Service、信箱两个已授权调用器及 project、issue、thread、parent_id。该入口登记、核读并提交原 job，遇 ACK 不明只读原号。CLI 本身只读和组参。没有信箱提交权限时交原持权经办，不借用 G8 核证或 Worker 回报凭据。
4. 仅接收 t5-standard- 加稳定摘要、business.approval-relay、accepted、cloud-dot 的组合。父评论、登记和入箱时间都必须晚于切换时间，原入箱事件游标也必须越过边界。Worker 独立核原登记人、冻结行、现任、逐笔决定和签收 Run。只转达与签收，拒绝只反馈决定。业务执行仍走项目原入口。不满足条件或原件冲突时由 Dot 协调。

巡查中的 coverage 是已收事项的分布。尚无新件时，旧单全处于 observe 或 drain，摘要 mode 仍可为 observe。项目是否启用以原登记及两端授权为准。回退按下文 drain 操作收口，保留路由、原事件及已接管回执。明确交回前两条原计划不得恢复写入。

### 项目变化与升级

Vultr 的 run.py 每轮核对 Decision Service 生效凭据与主配置，复用同版 t5_policy.py。从 /var/lib/t5-handoff/cutovers.json 只读取切换证据、代次和旧试点摘要。原 projects.json 限迁移核对，禁止用它还原授权。

| 变化 | 处理 |
| --- | --- |
| 原卡新增普通进展、补件或更换 Run | 沿原卡核实在途和下一步。同一决定沿原号查询，评论不会自动改写冻结范围。动作、用途或边界实质改变时先核清旧单，另立新键、重新请示。 |
| 项目负责人换任 | 新件从 Multica 读现任。旧单与现任不符时只核原投递、签收及回报，交协调员处理，不转发旧授权。 |
| 项目新增、授权或路由调整 | 按上节核审批和 Backend 权限、巡查停写范围及切换边界。对已接管范围需要交还时先 drain。通过下文 cutover.py 在原锁中核清末页、切换和管理授权。核下一轮原号与云端摘要，勿重置历史游标或补发。 |
| Multica 或 Worker 升级 | 检查原投递仍能点名、原父评论下的单行静默签收可读且无派生 Run、真实业务普通交接仍能命中接手人。用原生 `comments/trigger-preview` 预览，再以自然回件验签收和回报各一次。预览不能代替 Agent 实卡。 |

新标准请示的签收模板见[交接契约](../../docs/v2-handoff-contract.md#t5-的签收兼容)。旧格式继续核收，原投递沿用已存正文。换版前核无已绑定但尚未投递的在途单，避免模板变化影响原指纹。回退前先排清新格式在途及历史重核兼容性，需撤回提示时保留静默解析能力，勿重发原单。

### 旧版迁移输入与历史试点（不作为新接入入口）

原 /etc/t5-handoff/cutover.json 只供旧单笔发行回退留档，通用发行不读取它。旧版迁移输入 /etc/t5-handoff/projects.json 由 root 独占，schema_version 为 2，projects 按项目 UUID 索引。每项目设置 workspace_id、instance_id、recipient、witness、approvers、mode、actions。动作键指向 endpoint（缺省 accepted，通知为 delivered，需成果为 result 并指定 reviewer_type、reviewer_id）。原登记角色默认现任项目负责人，额外经办人必须有 Decision Service 审批登记权限并在项目 registrars 中明确列出。按作用域核原生项目、现任负责人、原父评论和独立的 G8 目录，审批端使用原 approval_projects 和 github_oauth.confidential_clients 的 project_grants。无权、缺项、模糊、撤回或范围变化均不得下发。旧版静态 157、158 长期只读。

1. 在现有登记流程执行 `python -m t5_handoff.intake`，标准输入 JSON 含 project_id、request_id、action、version、scope 和可选 endpoint。返回稳定 job_id 与原请示 parent_line。由本项目经办人把该行原样放入原请示。已存在的请示必须复用原号和原父评论，缺少可信绑定时只查证，不补造授权。
2. 同一输入加 sender、issue_ref 和 target，target 包含 instance_id、workspace_id、project_id、issue_id、thread_id、parent_id、target_type、target_id。用返回的 open_approval_request 与 submit_job 参数分别走原授权登记和信箱入口。输入构造器不持凭据，不签发权限。原 G8 按项目读取、亲见明确答复后核证。
3. 项目先 observe。确认原写方停写，按原记录填写 cutover_ref 与 old_writer_stopped=true，原子切到 managed。普通已接入项目无需为每单配置服务或重启。每笔自动生成 /var/lib/t5-routing/bindings 下的路由，prepared 时两端均拒写。核对原 job、两端绑定回执、网关未结及原线程后原子放行。动态锁文件不得替换。登记目录由 root 管理，服务账号仅有遍历和读取 ACL。原项目没有通用授权的两间验证项目只允许各自试点例外。
4. 原线程具名接手按现有 audit-handoff-accepted 首行签收，或用明确签收说明加第二行唯一标记，详见[交接契约](../../docs/v2-handoff-contract.md)。result 类别由负责人在签收下交具名结果，指定验收人同层用 audit-handoff-result 加 JSON（handoff_id、action、version、result_comment_id、accepted=true）核准。其他结果格式只读待核。拒绝只反馈处置。完成后跟到原 job 单一结果，保留原事件号及摘要。

## 云端读取

在原 Task Mailbox 的 list_events 传 recipient=cloud-dot 和原游标，末页即使没有新事件也读 t5_reconciliation。status=current 时检查 mode、stages、attention、truncated、latest。latest 仅给出最近匹配单的 job_id、事件号、版本和摘要。attention 包含待核及未结项。无摘要、超过 12 分钟、未读完、落后、截断或异常时查原号，不能接管补发。不要凭摘要改变业务验收。此入口随原巡查读取，无额外通知和新定时任务。

## 检查和回退

在原机执行以下只读命令，检查实际发行、触发时间和日志中的 invocation、events、stages。仅看服务退出码不能判定业务匹配。

```sh
cd /opt/t5-handoff/current && sha256sum -c SHA256SUMS
systemctl list-timers t5-handoff-observe.timer
journalctl -u t5-handoff-observe.service -n 16 --no-pager
```

按项目停新时，在宿主应用目录执行下列命令。脚本使用原 Worker 单机锁，正在运行时会拒绝切换，等当轮结束核账后再操作。先将项目改为 drain，再把该项目的绑定逐项切为 drain。重复执行不会重复推进已切换的代次。逐项通过 get_t5_binding、get_job 比较世代、摘要和未决计数。故障恢复保留原件、原锁及旧写者限制。只有明确交回且在途已清时，才能将对应绑定从 drain 转到 returned。本次两个例外不向原巡查开放通用项目写权，验收后保留在 drain。

```sh
cd /opt/t5-handoff
PYTHONPATH=/opt/t5-handoff/current /usr/bin/python3 -B /opt/t5-handoff/current/drain.py "$PROJECT_ID"
```

完全只读时指定项目切到 observe，保留两端限制。停用整个 Worker 用 `systemctl disable --now t5-handoff-observe.timer`，让当轮进程结束并核已发生的操作，保留状态和历史，不动云端计划。恢复用 `systemctl enable --now t5-handoff-observe.timer`。再次发布时先停此计时器，核旧发行与 unit，校验新发行清单和 systemd-analyze verify，原子替换 current 和匹配的 unit，daemon-reload 后先单次启动查实账，再启用计时器。失败恢复上一份已验发行和 unit。本次早期未通过的发行不可作为可用回退版本。

原计划停新时由 G8 接收“停止 T5 新下发，保留回执核对”。候选程序的 --stop-new 仍可写信箱。切换写入前要有同一 Dot 的原工具授权、独立可信的动作绑定、原写者停写和在途清账原件，并接续已存在的交接号和事件号。

## 有界复查与不同负责人并发

常规计时器沿用每轮结束后 5 分钟。生产入口一次打开受管连接，按项目与服务隔离 MCP 会话，每轮最多两个并发处理槽。主线程持有进程锁、推进游标和保存单项进度。发生单项异常时保留该条旧事实，已完成的另一条可独立提交。快查排队时不占用工作线程；它使用单项持久计数 quick，额外检查至多两次，间隔依次为 30、60 秒，超过当轮 175 秒发起预算后不再新增检查。已在执行的调用有独立截止时间，整个服务由 systemd 的 TimeoutStartSec 约束。

只有待签收、原 Run 尚未结束或发布结果响应待核才进入快查。投递不明不在本轮再试；回报调用一经发出，剩余快查仅允许沿原 job 查原版本。写会话断开，显式核账使用独立只读会话，不再用失败的写会话。每日抽检、普通观察、待批准和空闲轮不产生快查。项目试点可用 pilot_jobs 映射限制为已批准的 job_id 和 payload SHA-256，未列入的项目事项不随之转写。已结试点不可因项目重新启用而解除旧保护。

运行日志中 t5_mcp_timing 按服务、工具、阶段及 job_sha256 识别调用。单笔耗时摘要 job_tag 取同一标签前 12 位，steps_ms 分别记录读取、批准及原生线程、网关核账和 Run 查询。工具耗时与单项耗时嵌套，不可相加。服务端入账时间核对原 get_result.created_at；没有请求关联的匿名慢请求不能分配给某一原件。使用 tests/compare_t5_sweep.py 复现双负责人慢单隔离时，通过 PYTHONPATH 指定对应发行及 mcp 目录，保留相同测试夹具，勿用生产卡施加延迟。

## T5.5 切换与回退

先确认原批次进程退出、审批无 processing、原 job 与网关无未决，查末页和两条巡查停写范围。首次迁移在 Worker lock 下用 enrollment.migrate 读取原 projects.json 和原 t5-reply-pilots.json，保留历史原号与切换时间和游标。只可在 cutovers.json 尚不存在时保存。单项目增量授权使用下列宿主入口。候选文件及回执须来自持权维护者，禁止从 job 构造。原策略哈希使用 observe.digest 对解析后的 JSON 计算。

```sh
cd /opt/t5-handoff/current
/usr/bin/python3 -IB cutover.py "$CANDIDATE" --previous-sha256 "$CURRENT_HASH" --receipt "$RECEIPT"
```

回执字段为 project_id、workspace_id、instance_id、ref、stopped_at（含时区）、work_stopped、rest_stopped、cleared、action、endpoint、recipient。只有已确认整个正式类别停写和完成核账的工作区回执才用星号项目。末页不完整、游标变化、存在未决、旧代未交还时停止。切换前及临界原件留原经办核查。不得后移游标来消除例外。撤权时省略 --receipt，候选明确禁用，禁止直接覆盖生效文件。发布在 routing.lock 下先使投影失效再换策略。Worker 下轮生成只读 authority.json，有效 720 秒，Backend 必须配置 MULTICA_MCP_T5_DYNAMIC_AUTHORITY=true，信箱在原结果事务锁内核标准件回报资格。主配置或 G8 变化同样须先经此入口撤下相关权限。原策略与动态文件的权限不可叠加。

暂停用当前发行 drain.py。交还前核对每笔双端绑定、在途、回执和交接证明，未经明确交还不得让旧写者恢复。完全撤权后保留原代记录，禁止改回 managed 跳过空窗。发行故障先停原 timer 并等本轮退出，保存原私账、原路由和原事件。可退至能解析同一状态且仍读取现行授权的兼容发行。如只剩静态旧版，保持停写和现行两端保护，先前向修复。不能通过恢复旧授权快照回退。恢复后核原定时轮与后一轮的 invocation、release、cursor、latest 和 exceptions。

部署时随 Worker 打包本次 Decision Service wheel 中逐字一致的 decision_service/t5_policy.py 到发行根。不要从仓库运行时跨目录导入。unit 必须保留原生只读凭据挂载，另把已加载的 config.json 只读绑定至 /run/t5-loaded-config，设置 T5_LOADED_CONFIG 指向该挂载。启动器只在 root 进程比较文件，不向子进程或日志输出完整配置。仅交互 shell 能读取 /run/credentials 并不能证明 systemd 内也能读。检查实际 timer 运行成功和云端同号后才能结束发布。

检查命令还应包括在 Worker 发行根执行 sha256sum -c SHA256SUMS，核对 unit 的 FragmentPath 与已安装内容，使用经办端 get_t5_enrollment 对比 authority.json 中该项目的投影，用受管身份只读 get_t5_binding 与 get_job 的同一 job_id、generation、mode、sha256，按原 get_result 重算摘要。原服务和 Worker 时钟不一致、投影到期或无法读回时保留原件，禁止补发。

## T5.6 工作区标准请示

新增项目无需预置 approval_projects、OAuth project_grants 或维护 Backend 项目表。工作区委托适用于任意用途的项目，项目本身不授予使用权。仅有当前实例和工作区的真实访问权、持有独立程序身份的现任项目经办、可核 G8 身份与批准人目录，才能办理标准件。当前受管转达目标为 Agent。缺经办身份、不可见、归档、非标准请求或撤权时保留原经办路径并交有权人核实。用户侧私有项目要求相关原生成员逐项可核。使用原生权限无法确认时停止相应写入。

### 首次启用

1. 确认审批端 t5_workspace、经办 get_t5_enrollment、Backend 与信箱按 active_jobs 限定写入的兼容版本均已启用。Worker 发行增加 t5_handoff/workspace.py，t5_policy.py 必须与当前审批服务安装包相同。保留原定时器、unit、SHA256SUMS、原路由锁、私账与旧代。读取原轮、末页以及所有未决。未经明确委托不写入新规则。
2. 在 root 受限目录保留原策略和私账切换元数据。原策略新增 workspace_relays，按工作区 UUID 设置 enabled、instance_id、delegation_id、delegated_by、eligible_after、witness_scope、witness_user_id、excluded_projects、relay_enabled、report_enabled。native 仅含本工作区已核准的 API 与 Web 来源、workspace_slug、token_file 引用、expected_user_id、approver_ids 和所需 private_http。严禁复制私聊核证凭据。原 projects 与旧 workspaces 规则保持不变。静态窄授权和拒绝优先，旧试点仅按原号，不触发新工作区权利。
3. 核对双计划实际停写回执，准备 project_id 为星号、scope 为 all-projects-v1 的切换凭据，填写对应工作区、实例、委托号、原动作、终点、收件人。plans.work 和 plans.rest 分别包含原 id、revision、at 和 stopped=true。完整末页、临界事项、网关、审批、Worker 私账均核清才写 cleared=true。单项目回执和原 formal 回执不可替用。执行上节 cutover.py，参数为原策略规范 SHA-256、新策略及本次回执。
4. 先保留切换时刻和末页游标，再按需读取入箱项目。生效时间取切换时间与已核业务资格下界中较晚者。首次发现不更新边界。原父评论、登记、入箱须严格晚于有效边界，原游标也须严格越界。轮内仅对已核 job 开启短时投影，结束移除；下一轮从原登记和原生权限重建。空增量仍处理未结和到期记录。原项目手工配置及项目分类操作均为零。
5. 经办正常入口仍是 python -B -m t5_handoff.standard，在原父评论保存唯一冻结行后以 --parent 恢复。经办查权只给出资格，接管归属以 Worker 切换证据为准。G8 使用专用连接 get_approval_connection 查询时带 workspace_id 和 project_id，逐笔核证后按原 request_id 读回。专用审批、其他项目职责及业务动作沿原入口。

### 停写和恢复

仅经 cutover.py 更新受管规则。工作区停新用原规则将 relay_enabled 改为 false，保留 report_enabled 时只回报已投递件。全撤权关闭 enabled 或移除工作区规则，原件与绑定保留。变更前重读原策略摘要，不以旧投影恢复。交还前核清两端、在途、原结果、临界窗口及交还原件。停用规则下再传同代回执，带 project_id 星号、workspace_id、delegation_id、generation、handover_ref、backend_confirmed、mailbox_confirmed、cleared。新启用必须使用新委托号和新停写凭据。未清事项只核原号。不得把旧试点改成 managed 或让旧巡查抢写。回退先在当前版本撤销新增工作区范围，验证原显式项目和旧单、保留当前数据与账本。旧发行不能识别已生效的撤权时禁止回切，保持停新并前向修复。
