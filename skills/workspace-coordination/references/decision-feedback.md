# 决策请求与反馈

在普通 Decision Service 连接上按对象查询。v1 求值用原调用身份及 decision_id 或 request_id 二选一调用 `get_decision`。v2 选择和采用用项目与登记号查 `get_v2_registration`。历史结果与反例用 `list_v2_decision_outcomes` 按项目、精确 scene_id 和 sample_kind 翻页，保持筛选不变，next_cursor 为空才到末页。沿 reference.revision 用 `get_v2_decision_outcome` 的 observation_revision 核具体观察，区别于登记 revision。只复用 current 与 eligible_for_reuse 均成立且适用条件吻合的原件。保留 not_met 反例。not_found 先核对象、身份、项目和修订，不换号试写。

Decision Service 的 `get_v2_guard_reference` 用 project_id 和原批准评论 UUID（source_id）核 observed_at、sequence 及脱敏回执。观察时间、查询时间和同步完成时间分开。镜像不授执行权，实时诊断及按执行号对账仍查 Guard。

## 先找本次检查点的入口

新工作先核实际项目及业务场景、原卡与单元，并读项目发布规则和宿主绑定。有效 v2 场景只从原项目入口建立登记，在原登记上记录采用和结果，按原审计与交接回原卡。若登记入口确需 v1 有限判断，只沿该登记的冻结请求和决定 ID 读回。现有已登记的 v1 反馈欠项仍沿原 `decision_id`、`event_id`、修订和宿主检查点恢复。明确返回 `route=legacy` 或已核实该场景未启用 v2 时，由原业务负责人沿现行入口判断、执行和回证一次。入口权限、读回超时或激活状态未知时沿已有标识核实，能独立进行的工作照常推进。[切换与恢复约定](https://github.com/CF-FE/decision-service/blob/main/docs/v2/migration-and-cutover.md)

## 决策回收与补报

执行人、复审人与接收人都可沿原卡报未回收的事项、新证据和独立观察，附原件、实际观察人和范围。复述同一事实时引用原回件。现任工作区协调员沿原登记和原卡核对欠项，将补报和后续动作交具名有权对口，并跟到接手。

由原登记或事件的有权身份沿原项目、登记或决定、事件 ID 和修订回填。送达未知先读回，需要补传时沿同号、同修订和同内容重传。证据冲突先核原件；有实质变化时由有权原来源提交下一完整修订，保留各独立核验的原始出处。回收按唯一事件和修订对账。原卡触发按同一目标版本和待办动作对账，沿用已有接续与在途 Run。

## 找回决定与召回经验

查已有推荐、采用或结果反馈，用决策 MCP 的 `get_decision`，凭 `decision_id` 或同一受信作用域的原 `request_id` 读回。实际执行和验收以反馈引用的原卡、Run 或产物为准。

新请求需要历史经验时，决策服务按 `recall: auto` 从 Hindsight 检索。省略 `bank_ids` 时只查配置的项目默认 bank，无映射则返回 `no_default_banks`；显式选库须在调用身份的可读范围内。原卡证据或已取回的经验足够时用 `recall: skip`，避免重复检索。[决策服务合同](https://github.com/CF-FE/decision-service/blob/main/docs/api-contract.md)

## 请求校验与接管

沿原卡保存稳定 `request_id` 并冻结项目、问题、输入摘要及候选 ID 与参数。按原 ID 读回 `complete`、`suggested`，核对所选 ID、参数、输入和候选摘要及现行授权。明确拒权时，有业务决定权且证据充分者记录人工选择；缺业务许可找具名有权人。提交超时或仍在处理，沿原请求只读对账。确须先行时，有权人在原检查点登记接管人和唯一采用路线，按同一业务动作标识查原回执与在途，确认未发才发一次。迟到建议仅补记录。同题复用原决定，只有新证据改变候选或选择依据才重选。实际执行方沿原卡记录推荐、实际选择和理由，按实际动作与结果分别回填 `application`、`result`。调用身份隔离时由有权的原调用方依执行证据回填；未知沿原决定、原事件与修订对账。

## 任命与授权

G8 可比较方案、给出推荐和查阅获准的既有决策记录。项目正式决策、资源分配、放行及 Decision MCP 的业务调用归有权岗位。角色只使用当前授权的 v1 有限判断、项目及 bank 范围。腾讯 `cloud-work` 的 v2 自动登记另核项目是否纳入策略、原生 Agent 任命及已绑定的独立服务身份，实际 `register` 由服务查任命后派生。客户端身份、项目及 bank 权限、业务许可和场景激活分别读回。任命、换任或撤销时核配置和实际权限，新 Run 再核入口。协调员、负责人及知识管理员的 prompt 同步各自的解阻与案例职责。

## 回填一次实际选择

若另一身份需要执行并直接回填，先沿原卡交候选和依据，由获准执行方以自己的身份请求决定。决定已取得时，接手者沿原卡返还执行证据，由原调用方按原决定回填。回报发起者时附 `decision_id`、实际选项及原件。

以原任务和已执行的工作单元为准。调用 `record_decision_feedback` 前从原记录取稳定的 Project、Issue、工作单元、Run 引用和发生时间。

| 部分 | v1 字段与含义 |
|---|---|
| 两类反馈的外壳 | `schema_version=1`、原 `project_id`、`event_id`、正整数 `revision`、`kind`、`decision_ids`、`subject_ref`、带时区的 `observed_at`、`execution_state`、`coverage_observation`、`payload`。已取得的 `execution_ref` 形如 `{"source":"multica","ids":{"run_id":"<实际 UUID>"}}`。 |
| 覆盖范围 | `coverage_observation` 含 `scope_ref`、`observed_at`、`scope_complete` 和 `units`。每项记录 `unit_id`、`state`（`pending`、`ended` 或 `unknown`）、`expects_result` 及可得的 `execution_ref`。只知道当前工作单元就用局部范围。 |
| 结果与覆盖怎样关联 | 首次回填就固定 `subject_ref.unit_id`、`unit_id_source`（原生单元用 `native`，自行定义的可追溯单元用 `adapter`）。同一单元在 `coverage_observation.units[].unit_id` 使用相同值，所有 `execution_ref` 指向相容的原执行。只有 observed unit ID 而缺少结果主体的 unit ID 时，服务可以收存结果，但会将该观察单元计为缺失。 |
| 采用动作 | `kind=application` 的 payload 使用 `application_status`、`recommended_candidate_id`、`effective_candidate_id`、`reason_codes`、`evidence_refs`。后两项为数组。 |
| 执行结果 | `kind=result` 的 payload 使用 `execution_status`、`quality_status`、`result_refs`、`evidence_refs`。后两项为数组。只有观察到该单元结束才填 `execution_state=ended` 和明确终态。等待独立验收时填 `quality_status=pending`。 |

两类事件各用一个固定 ID。关联原生工作单元；必要时给可追溯的子单元使用稳定的适配器引用，并注明来源。返回 `received=true` 后按原决策读回反馈。原任务验收结论晚到时，沿同一结果事件提交完整的下一修订。协议拒绝格式时先核已经回收的事件，再纠正请求。状态变更已发生时仅重试反馈。[v1 合同、字段与 JSON 示例](https://github.com/CF-FE/decision-service/blob/0955a0870a607b74e134098a3be6458a9069f9a6/docs/api-contract.md#字面字段与最小样例)

单元由进行中转为结束时，用各自真实的观察时间。相同时间戳下同时报告 `pending` 和 `ended` 会被汇总为 `unknown`。有了更晚的实际核验，例如发起端验收，再沿原事件提交完整下一修订，保留原主体及业务执行引用。

回读 `get_decision` 时同时查有效反馈明细和 `coverage`。对只跟踪一个已结束且应回传结果的样本，核对 `result.expected_ended=1`、`result.received=1`、`missing=0`、`unknown=0`。历史事件已缺失主体单元键时，后续修订无法更改该键；在原卡记录这笔汇总差异，后续样本从首次反馈使用正确字段。
