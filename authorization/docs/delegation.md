# 受托审批与执行授权

先核已有许可，见证、逐件签认与实际执行各自核权。CLOU-121 代表轮已登记一次、余量为零，禁止重放。

## G8 项目级内部签认

腾讯 cloud-work 凡人项目的[委托原件 r1](http://10.207.56.3:3000/cloud-work/issues/CLOU-115#comment-01a28c5b-832a-7616-bf83-958faad34879)由 owner 账号按公子指示代录。[原卡交接](http://10.207.56.3:3000/cloud-work/issues/CLOU-115#comment-01a28c73-efa2-7768-b066-4822325edf59)列出逐件操作。父委托 dc1d9ef8-c924-4002-8bbc-3057a861c55d 持续至撤销，仅适用于 delivery.signoff。无其他项目、正式接受、录音、领用、加额、付费、部署、发布、转委托或扩权权限。每个项目须有独立主体标识、原件与映射。

1. 在进行中或审核中的原卡，对同版清单原始字节取 SHA-256 小写十六进制 H。清单列交付范围、必交文件及定位、各项摘要、保留项。独审原生 Run 留评，首行写 `INTERNAL-REVIEW/1 H pass` 或 `INTERNAL-REVIEW/1 H hold`，下一行写核验依据和结论。核实独立资格与实际材料，无证或未通过用 hold。
2. 独审 Run 完成后，当前项目负责人用另一个原生 Run 直接回复该评论，正文仅 `INTERNAL-SIGNOFF/1 H`。两者都可带独立 /note 前缀。须原始 r1 且两个 Run 完成。换版用新评和新请求，旧待签失效。退回后补证可同摘要重送，已通过或上送的同件禁止再签。
3. 专属 OAuth 调 `get_approval_connection(project_id)` 查 delegation。state=active 时核 source、identity_expires_at、pending 和 more。最多返回最早 20 项，办理后重查。server_tools 复用 tools/list 的当前身份过滤，不证明宿主已刷新。按 issue_id、review_id 和 request_id 复读原件及同版清单，review_pass 只是岗位声明，G8 仍须逐件判断。缺证 return，重大争议 escalate 并沿原路交公子，符合才 approve。用 `decide_delegation(request_id, revision=1, choice, reason)`，超时先按原号 `get_delegation_receipt(project_id, request_id)`。记录回执并交主责核收。失联、状态不明或工具不可见时停签，禁借见证代办。
4. 回执仅存 release_guard.internal_receipt，不能取票。正式 episode.accept 仍须实际执行端独立验权。批准人直接回复委托根帖暂停或撤销，核实后由管理员按父号更新状态和修订。账户撤访或源卡留痕断链须停签。不得删帖恢复。

### 运维

G8 身份按原委托首次生效时间（valid_from，北京时间）加三个日历年，固定截止。业务委托持续至撤销，身份到期即停签。无滚动、自动或周期人工续期。OAuth 登录令牌生命周期独立。原生受托成员仍须显式提供期限。

仅授权管理员在核实原件、独立主体、项目、连接和持续留痕并登记父项后，调用 `SELECT release_guard.register_g8_identity(父委托UUID);`。该入口按父项解析受托主体，省略截止时间由插入触发器计算。明确的更短上限可作为第二参数，越界、已过期、重复登记均拒绝。已登记只读回，不能改期限或复活停用身份。不得用未绑定的 OAuth 行代替本入口。

[凡人原位迁移回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-115#comment-01a28cd5-cc5d-72a8-bdc0-d5eaaddb5118) 已按 2026-12-19 11:55:04.972692 至 2029-12-19 11:55:04.972692（北京时间）核账。腾讯备份 /var/backups/g8-term.NT6zvopj。已演练事务回滚。异常先停受影响身份并核在途，保留撤销、原件及回执，不重建授权。

安装依赖 native_answer.sql、native_sources.sql、delegation.sql、delegation_read.sql 和 internal_signoff.sql。源卡首次登记在同一事务锁定原生评论后核当前原件、基线、工作区触发器指纹和父委托，专用 scope 为 mandate_source_ 加去连字符的原件 UUID。仅留痕，禁生成业务授权。项目成员行锁需非登录角色 release_guard_owner 的 project_member 三列读及 added_by 单列 UPDATE。入口只用行锁。数据库不可绕过原件直接设有效。

2026-12-19 腾讯备份 /var/backups/guard-signoff.wIunxCdn，Vultr 旧代码 /var/backups/ds-signoff.GEKFtf6G/original。回退先暂停父项并递增 revision，按原号核在途及回执，撤专属映射和 systemd 专用凭据挂载，再还原服务代码并复验原查询。保留账本、停令、历史回执及本轮撤权修正，不整库覆盖。腾讯验证基线 106 条、20 根、缺父 0，原卡交接后第 107 条增量留痕。隔离验证不替代真实签件。

## 原生成员受托审批

只有新的判断落入有效委托时才走受托审批。委托决定只在上级已核定的边界内生效。普通项目操作沿用原生权限，没有额外巡查或审批服务。决策建议、见证与执行许可分别记录。外发、治理规则调整、提权、超界及转委托不适用。

## 范围和身份

1. 有权人确认受托主体、范围和允许事项。授权管理员核原生批准人权属、原问题、原回复的 UUID、修订与摘要，在已有留痕的原卡登记父委托。仅有工作区成员身份不能建立委托。管理员核验仍是受信边界。
2. 仅在单独授权后，将经过核验的专用连接绑定到独立主体。jp-vps 上的 Decision Service 为机密客户端同时核 client_id、principal、caller_scope。每个主体使用独立凭据。腾讯 /etc/multica-guard/delegates.json 仅保存凭据 SHA-256 到受托主体标识的映射，受限挂载。delegate_identity 按真实原生成员、工作区、项目及到期时间核对。禁止将公子本人映射成受托人。默认无映射、无凭据、无有效委托。
3. scope_kind 为 issue、project 或 workspace。issue 也是批准原件所在卡。仅明确工作区委托才允许 project 为空。实际业务对象仍核所属、身份和可见性。项目只继承规则，连接不自动取得新项目成员权限。父级按允许动作及用途收窄，可显式 by_action 或指定资源。子项的实际执行号由写者从项目、动作、业务原号、对象和版本确定。
4. 明确限次时 use_limit 是共用次数，短票临时占用，消费后计入已用。明确不计次须 unmetered，明确持续须 until_revoked。缺项不推定无限。连接有效期、父委托期限、子许可期限与一次短票分开检查。不做资金核算。当前已接写者的签名范围、独审和具体执行限制继续生效。不能将父级宽范围直接当作下游业务许可。

## 接口与对账

管理员只为符合条件的新请求登记冻结子项，绑定 delegation_id 和 instance_id。首版仅支持原有 external_effect 的 L2 签名范围与独审契约。登记表与真实业务审批均不向普通连接开放。未实现从自由文本自动登记，未接入的写者仍需单独治理。

专用工具 decide_delegation 转交 Guard 的 POST /v2/authorization/delegation。请求只收 request_id、revision、choice 和 reason，理由为 1 至 512 个可打印字符，不写票据和敏感原文。决定为 approve、reject、return 或 escalate。返回请求号、修订及决定状态。相同请求和内容重放只读回原决定。冲突或失联时先核原请求，不换号、不重做业务。补证或修订要重新冻结，先处置原号在途。

审批、签票、消费都要核有效身份、原件、冻结版本、权限、异议及各阶段所需证据。事务内锁定父项，核所有子请求已用与未过期占用。消费同时登记执行意图，写者返回单独确认，未知结果冻结对账。外部动作仍有消费后到真正写入间的时间窗口，不能保证外部系统恰好执行一次。

## 停用与恢复

先将父项 paused 或 revoked 并使 revision 递增，再回收连接凭据。离岗时同步停用 delegate_identity，不能仅删除令牌。已撤销的父项不得复活，旧修订的未执行请求和短票拒绝使用。需缩权时暂停、核在途和已用量，保留同一父项，子项只能收窄。改变父项条款须经单独核准、冻结与迁移，不自动重置次数。

首次安装随 provision.sh 部署。已完成通用实例切换的旧库只执行一次 install-delegation.sh。升级复验 test_delegation.sh 与 check-effects.sh，使用隔离 PG_IMAGE。核 bind 对票据触发器身份和启用状态的检查以及看板按当前查看人过滤。回退先停受影响写入，保留账本和审计，不能退回没有委托强制检查的写者。

## 原连接读回

在获准原卡调用 list_authorizations，唯一匹配后用其 scope 查询 get_authorization。返回的 delegation 只回答该执行授权实例关联的受托审批。沿用原连接的项目、卡片、查看人、通道 ACL 和主库可见性检查，不增加审批能力。未关联到该实例的父委托不在查询内，不能用该结果推断其他项目。

| state 或结果 | 经办处理 |
| --- | --- |
| recorded | 核 principal、delegate、approver、scope_kind、request_id、revision 与 request_revision。区分决定和当前父项状态。stop_and_reconcile 停新并核在途，writer_recheck_required 仍须执行端重验 |
| none | 该实例无关联请求及委托绑定 |
| not_collected | 本次上游没有提供委托字段 |
| UNKNOWN | 关联不完整或无法核证，暂停依赖此许可的步骤 |
| scope_unavailable、超时或不可用 | 分别核可见性和服务状态，不能解释为没有委托 |

不返回委托理由正文、原始凭据、关联项目总数或共用剩余次数。升级后执行隔离 test_delegation.sh，覆盖旧通道不可读、撤权、撤销、空结果与共用次数隔离。仅开通读取不能激活受托审批。
