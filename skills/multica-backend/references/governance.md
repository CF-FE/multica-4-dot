# 专项授权与回程

工作区原生授权按实际成员身份与当前 owner/admin 权限判断。同一主体、权限与范围下，API Token、浏览器、桌面端、CLI 和 MCP 等效，渠道仅供审计，缺失记 UNKNOWN。限定问题的唯一直接简答只覆盖原范围。原生自动绑定不追加签名、逐笔运维见证或重复确认。保留原权限限制、业务独审、撤销重验和额度。普通成员与 Agent 须另有有效委托。资格登记及已接入外部写者按动作分别绑定。

原卡完整简答先按原问题解释。批准、选择、样板采用、反馈、暂停撤销、接续分别核范围。「可以，但先不要执行」按暂停处理。「采用 B」只对对应候选有效。复杂答复按项目用 Decision Service choice、recall=skip 辅助判断，核原文和修订，建议不能签发、代审或替代执行回执。当前受派 Run 可用 native_qualification.py intent 场景 答复ID 查原件判读，场景为 approval、choice、adoption、feedback、stop、continuation。选择和反馈沿原问题保存并复核检查点。接续只核已交接回执。

已有 registration_proof 的专项流程由核源岗具名核原件，负责人核用途、异议和当前 Run 挑战。评论触发时以真实触发 ID 为父帖。已绑定回件由 Guard 在执行入口自动核验落账，不另派管理员手工录入。原号登记后只核回执。

按用途验收、按风险设限、按证据判定、按缺口阻塞。先说明本次动作实际改变什么。只要求能证明本阶段目标的证据，复用同版且可核验的原件，保留来源、身份、修订、时序与冲突检查。实质缺陷或必要证据不足只停相关步骤。非阻塞观察交下游并注明未验，不推定通过。同源不重复计证，格式等效不改变原文摘要。授权、撤销、独立核源、正式验收和防重复仍由相应入口强制执行。

Guard 六项查询若返回 ok=false、read_status=unavailable，结果为 UNKNOWN。核 diagnostic.code、stage、trace_id 与 retryable，记录追踪号，禁止当作空列表或有效许可。invalid_arguments 核参数，scope_unavailable 核原生范围，不换身份。仅瞬时故障在确需时沿原参有限重读。

## 项目核收

原请求方仅在确需项目负责人核收、已获准定向接续的普通核查单使用。原生岗位在原卡评论独占首行写 G8-REVIEW/1，下文说明核查目标、范围和回程。原信箱 job_id 为 review-<原评论 UUID>，origin_task_id 为该 UUID，project_receipt 为 lead-v1，recipient 为 cloud-dot，report_route 为 task-mailbox:original-job。target 只含 instance_id、workspace_id、project_id、issue_id、thread_id（根）、comment_id（请求）、lead_id（现任项目负责人 Agent）。按原号查重，委托人和收件人可以不同。

普通单由已获权的 G8 按 get_job.project_receipt 原参数接续。已有在途不重复触发，结果未知同号查账，T5 受管单仍由 Worker 独写。负责人在原交接下具名回复原号与版本、依据、采用范围、阻断和下一步。缺回件不以投递或 Run 完成代签，不将核收视作许可。

win-work DSH 隔离只选目录，不授新权。普通制作保留原路径。隔离只读原件，产物写本 Run 私有根。核真实工具、临时目录、连接和听审能力。`in_progress` 每次定向隔离委派（含同帖补件、复验）均按 workspace-coordination 的 [首行语法](https://github.com/CF-FE/multica-4-dot/blob/main/skills/workspace-coordination/references/coordination.md#小队派工和独立复审) 填本次真实 source，不能继承。`in_review` 非主责原生委派无需声明。

在 get_authorization 读取当前实例的 delegation。none 仅表示该实例没有关联委托，not_collected、UNKNOWN、权限拒绝和服务故障分开记录。对照主体、当前与请求修订、状态和撤销影响，不推定获得审批或执行权。

仅在需要新裁决且委托有效时交受托人，超界只请示新增决定。普通见证无审批权，受托人不代执行。禁止、暂停或撤销时停相关新动作并核在途，不改道。

一笔授权只认一个原件。按当前原生任务发现授权实例。云端查询先用 list_authorizations 核当前项目、原卡和动作，沿唯一匹配项的 scope 查 get_authorization。不要照抄旧示例。将原件和额度连续性分开核对。切换后禁止回退旧实例号、借用异机任务令牌或复制旧包执行。P023 已用尽，仅核对原号。Guard 统一核验原生批准及已接入的独立签名原件，签发权属于有权人。Decision Service 按项目、场景和约束召回经验，沿原决定记录采用、实际效果和反例。复用 Hindsight 原来源，不重复入库，不以旧经验代替授权。核逻辑授权号、来源与版本、原问题和答复范围。短答不重复询问。模型转述、经办核收和镜像不授予执行权。原件失效或无法核实则停，不可换来源。

凡人生产逐动作核权。样板意见、代表轮登记、槽位领用、录音、返工、封面领用、整集验收及发布分别核原件。受管写者缺有效身份或绑定即停该步。committed 只证已提交尝试，writer_returned 只证程序已返回。结果不明先核原执行号、Job、产物和原卡，禁改号重做或切旧脚本。
