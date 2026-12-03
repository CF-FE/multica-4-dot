# G8 私聊核证安装与验证

本页供目标云端 Dot 会话的持有者复核候选和办理获准安装。项目启用、核证主体与可核证项目范围由有权人确认。入口缺失或项目暂未启用时，沿项目现有原生确认或独立核验路径对账。

## 安装位置与顺序

1. 先核 Decision Service 候选及项目接入和启用状态。已接入项目的 `read` 或 `audit` 可直接查询回执。已有项目登记或经办权限可查回执并在启用项目发起请示，现任负责人可沿项目目录解析的经办权限办理。核对 `open_approval_request` 和 `get_approval_request` 在对应连接的实际工具声明。用只具普通项目 `read` 的独立连接核读回执。
2. 沿 Multica Backend 已有云端插件发行更新 [Dot Skill](../plugin/multica-backend/skills/multica-dot/SKILL.md) 及其包内参考。另在实际连接核 `read_issue_thread` 和 `reply_issue_thread`；写入受 OAuth、已登记项目及原生账号权限约束。原卡显示的作者是 Multica 连接映射的原生账号。保留两条连接的角色和权限证据。[插件装配](../plugin/README.md) · [具名回件](v2-handoff-contract.md)
3. 由会话持有者在目标 Dot 的应用连接入口接入独立的 G8 Decision Service 连接。保留当前应用的既有连接和功能。用独立连接在目标会话读一条已获准隔离回执，请服务维护方从认证映射或该次调用核实它对应独立的 G8 `caller_scope`。身份核验通过后，由服务维护方给该独立主体开启试点项目的 `approval_attest`。刷新目标会话工具清单，检查独立连接的 `record_approval_reply` 声明和共享连接仍按原授权运行。答复回执里的 `attested_by` 应与刚核实的身份一致。
4. 获准后由会话持有者在目标私聊的 Dot 自定义指令中追加下方正文，保存前记录原文与当前插件发行，保存后从同一入口读回生效指令，并从目标会话核对实际发现的工具。两条定时巡查继续按已登记正文、频率、回程和游标办理。它们采集原卡进展与回件。私聊来源见证与批准登记在目标私聊完成。[巡查核查](project-unblock-loop.md#云端-dot-更新与验证)
5. 用新隔离请示验证「一次明确答复→核证回执→原卡具名签收」。核对 `attested_by`、实际答复成员和原请示一致。回执不明先查原号。项目消费还要检查撤销、冻结版本和原槽。退出试点先停新请示与新消费，保留请示回执读回，核清在途交接后恢复原有批准路径和上一版会话指令。

## 供持有者安装的指令候选

> 一次请示一件事，写清原卡、对象、动作、版本和额度。沿用项目负责人已登记的原请示号与冻结范围。我具备项目经办权且工具可用时，可先在 Decision Service 登记，拿到原请示号再私聊请示。获该项目具名核证授权后，只核证我实际看到的具名答复。「收到」确认收件。明确同意才批准，明确拒绝记拒绝。多项待批有歧义时在原私聊消歧。条件全部已在冻结范围内时按原范围办理，新增条件或缩小范围先明确对应版本与范围。
>
> 使用已核实的独立 G8 Decision Service 连接，沿原号填齐实际 MCP 声明要求的答复字段，填实际答复成员及可定位的来源引用。读回同一批准后，用 Multica Backend 沿原卡线程回给已授权的现任负责人，核实际接手。回包不明先查原号，重试沿用原输入、原答复及原额度。入口不可用时沿该项目已有的核验路径办理。项目执行端按冻结范围、撤销状态和原槽决定是否消费。

## 隔离验证

从 `multica-4-dot` 根目录运行。`DECISION_CHECKOUT` 指向 A 的候选 checkout，使用其锁定依赖的 `.venv`，另需 Multica MCP 的 `jsonschema` 依赖。只连接 A 本机隔离 HTTP `/mcp`，使用独立数据库和隔离令牌。Multica 部分复用本仓原生 API loopback fixture、实际 Gateway 和回件账，使用合成原件、账号与接手评论。它提供候选回件证据，目标云端 OAuth、真实通知和 Run 需要另取实机证据。

```sh
PYTHONPATH=mcp "$DECISION_CHECKOUT/.venv/bin/python" -B mcp/tests/probe_private_approval.py handoff \
  > "$PROBE_DIR/multica-fixture.jsonl"
```

在 `$PROBE_DIR/request.json` 写入 A 的隔离项目、稳定请示号、受信原卡引用、C 的同一确定性 scope。四项保留原字节内容。以下展示 JSON 形状，联验时替换成三方约定的实值。

```json
{
  "project_id": "00000000-0000-4000-8000-000000000001",
  "request_id": "isolated-1",
  "issue_ref": "https://multica.example.test/isolated/issues/00000000-0000-4000-8000-000000000011#comment-00000000-0000-4000-8000-000000000003",
  "scope": "冻结 v2，保留原参数，补录一次"
}
```

将隔离原生目录提供的目标写入 `$PROBE_DIR/target.json`。`web_origin`、`workspace_slug`、`workspace_id` 和 `project_id` 取 A 的同一隔离目录，`issue_id` 和 `target_id` 取合成原卡和接续 Agent。此探测要求请示链接使用卡 UUID 和具体评论。该评论同时做 `thread_id` 和 `parent_id`。探测在首次写入前核对 `project_id`，并用目标实例 Web 地址、工作区短名、卡 UUID 和直接父评论重建原卡链接，核完整原线程、回执的作用域及签收人。示例 `target.json` 与上面的请示对应。

```json
{
  "instance_id": "fixture",
  "web_origin": "https://multica.example.test",
  "workspace_slug": "isolated",
  "workspace_id": "00000000-0000-4000-8000-000000000010",
  "project_id": "00000000-0000-4000-8000-000000000001",
  "issue_id": "00000000-0000-4000-8000-000000000011",
  "thread_id": "00000000-0000-4000-8000-000000000003",
  "parent_id": "00000000-0000-4000-8000-000000000003",
  "target_id": "00000000-0000-4000-8000-000000000012"
}
```

以环境变量 `APPROVAL_PROBE_G8_TOKEN` 和 `APPROVAL_PROBE_READER_TOKEN` 提供 A 的两个合成连接令牌。此探测由同一具名 G8 连接发起并核证，所以隔离 G8 使用项目登记或经办权限和该项目具名核证授权。读连接在该项目的 `v2_grants` 仅配置 `read`，用于检验普通项目读取能取回执。`PROBE_APPROVER_ID`、`PROBE_REPLY_REF` 和 `PROBE_ATTESTED_BY` 分别取隔离配置中允许的批准人、模拟私聊答复来源与 G8 `caller_scope`。用 `--decision declined` 可验拒绝的独立请示，使用不同请示号和答复来源。

```sh
PYTHONPATH=mcp "$DECISION_CHECKOUT/.venv/bin/python" -B mcp/tests/probe_private_approval.py decision \
  --url http://127.0.0.1:8765/mcp --request "$PROBE_DIR/request.json" \
  --approver-id "$PROBE_APPROVER_ID" --reply-ref "$PROBE_REPLY_REF" --attested-by "$PROBE_ATTESTED_BY" \
  --receipt-out "$PROBE_DIR/approval.json" > "$PROBE_DIR/decision.jsonl"

PYTHONPATH=mcp "$DECISION_CHECKOUT/.venv/bin/python" -B mcp/tests/probe_private_approval.py handoff \
  --request "$PROBE_DIR/request.json" --receipt "$PROBE_DIR/approval.json" --target "$PROBE_DIR/target.json" \
  > "$PROBE_DIR/multica.jsonl"
```

`decision.jsonl` 保存连接发现的真实 schema 和调用回包。`approval.json` 保存项目读角色 `get_approval_request` 的原样 `structuredContent`，可交 C 做同项目输入对账。C 的认证消费测试从同一个 A 服务读取同一 `project_id` 和 `request_id`。重复核验沿旧输入，输出文件用新路径留证。Decision Service 侧探测检查按原号读回和同答复重放。Multica 侧模拟原生评论保存后断开 HTTP，再经原交接 UUID 查回、核原生 POST 仅一次，区分已投递、错作者或错父评论及具名签收。`target.json` 将外部批准绑定到同一组隔离原生标识，回件及具名签收仍由本机夹具提供。
