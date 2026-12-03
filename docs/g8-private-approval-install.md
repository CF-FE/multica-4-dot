# G8 私聊核证安装与验证

本页供目标云端 Dot 会话的持有者复核候选和办理获准安装。项目启用、核证主体与可核证项目范围由有权人确认。入口缺失或项目暂未启用时，沿项目现有原生确认或独立核验路径对账。

## 新项目接入私聊核证

1. **复用成员身份。** 同一 Multica 实例、同一工作区、同一答复人，可复用已核实的原生成员 ID。换工作区或换人时，按目标工作区成员目录重新核对。显示名只辅助辨认。
2. **分别开通两项权限。** 有权人确认本项目谁可以批准、谁可以见证。维护方在目标项目的 `approval_projects` 条目启用 `write_enabled`，将获准成员 ID 加入该项目的 `approver_ids`。为绑定该项目的 G8 专属连接授予 `approval_read` 和 `approval_attest`。现任负责人沿原经办权限登记请示。新增项目逐项配置，其他项目的授权保留原范围。
3. **只读验收，再办首单。** 从目标 G8 调用 `get_approval_connection({})`，核对项目、核证权限及 `approver_directory` 中预期的工作区和成员。目录应为 `complete`；缺人或不可用时，由维护方核对目录和授权。首笔真实请示先登记、读回 `pending` 再提问。原 G8 核实亲见的答复人，用其 Multica 成员 ID 填 `approver_id`、原答复引用填 `reply_ref`。明确批准后按原号读回 `approved`，再回原线程核负责人接手。若成员引用填错，修正后沿用原答复、原号和原额度。

## 安装位置与顺序

