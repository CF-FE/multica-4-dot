# Vultr 上的 T5 受管签收与对账

宿主为 `vps-herdr`。systemd 在启用后约 15 秒运行一次，之后每次结束 5 分钟后再运行。仅处理 `cloud-dot` 的 `t5-` 入箱事件，按受信项目目录选择观察、接管或收尾。受管发行包括 run.py、oauth.py、transport.py、两份 unit、t5_handoff 下的 observe.py、mail_read.py、approval_read.py、gateway_read.py、managed.py 及 SHA256SUMS。不要把候选发送程序、令牌或私聊内容装入该目录。

启动器以 root 调度，子进程分别降到原服务 UID、GID，清空附加组。常规收件、查版本与回报均沿同一受管 OAuth 和原信箱 MCP。Worker 不再加载数据库环境文件。审批读取原服务配置中的项目字段和原目录只读凭据的临时只读挂载。SQLite 主文件只读，审批目录允许原 UID 创建 WAL 辅助文件。网关按实际交接号读动作账和原始参数指纹。服务升级时复核 run.py 中的 venv、信箱发行目录、Backend Python 小版本和原凭据路径。

原请示、项目现任负责人、原父评论中的 job 和 request 引用、原范围、投递主体与签收共同约束匹配。无需逐单填 requests。无法确认的记录保留在 review，旧事实不回退。私账 /var/lib/t5-handoff/state.db 和游标在同一事务保存，进程间用同目录 lock 排他。每轮取一页新事件，未结、异常与新事件优先复查；已匹配项每天抽检一次，有新事件提前核对。单机锁只保护这份私账。matched 表示结果与原件匹配，负责人 Run 终态另查 Multica。原计划保留业务判断、亲见核证与例外处理。仅受管单由 Worker 独写，其他单不自动接管。

## 双服务 OAuth 和写入切换

Worker 只经两个原自有域名 MCP 使用独立 OAuth 注册，GitHub 主体与原 Dot 一致。由公子在 Mac 确认两次。登录时临时用 SSH 本地转发连接两端的 127.0.0.1:18472，回调路径 /callback。oauth.py 只监听回环，入口 /start。校验 state、PKCE S256 和固定资源。两个注册的凭据由 systemd-creds 在宿主加密保存于 /var/lib/t5-oauth，目录 0700。临近过期在原 token 入口刷新。主机密钥与密文在同机，不能防御主机 root 失陷。不得向聊天发送授权 URL、令牌或主机密钥。更换注册必须同步更新两端客户端绑定，旧注册先撤销。

两端按已验签的下游 OAuth client_id 区分写者，不能使用上游 GitHub 用户号代替。Backend 的 70-t5-writer.conf 用 LoadCredential 读取 /etc/multica-backend/t5-reply-fence.json。Task Mailbox 服务启动时读取 /etc/task-mailbox/t5-writer.json。前者仅放行指定主体、原父评论、目标与交接号，后者仅放行指定 job，其他客户端不能再写该交接或该结果。服务换版后用原连接核读，再用 Worker 连接核对 list_instances 的 t5_writer 与 whoami 的 t5_writer_job_id。任何一端缺失都不得切写。

## 项目接入

### 新增标准业务决定

已登记项目只在正式审批、G8 核证、原卡读写及当前负责人均可核时启用。以项目 UUID 查询原目录，不能选第一项或凭负责人相同继承授权。带 pilot_request 或 pilot_requests 的项目不得转为标准接管。仅在两条原巡查确认停写且核清原在途后，在同一 Worker 锁内配置 standard.after_utc 和 standard.after_cursor，设置 mode=managed。时间取两条均停写的较晚时点，游标取已核无临界单的信箱末页。若中间有新增单，先按原号逐笔核清，不能用新末页跳过。project 的 issue_base_url 来自原审批目录。历史 pilot_jobs 保持只读，不再追加标准单 ID。

项目侧使用原卡和现任经办身份。项目接入时将正式登记中可公开给该经办方的 project_id、workspace_id、instance_id、issue_base_url、recipient、approvers、standard 和标准 actions 投影到受限的本地 JSON，按项目 UUID 索引。它只供构造参数，授权始终由服务原件决定。当前 Mac 检出默认读取被忽略的 docs/v2/t5-standard-enrollments.json，可用 --enrollments 指定所在工作区的一份投影。

