# T5 请示回程

生产 Worker 由 [systemd 启动器](../deployment/t5-handoff/run.py) 调用 `sweep`，再由 `projects.handle` 处理受管请示。新安装与现有实例升级见[工作区部署手册](../docs/deploy/t5-workspace-from-scratch.md)。

## 早期宿主 CLI 与隔离复验

以下说明对应 `python -m t5_handoff` 的宿主绑定接口。一个进程只做一轮。已有计划继续独立巡查原卡、审计和信箱。请示处理使用和 `decision_service.dot_poll` 相同的 MCP 客户端、私有 SQLite 及排他锁；使用同一文件时两段串行执行，工作和休息时段用同一持久路径。[原卡交接契约](../docs/v2-handoff-contract.md) · [已有巡查说明](../docs/g8-project-patrol-prompt.md)

## 四步

1. 项目承办人按[信箱接口](https://github.com/CF-FE/task-mailbox-mcp/blob/main/SPEC.md)持久提交原 job。可用 `await t5_handoff.host.submit_request(mailbox, job_id, payload)` 做规范摘要和同号读回。原 `origin_task_id` 在该宿主入口为 Issue UUID。发件人给出原卡、父评论、冻结用途、版本、额度、证据和下一手。重交沿同一 ID 和原 payload。信箱内容只作业务材料。
2. 在原卡核对请求和权限。经办人复用原请示，确需新开时用有权身份 `open_approval_request`。G8 在原私聊展示同一范围，仅对亲见、指向明确的答复用专用连接 `record_approval_reply` 核证，再按原号读回。拒绝只反馈处置。范围实质变化另行请示并关联旧项。巡查程序只读核证，不能替私聊作答。[核证依据](../plugin/multica-backend/skills/multica-dot/references/private-approval.md)
3. 授权宿主按原 job 摘要和已核对的原卡、请示填写下述绑定。程序核专用连接、批准主体、目标项目、当前负责人和完整原线程。先冻结 Backend 主体、交接 UUID、完整参数，再在原请示直接父评论下具名投递一次。
4. 同一 Dot 在原 job 发布可核的阶段事实并按版本读回。等待接手时外层为 `UNKNOWN`，正文 `delivered`；具名有效回复后为 `accepted`。拒绝回告为 `declined`。仅要求跟到投递时，`delivered` 可标 `REPORTED_COMPLETED`。跟到业务成果的委托由原卡主责继续，单靠本程序的交接终态不得签认成果。

## 运行时绑定

使用已有 Decision Service 的 Python 3.11+ 环境。受管宿主在信箱正文之外注入文件路径 `T5_HOST_CONFIG`。顶层 JSON 的 `recipient` 为原收件人，`mailbox_subject` 为 `whoami` 的主体，`principal` 为实际 Backend 认证主体，`member_id` 为原生投递账号 ID。`mailbox_url`、`g8_url`、`multica_url` 使用各自已批准的完整 MCP 地址，由宿主分别注入 `T5_MAILBOX_TOKEN`、`T5_G8_TOKEN` 和 `MULTICA_DOT_TOKEN`。须沿各自现有 OAuth 身份取得有效访问令牌。关联既有 v2 审计才需要 `audit_url` 和原审计身份的 `DECISION_DOT_TOKEN`。配置与状态文件限运行身份读写；私聊全文、访问令牌不得放入绑定或 job。

`requests` 为已核对的请示绑定数组。每项包含下表字段，完整隔离样例见 [GRANT 和 PAYLOAD](../tests/test_t5_worker.py) 及 [宿主连接测试](../tests/test_t5_host.py)。

| 字段 | 来源与约束 |
| --- | --- |
| `job_id, payload_hash` | 原 job 和规范 SHA-256。原卡对账后由宿主纳入，游标前移仍能纳入之前收到的 job。|
| `project_id, request_id, issue_ref, scope, approver_id, attested_by` | 原核证资料。链接形如 `https://<域名>/<工作区>/issues/<Issue UUID>#comment-<父评论 UUID>`。核对完整范围及对应私聊引用。 |
| `instance_id, workspace_id, issue_id, thread_id, parent_id, target_type, target_id` | 已核原生作用域、线程根、直接父评论与现任项目负责人。 |
| `action, version, active, endpoint` | 必须由可信宿主确认动作、版本和额度均在范围内；仅布尔 true 允许新投递。交接终点为 `delivered` 或 `accepted`。 |
| 可选 `audit_id, audit_caller, audit_body_digest` | 沿原审计的交接。已有不同措辞时由有权宿主核对后提供 `decision_service.storage.digest([完整批准回执, 原正文])`。 |

受管计划用原私有状态路径替换下方变量。在本仓根执行，宿主也可直接调用 `scan_once`，并沿原计划同一排他锁串行处理。只有宿主提供授权的连接和绑定才可执行。异常退出先读原状态。

```sh
../decision-service/.venv/bin/python -B -m t5_handoff --state "$DOT_STATE"
../decision-service/.venv/bin/python -B -m t5_handoff --state "$DOT_STATE" --stop-new
```

第二条用于停新下发后补原回执，两条按本轮目的择一。退出 0 表示本轮信箱扫描及核账正常，仍可能等接手；1 表示巡查、状态或待核错误。无持久执行宿主时保留原计划和原工具回程，不能把本地路径当作云端已部署入口。

## 中断与恢复

入箱事件与游标在同一事务提交。已认领但不明时，仅在完整原线程中找回唯一匹配的有效评论后才可按同身份、同键、同参数核回网关回执。找不到原件就保留待核，禁止换键或重新点名。信箱丢 ACK 时按原 E 和冻结内容核版本。签收必须由当前目标直接回复并匹配动作、版本、交接号与下一步。信箱无条件追加不能阻止外部写者追写低阶段版本；读取时按已核签收归并，禁止用最新版本号直接判断进度。停试保留状态、原交接记录及回执，已投递的继续对账。

## 隔离复验与证据

```sh
../decision-service/.venv/bin/python -B -m unittest discover -s tests -p 'test_t5*.py' -v
PYTHONPATH=mcp:mcp/tests python3 -B -m unittest test_audit_thread
```

测试使用临时 SQLite、回环 HTTP 与测试身份。真实子进程在首笔原生评论落盘后、发布前被 SIGKILL；新进程游标 1、新事件空页仍找回同一评论，原生 POST 1 次、有效定向评论 1 条、恢复新增投递 0、原 job 结果 1 版。测试输出保留 J/A/H/C/E、版本和摘要。另一组用原 Decision Service 核证账验证 pending 到模拟明确答复再到投递；身份和原生目录为夹具。测试未操作生产业务。

2026-12-09 只读预检核到凡人试点的 G8 专用连接有核证、读回权限，Backend 可列项目现任负责人，Task Mailbox 可识别当前账号。计划宿主实际持久执行能力、原 job 发布权、真实私聊与实卡四步、生产 PostgreSQL 及实际 Run 仍需相应现场原件。后续 TODO 为其他已授权业务动作的自动补办、其他 Bot 与 Lark CLI。