1. 先核 Decision Service 候选及项目接入和启用状态。已接入项目的 `read` 或 `audit` 可直接查询回执。已有项目登记或经办权限可查回执并在启用项目发起请示，现任负责人可沿项目目录解析的经办权限办理。核对 `open_approval_request` 和 `get_approval_request` 在对应连接的实际工具声明。用只具普通项目 `read` 的独立连接核读回执。
2. 沿 Multica Backend 已有云端插件发行更新 [Dot Skill](../plugin/multica-backend/skills/multica-dot/SKILL.md) 及其包内参考。另在实际连接核 `read_issue_thread` 和 `reply_issue_thread`；写入受 OAuth、已登记项目及原生账号权限约束。原卡显示的作者是 Multica 连接映射的原生账号。保留两条连接的角色和权限证据。[插件装配](../plugin/README.md) · [具名回件](v2-handoff-contract.md)
3. 由会话持有者按下方[独立机密 OAuth 连接](#独立机密-oauth-连接)接入 G8。在目标私聊完成身份验收后，由服务维护方给该独立主体开启试点项目的 `approval_attest`。保留现有 Decision Service Cloud 共享连接及既有权限。
4. 获准后由会话持有者在目标私聊的 Dot 自定义指令中追加下方正文，保存前记录原文与当前插件发行，保存后从同一入口读回生效指令，并从目标会话核对实际发现的工具。两条定时巡查继续按已登记正文、频率、回程和游标办理。它们采集原卡进展与回件。私聊来源见证与批准登记在目标私聊完成。[巡查核查](project-unblock-loop.md#云端-dot-更新与验证)
5. 首笔已获准的真实自然任务再沿原请示登记、核证和具名回件。核对 `attested_by`、实际答复成员和原请示一致。回执不明先查原号。项目消费还要检查撤销、冻结版本和原槽。退出试点先停新请示与新消费，保留请示回执读回，核清在途交接后恢复原有批准路径和上一版会话指令。

## 独立机密 OAuth 连接

G8 继续使用现有 GitHub 帐号。Decision Service 为这一条 ChatGPT 连接配置独立的下游机密 OAuth 客户端和 G8 `caller_scope`。服务校验客户端凭据、回调和获准的 GitHub 主体，再按独立身份授予试点权限。现有共享 App 及原 GitHub OAuth 登录继续服务原用途。

1. **取得实际回调。** 配置持有者在 ChatGPT 网页打开「插件 → ＋ → 添加自定义 MCP 服务器」，使用部署方确认的 HTTPS MCP 入口，选择 OAuth，为新连接取可单独识别的名称，例如「Decision Service · G8 专用」。从这条新连接的 OAuth 配置或管理页复制界面显示的完整 Redirect URI 给服务维护方。若页面只有保存后才显示回调，则按第 2 步领取专用凭据以保存这条私有连接记录，取得回调后再做 GitHub 授权。服务维护方将这一条完整 URI 加入专用客户端的精确允许清单。ChatGPT 可能展示连接专属回调或稳定回调，实际界面值为准。这个 URI 是 ChatGPT 的下游回调，GitHub OAuth App 的上游回调继续沿用现有配置。[ChatGPT 添加入口](https://developers.openai.com/api/docs/guides/custom-mcp-server#how-to-use) · [回调规则](https://developers.openai.com/plugins/build/auth#redirect-url)
2. **录入专用客户端。** 持有者从服务维护方提供的受控凭据交付渠道领取专用 Client ID 和 Client Secret。将它们填到新连接的 OAuth 固定客户端字段。如有客户端认证方式选项，使用服务维护方提供的方式。专用回调获准后，用原 GitHub 帐号完成授权。Client Secret 只进入受控交付渠道和 ChatGPT OAuth 凭据字段。变更记录保留连接名、Client ID、Redirect URI 和服务端核验结论。[OAuth 客户端配置](https://developers.openai.com/api/docs/guides/custom-mcp-server#how-to-use)
3. **只在目标 G8 启用。** 专用插件以私有范围安装。在目标 G8 私聊输入 `@`，显式选中「Decision Service · G8 专用」办理请示和核证。若 G8 由 Workspace Agent 管理，在该 Agent 的工具配置中仅为 G8 加入专用插件。原共享插件及巡查计划沿原配置运行。工具可能重名，用连接名核对每次调用；是否具有核证权仍由 Decision Service 按已认证主体和项目判定。[在会话选择插件](https://developers.openai.com/api/docs/guides/custom-mcp-server#how-to-use) · [Workspace Agent 的工具设置](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)

### 目标会话验收卡

| 时点 | 操作与通过证据 |
| --- | --- |
| 开核证权前 | 从目标 G8 私聊选中专用连接，用空对象 `{}` 调用只读 `get_approval_connection`。记录连接名和回包。`caller_scope` 等于维护方登记的 G8 主体，`connection_type` 为 `confidential_oauth`，`project_id` 等于试点项目，`permissions` 中尚无 `approval_attest`。 |
| 旧连接负例 | 用原共享连接核其原有只读操作可用，目录中查无 `get_approval_connection` 和 `record_approval_reply`。如需验证服务端直接调用的拒绝，维护方可在隔离环境核同一旧登录凭据类型返回 `forbidden_scope`。真实目标会话的这一步只查工具目录和既有数据。 |
| 身份核实并开权后 | 刷新专用插件工具目录，在目标私聊再以 `{}` 调用 `get_approval_connection`。核同一 `caller_scope`、`connection_type` 和 `project_id`，`permissions` 已含 `approval_attest`，并核 `record_approval_reply` 的实际声明。旧共享连接复查目录。 |
| 首笔已获准的自然任务 | 从专用连接沿该任务的原请示登记及核证。项目读者用普通 `read` 查回 `attested_by` 为专用 G8，批准人是实际答复成员，原卡、范围及版本逐项相符。沿原线程核具名接手和项目回执。 |

部署验收只读。配置持有者和试点维护方从目标会话保存无凭据的身份回包。业务请示、答复、原卡评论和消费记录从首笔已获准的自然任务开始。下面的环回探测用于复查业务契约。

## 供持有者安装的指令候选

> 一次请示一件事，写清原卡、对象、动作、版本和额度。沿用项目负责人已登记的原请示号与冻结范围。我具备项目经办权且工具可用时，可先在 Decision Service 登记，拿到原请示号再私聊请示。获该项目具名核证授权后，只核证我实际看到的具名答复。「收到」确认收件。明确同意才批准，明确拒绝记拒绝。多项待批有歧义时在原私聊消歧。条件全部已在冻结范围内时按原范围办理，新增条件或缩小范围先明确对应版本与范围。
>
> 私聊核证用已验证的「Decision Service · G8 专用」连接。沿原号填齐实际 MCP 声明要求的答复字段，填实际答复成员及可定位的来源引用。读回同一批准后，用 Multica Backend 沿原卡线程回给已授权的现任负责人，核实际接手。回包不明先查原号，重试沿用原输入、原答复及原额度。入口不可用时沿该项目已有的核验路径办理。项目执行端按冻结范围、撤销状态和原槽决定是否消费。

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