1. 在仓库根执行 `python3 -B -m t5_handoff.standard <原卡号> < 请求.json`。输入仅含稳定原项键 request_key、业务版本 version、对象 subject、拟请示动作 business_action 和范围 boundary。额度或限制写入 boundary。无需填写负责人、交接号、job 或配置服务。原卡必须属于该项目且仍可办理。
2. 经办人把返回的 parent_line 原样放入该卡唯一原请示评论，保留评论 ID。已有原件从下一步恢复。相同 request_key 不因换 Run 或重传而变化，实质变更重新冻结并另取原项键。勿把普通私聊、旧卡缺凭据或专用音频范围改写成标准请求。
3. `python3 -B -m t5_handoff.standard <原卡号> --parent <原请示评论UUID>` 从原生完整线程恢复 open_approval_request 和 submit_job 两套参数。项目原登记端可调用 `t5_handoff.host.register_standard`，传入原经办 Decision Service、信箱两个已授权调用器及 enrollment、project、issue、thread、parent_id。该入口登记、核读并提交原 job，遇 ACK 不明只读原号。CLI 本身只读和组参。没有信箱提交权限时交原持权经办，不借用 G8 核证或 Worker 回报凭据。
4. 仅接收 t5-standard- 加稳定摘要、business.approval-relay、accepted、cloud-dot 的组合。父评论、登记和入箱时间都必须晚于切换时间，原入箱事件游标也必须越过边界。Worker 独立核原登记人、冻结行、现任、逐笔决定和签收 Run。只转达与签收，拒绝只反馈决定。业务执行仍走项目原入口。不满足条件或原件冲突时由 Dot 协调。

巡查中的 coverage 是已收事项的分布。尚无新件时，旧单全处于 observe 或 drain，摘要 mode 仍可为 observe。项目是否启用以原登记及两端授权为准。回退按下文 drain 操作收口，保留路由、原事件及已接管回执。明确交回前两条原计划不得恢复写入。

### 通用协议和旧试点

原 /etc/t5-handoff/cutover.json 只供旧单笔发行回退留档，通用发行不读取它。当前 /etc/t5-handoff/projects.json 由 root 独占，schema_version 为 2，projects 按项目 UUID 索引。每项目设置 workspace_id、instance_id、recipient、witness、approvers、mode、actions。动作键指向 endpoint（缺省 accepted，通知为 delivered，需成果为 result 并指定 reviewer_type、reviewer_id）。原登记角色默认现任项目负责人，额外经办人必须有 Decision Service 审批登记权限并在项目 registrars 中明确列出。按作用域核原生项目、现任负责人、原父评论和独立的 G8 目录，审批端使用原 approval_projects 和 github_oauth.confidential_clients 的 project_grants。无权、缺项、模糊、撤回或范围变化均不得下发。旧版静态 157、158 长期只读。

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
PYTHONPATH=/opt/t5-handoff/current /usr/bin/python3 -B /opt/t5-handoff/drain.py "$PROJECT_ID"
```

完全只读时指定项目切到 observe，保留两端限制。停用整个 Worker 用 `systemctl disable --now t5-handoff-observe.timer`，让当轮进程结束并核已发生的操作，保留状态和历史，不动云端计划。恢复用 `systemctl enable --now t5-handoff-observe.timer`。再次发布时先停此计时器，核旧发行与 unit，校验新发行清单和 systemd-analyze verify，原子替换 current 和匹配的 unit，daemon-reload 后先单次启动查实账，再启用计时器。失败恢复上一份已验发行和 unit。本次早期未通过的发行不可作为可用回退版本。

原计划停新时由 G8 接收“停止 T5 新下发，保留回执核对”。候选程序的 --stop-new 仍可写信箱。切换写入前要有同一 Dot 的原工具授权、独立可信的动作绑定、原写者停写和在途清账原件，并接续已存在的交接号和事件号。

## 有界复查与不同负责人并发

常规计时器沿用每轮结束后 5 分钟。生产入口一次打开受管连接，按项目与服务隔离 MCP 会话，每轮最多两个并发处理槽。主线程持有进程锁、推进游标和保存单项进度。发生单项异常时保留该条旧事实，已完成的另一条可独立提交。快查排队时不占用工作线程；它使用单项持久计数 quick，额外检查至多两次，间隔依次为 30、60 秒，超过当轮 175 秒发起预算后不再新增检查。已在执行的调用有独立截止时间，整个服务由 systemd 的 TimeoutStartSec 约束。

只有待签收、原 Run 尚未结束或发布结果响应待核才进入快查。投递不明不在本轮再试；回报调用一经发出，剩余快查仅允许沿原 job 查原版本。写会话断开，显式核账使用独立只读会话，不再用失败的写会话。每日抽检、普通观察、待批准和空闲轮不产生快查。项目试点可用 pilot_jobs 映射限制为已批准的 job_id 和 payload SHA-256，未列入的项目事项不随之转写。已结试点不可因项目重新启用而解除旧保护。

运行日志中 t5_mcp_timing 按服务、工具、阶段及 job_sha256 识别调用。单笔耗时摘要 job_tag 取同一标签前 12 位，steps_ms 分别记录读取、批准及原生线程、网关核账和 Run 查询。工具耗时与单项耗时嵌套，不可相加。服务端入账时间核对原 get_result.created_at；没有请求关联的匿名慢请求不能分配给某一原件。使用 tests/compare_t5_sweep.py 复现双负责人慢单隔离时，通过 PYTHONPATH 指定对应发行及 mcp 目录，保留相同测试夹具，勿用生产卡施加延迟。
