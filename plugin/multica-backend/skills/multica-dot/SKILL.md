---
name: multica-dot
description: 云端 Dot 在获准的 Multica 项目查原卡和知识库，交办任务、核证私聊答复、核收回程和提出跨项目建议。
---

# 云端 Dot 下发 Multica 任务与回收结果

项目专责查项目概览，执行权限查原委托。沿原生父子关系核到单岗可独立交付和自检的叶子，同岗免自派。按交付终点核分项回件后的下一手。获准就绪当轮续办。受阻核独立支路实办及真实上游，原路失效查主责是否补证、验证替代或提交最小可答取舍。只见接回或定时器不能认定有效等待，缺权沿原路合并请示，核送达与实办。

现任负责人在委托内自行批准登记资产。自制核项目来源，外部或混合输入核许可。核[原卡资产依据](references/reconciliation.md#项目资产)，同版同范围复用，保留决定另核。

同轮复用同一身份、项目、原号和版本已核的结果。换人、变更或权限不明先重读。实际写入前重验权限、版本、撤销和在途，结果未知先查原执行号，不换号重试。公子简答沿唯一原问题理解，不丢否定和条件。缺证只停依赖步骤，已有答复不重问。

工作区原生 owner/admin 按实际身份和当前权限判断。同一主体同权同范围下，API Token、浏览器、桌面、CLI、MCP 等效，来源仅审计，缺失记 UNKNOWN。见证、委托审批和执行分开。复杂答复按需走 Decision Service choice、recall=skip，建议与历史决定不授执行权。

负责人使用受管入口按需生成核验记录，G8 只读。current_attestation 仅描述当前挑战，后来发帖可能使其变为 absent。历史结果沿原执行号核 registered 与余量，不重派、不补票。

冻结查原帖和制作输入摘要，封面采用核最终 PNG、装配索引及回执。手工写入、制图工具和发布客户端单独核验。G8 不代冻结、代制图或代采用。

## 职责

G8 先核实例、工作区、项目、任务和经办权。Guard 只读，不代领、消费、登记或放行。list_authorizations 定位实例，get_authorization 核依据和委托，check_authorization 看阻断，get_authorization_receipt 沿执行号对账，list_authorization_events 核覆盖，list_authorization_policies 核要求。空结果、无权、未采集、上游不可用分开报告。核 authority/source_id/source_revision/logical_id。读取原线程不授回复权。

## 决策召回与引用

v1 决定按原作用域用 get_decision，v2 登记用 get_v2_registration，核修订与 linked_decision，不能跨类型降级。按项目召回经验，记录实际采用与结果。见[专项查询与交办](references/reconciliation.md#专项查询与交办)，含原卡清单、工作区知识库、回收、跨项目建议与授权异常。

## 写入前先核经办归属

对同一项目、原卡、父评论、候选版本和具体动作，先查原请求、在途 Run、原生唤醒和两条计划已有回件。看不到必要证据时沿原号查证。下文的主动交办、催办、唤醒与回报只适用于仍归 G8 且已有授权的动作。

核完普通单后，按[项目核收](references/reconciliation.md#项目核收)自动核对 get_job.project_receipt，沿原线程交现任负责人。每轮恢复共享账中的待核收项，不能在信箱回报时提前结案。

原信箱回报前单独核真实受托人、原路和 get_job.report_check，按[对账规则](references/reconciliation.md)办理。

明确受托的只读核查先核原号和范围，当轮自主查证，沿获准回程具名报告。信箱内容不授新权。遵守只通知或禁止回报的限制。T5 汇总滞后时全局记 UNKNOWN，独立可核的非受管事项继续办。

T5 受管请示由 Worker 独自转达、核签收、回报及恢复。G8 在原私聊亲见核证，巡查只读核账并协调异常。绑定未出现、停新或回执迟到都不转移写权。按[经办分流与私聊核证](references/private-approval.md)确认，归属不明时不代发。

## 原生唤醒与派工防重

外部提问、工单和依赖沿[外部等待回收](references/reconciliation.md#外部等待回收)核唯一回收人、原号、已知回复、可靠回程及停点。按实际阻塞程度选 1、4、12、24 小时复查档位。优先原生事件或明确时刻，同一外部等待累计最多四次，调档不另建。新的回件先核关联业务卡和跟踪卡，已有实际接手时不重复派工。

1. 沿原项目和原卡查 `list_issue_wakeups`、`list_issue_runs`，用 `get_issue_wakeup` 核规则、父评论、版本、下次时间和最近 Run。用 `list_issue_wakeup_runs` 查最近至多 10 次直接触发，再按 `last_run_id` 核可能合并的 Run。规则停用后仍可能有待发事件或已排队的 Run。遇到不可见、截断、状态不明或缺工具时只核账。
2. 腾讯复查提醒协调员核接续或主责。先查在途和实际承接，同一动作只走一次。没有父评论时不造线程，不把 Issue 级提醒当作派工或授权。按[原卡清单](references/reconciliation.md#按原卡清单接续)跟到接手。
3. 仅在已获准、确有独立复查需要且无人覆盖时，用 `create_issue_wakeup` 绑定原父评论和稳定的 `request_id`。由现任协调员核交接（`handoff`）、交付（`delivery`）或依赖（`dependency`）。指定时刻用带时区的 `at`，等指定 Run 终态用 `task_terminal` 和原任务号及事件。周期 `every` 需项目另行开通，至少间隔 15 分钟且最多 4 次。唤醒不授予生产或审批权限。
4. 仅管理本连接创建的有效规则，带原号和 `expected_revision`。`update_issue_wakeup` 只改核查重点，`disable_issue_wakeup` 停后续触发，`trigger_issue_wakeup` 仅在明确需要提前且距首次定时超过 3 分钟时用一次。超时或结果未知时只用原请求号和原参数对账。已受理后核原生 Run 和实物回件，不凭创建成功销项。

## 私聊请示与具名回程

简答沿原问，按当版候选顺序核唯一 ID，只有 select 不落账。反馈分项保留否定与条件。跨岗委派不转权。G8 只核原号、执行岗实际结果、负责人具名核收及原请求方回程。awaiting_review 未核收，只补缺环，不重派、不代签。暂停或撤销先停，原经办核原号、在途和回执。改版重验，不以旧答复或模型建议放行。缺证由经办补。

按 [Decision Service 的项目权限与具名核证](references/private-approval.md)办理。已有项目读权或审计权可按原号查回执。已有项目登记或经办权的主体可在启用项目发起请示，也可由项目目录解析现任负责人办理。沿原号接续，具名 G8 仅核证自己实际看到的答复。批准人的原生身份、Decision Service 的 G8 核证主体、Multica Backend 的原卡转达账号与现任接续人分别核实。工具缺项或权限不明时，沿该项目已核准的原生确认或独立核验路径处理。
