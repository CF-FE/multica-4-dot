# Multica Backend 云端 Dot 接入素材

本目录提供云端 Dot（G8）连接 Multica 的装配素材。Vultr 的真实 HTTPS MCP 入口、OAuth 挑战和发现文档已于 2026-11-20 核验。云端连接管理页的注册、目标 Dot 登录以及原生调用回执分别核对。[部署回执](../deployment/multica-backend/README.md)

服务侧逐屏装配、授权与读回见 [JP 服务与 Vultr 转发部署指南](../deployment/multica-backend/README.md)。

| 素材 | 用途 |
| --- | --- |
| [连接登记表](examples/connection.json.example) | 从部署方和原生管理面核读后填写，供 ChatGPT 自定义 MCP 表单使用。空值表示待核。 |
| [原生更新包样例](examples/native-update/) | 展示 portable 清单、Codex 兼容清单和原生 App 绑定的文件形状。包名与版本是样例，App ID 留待原生登记后读回。 |
| [Multica Dot Skill](multica-backend/skills/multica-dot/SKILL.md) | 云端 Dot 下发已授权任务、回收结果和反馈、形成跨项目战略建议的指引，随包携带[对账参考](multica-backend/skills/multica-dot/references/reconciliation.md)。 |

## 装配方式与实证

### v3 交接与责任复查

2026-12-26，[私有插件 1.0.47](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 同步父级备料、子级交付与额度按需申请，移除旧手册和模板指引。发行 `splugrel_6b2f9cea5e808191a19493948fe0dbf1` 六件全文读回相符，App 绑定和 USER / PRIVATE 范围保持不变。目标会话加载另核。

2026-12-22，[私有插件 1.0.46](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 明确无额外调用费的自有本地资源按需使用，原有限额照办。发行 `splugrel_6b2a4a2fb2648191b9bd5477cb9fedb3` 六件读回一致，App 绑定、私有范围不变。目标会话实载另核。

2026-12-22，[私有插件 1.0.45](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 区分资料共享、写入和执行授权。发行 `splugrel_6b2a4053978481918c13c9d67a0f6121` 六件逐一读回，原 App 绑定与私有范围不变。目标会话实载另核。

2026-12-22，[私有插件 1.0.44](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 明确定时只查漏、承接人及时交件和无有效回程时当轮解阻。发行 `splugrel_6b29ec9b9a0081918a36b6afecc5e4ec` 六件读回相符，App 绑定和受众不变。目标会话实载另验。

2026-12-22，原 [私有插件 1.0.43](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 统一作业手册定义和执行模板称谓。发行 `splugrel_6b29e37a861c819182bc8180b3d2c8a5` 六件读回一致，受众、绑定、权限和私聊核证未改。

2026-12-22，原 USER / PRIVATE 插件 [1.0.42](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b29df4400c881918f1dba65ff981b46`。对齐 0.17.1 原生接续、提问与恢复边界，原 App、受众和私聊核证保持不变。六文件逐一读回一致，目标会话实载另核。

2026-12-21，原 USER / PRIVATE 插件 [1.0.41](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b28e552df688191b5c9aee5f770d02e`。补充获准同版副本恢复与分源核验，保留原 App 和受众。六文件逐一读回相符。云端会话实际加载另核。

2026-12-21，原 USER / PRIVATE 插件 [1.0.40](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b28bc7da3c88191ae3065dee83b9b26`。取不到有效登记时由项目负责人自主建立隔离候选，切换另核真实来源与消费范围。原 App 和绑定保留，六个文件逐件读回一致。

2026-12-21，原 USER / PRIVATE 插件 [1.0.39](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b28a2347d0c8191a73767e5f6f7d1cf`。按项目资源归属核现任、权限与实际回读。原 App 绑定和核证参考保留，6 文件逐个读回一致。

2026-12-21，原 USER / PRIVATE 插件 [1.0.38](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b289c91cdd88191b9e345dce449b84b`。同一 App 和核证参考。首用预置、缺登记核真及无供给解阻写入 Skill 和对账参考，6 个文件读回一致。目标会话是否已加载另核。

2026-12-21，原 USER / PRIVATE 插件 [1.0.37](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b2896a265d081918e194bf8c4c70adf`。新增只提醒公子、由公子选择是否手动更新知识页的约束。原绑定与核证参考不变，6 文件逐件读回一致。未触发契约发布。

2026-12-21，原 USER / PRIVATE 插件 [1.0.36](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b2891e4286c819186b8069f9690fc01`。补工作区和项目交付契约的查阅路径，保留原卡选版、在途约定和授权边界。两份清单只升版本，原 App 与核证参考不变，6 个文件逐一读回一致。个人设置、两班巡查及云端会话加载另核。

2026-12-21，原 USER / PRIVATE 插件 [1.0.35](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b2888d513488191813227a60ea1c89b`。同版同用途复用有效决定，自制核项目来源，外部或混合输入核许可。非关键缺档不阻断，关键疑点只停相关动作。两份清单只更新版本，原 App 绑定与核证参考未变，6 个文件全部读回一致。目标会话实载与个人巡查另核。

2026-12-21，原 USER / PRIVATE 插件 [1.0.34](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b2881925af0819191efe0669174a512`。补负责人在项目权源内的业务批准、登记与复用，区分实际登记、生产和独审。原连接与核证参考不变，6 文件与候选逐一读回一致。个人指令、计划及目标会话实载另核。

2026-12-21，原 USER / PRIVATE 插件发布 [1.0.33](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b286f7ce76c8191a157106f8241550c`。Skill 和对账参考要求核实上游承接、独立支路及失约后的实际处置。两份清单只升版本，保留原 App 绑定与核证参考，6 文件逐一读回相符。发行不证明目标会话已加载，个人巡查另核。

2026-12-20 **1.0.32** 在原 USER / PRIVATE 发行同步最终目标、有限请示与接回规则。发行 `splugrel_6b27522f20008191b5c809332ad5ee01` 六文件回读一致。原连接、核证参考及权限未改。G8 实载另验。

2026-12-20 **1.0.31** 在原私有插件补齐项目职责、主动接续和请示回程。发行 ID `splugrel_6b272fad09848191a6b46d0ecac09766`。两份清单只升版本，修改 Skill 及对账参考，六份文件读回一致。已核 G8 同步单 `g8-v3-continuation-sync-3970d05-6b272fad09848191a6b46d0ecac09766` v1，三份实读文件的 Git 对象与 `3970d05` 一致，CLOU-177 五项读回相符。未暴露安装发行号，计划运行另验。

2026-12-20 在同一私有插件发布 **1.0.30**，发行 ID `splugrel_6b272c0b63c88191b6d1dc0745a3e6b9`。更新多成果拆分与原生层级核查，六个文件逐字节回读一致，原 App、权限、展示与核证参考未改。G8 运行时实载另核。

2026-12-20 更新[Multica Backend Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 原 USER / PRIVATE 发行，版本 1.0.29，发行 ID `splugrel_6b2724d14ed08191a62944acf17fa92d`。两份清单只升版本，沿用原 App、权限、展示信息与私聊核证参考。其余两份 Skill 文件来自 `0dff5eb`。全部六文件逐字节读回一致。本地连接实读凡人篇章父卡与四行清单。据公子转交的 G8 回执，云端实读三个随包文件与 `585c0e5` 一致，并核读 CLOU-176、177。运行环境未暴露安装发行号。[云端指令和计划同步状态](../docs/g8-project-patrol-prompt.md#v3-同步状态)单独记录。

### 历史发行

2026-11-20 通过 Plugin Creator 只读回查，Task Mailbox 和 Decision Service Cloud 的当前发行均为 `USER / PRIVATE`、`1.0.2`。两个发行都包含 `plugin.json`、`.codex-plugin/plugin.json`、`.app.json` 和各自的 Skill。每个发行的两份清单拥有一致的包身份、版本和展示元数据，均引用其原生 App 绑定。发行包内没有 `mcp.json`。目标会话调用另由既有验证记录证明，本次取证未重跑。Task Mailbox 初版 portable MCP 包曾显示仅限桌面并已卸载。后续原生 App 在云端 Dot 取得身份、查询和原件回程证据。Decision Service 的原生 App 加挂 Skill 后，云端读回了与 REST 相同的决策记录。[Task Mailbox 验证](https://github.com/CF-FE/task-mailbox-mcp/blob/55217ff344021c34d227ac26fe38de61826bc3e3/docs/verification.md) · [Decision Service 安装](https://github.com/CF-FE/decision-service/blob/main/docs/plugin-installation.md) · [Decision Service 联验](https://github.com/CF-FE/decision-service/blob/main/docs/evidence-and-open-questions.md#当前交付边界)

1. **核部署。** 由服务维护方提供已验证的 HTTPS Streamable HTTP MCP URL。当前服务接线采用 DCR 与 PKCE `S256`，回调取宿主实际值。联验 OAuth 受保护资源及签发方元数据、令牌受众与作用域，再完成 `initialize` 和工具发现。批准后在 ChatGPT 网页的 **插件 → ＋ → 添加自定义 MCP 服务器** 使用真实 URL 和 OAuth，选择 **创建为插件**，安装并用目标身份完成授权。上游 Multica REST origin 与服务端 PAT 留在服务端。登记表的私有填写件和授权信息留在受控位置。[官方连接流程](https://developers.openai.com/api/docs/guides/custom-mcp-server#how-to-use) · [官方 OAuth 要求](https://developers.openai.com/plugins/build/auth) · [项目身份边界](../docs/decisions/002-identity-and-workspaces.md)
2. **沿原发行加挂 Skill。** 从同一原生插件读回当前 release ID、现有清单和 `.app.json`。保留实际包名、展示元数据、App ID、连接及受众。以现有版本为基准提升补丁版，同步根 `plugin.json` 和既有 `.codex-plugin/plugin.json`。前者用 Agent Plugins 1.0 的 `extensions.com.openai.apps`，后者沿用原生 `apps` 和 `skills` 路径。把 `skills/multica-dot/` 连同 `references/` 复制到更新包根的 `skills/`。同组织已验证的更新包由根 portable 清单、兼容清单及 Skill 组成。Plugin Creator 按原 release ID 覆盖更新，沿用当前发行的 `.app.json`。样例展示它在更新后的最终发行中的位置。完成后读回同一个插件、当前发行、App 绑定与 Skill，核对引用均可解析。[官方原生插件流程](https://developers.openai.com/plugins/build/plugins#create-and-test-a-plugin-locally-with-an-mcp-server) · [官方包结构](https://developers.openai.com/plugins/build/plugins#plugin-structure)
3. **用目标 Dot 验证。** 按[云端 Skill 发布验收](../docs/multica-upgrade-checklist.md#云端-skill-发布验收)区分维护端发行和会话安装。 在原生 App 详情刷新和核对工具开关，再在目标云端会话显式选中插件、加载 Skill，记录当前发行、已发现工具和实际调用身份。先在获准的隔离实例做只读：查两个已接入项目、同属的 Issue / Run，并验证越界与无权限情形被拒。核运行版本和每项兼容证据后，单独获准的写入样例才试一次交办，按同一 `request_id` 重查及模拟丢响应，核原 Issue 只有一张、Run 数符合预期。另核静默备注零额外 Run、复审的实际工作流触发，以及约定的原信箱结果版本、摘要、原收件人 ACK 和项目验收。详见[集成验收 G–K](../docs/multica-backend-tasks.md#集成任务)。

## 使用边界与版本

云端插件分发 Dot Skill 并绑定认证的 MCP。Dot 按原件下发已授权任务，查询、回收结果和反馈。对明确委托、跨项目反复或有重大长期影响的问题，Dot 提出战略建议，获准后提交可执行的 ADR 草案。Multica 的工作区协调员落实责任人，项目负责人主责交付与解阻。有权人作业务决定或签认验收，相关角色按自身授权使用 Decision Service。岗位分工与巡查正文以仓库规范为准。[职责与协作规范](../skills/workspace-coordination/SKILL.md) · [G8 定时任务 Prompt](../docs/g8-project-patrol-prompt.md)

Multica MCP 映射获准的 REST 动作并保存派发回执。Multica Agent 的运行环境加载本地后端 Skill，按自身岗位使用 CLI / REST。Task Mailbox 保管原件、结果和读确认。[服务端设计](../docs/decisions/001-dot-multica-gateway.md) · [模块进度](../mcp/README.md) · [Multica 后端 Skill](../skills/multica-backend/SKILL.md)

包发行、工具发现和上游兼容分别核对。2026-11-20 的公开发行检查以 `v0.11.0` 为部署比较基线，`v0.11.1` 为最新正式发行及待验证候选。生产最近核实的应用镜像标签为 `v0.11.0`，本次检查的当前生产版本、候选 MCP 读写兼容性为 `UNKNOWN`。公开发行、组件测试、某版本的读取资格与写入资格分别取证。发生未知、权限变化或副作用变化时暂停该动作，继续使用已验证且仍获准的能力。[版本记录](../compatibility/multica-releases.json) · [兼容验证](../docs/decisions/005-upstream-compatibility.md) · [候选正式发行](https://github.com/multica-ai/multica/releases/tag/v0.11.1)

### 2026-12-17 · 召回与通用治理

[Multica Backend Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 1.0.12 发行 splugrel_6b239ae5dd488191a7290a61347503f1，后续 1.0.13 发行 splugrel_6b23a4baedc48191badca311d5dd8c6d。原 App 和清单读回一致，主 Skill 与两份参考匹配 292e51d。六项只读实调用及平台验收见[回执](../authorization/docs/acceptance.md)。[Decision Service Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b16293e08d88191b24263b37f922185) 1.0.6 提供 v2 召回，v1 决定与 v2 登记分查。Todo 为目标云端新会话 1.0.13 随包加载与实际安装号。

### 2026-12-17 · Guard 只读查询

[Multica Backend Cloud 1.0.11](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 `splugrel_6b2394f027b481918a77fa090fbb1fea`，清单、原 App 绑定和三份 Skill 文件读回一致。Decision Service Cloud 1.0.5 发行 `splugrel_6b2394a974708191991e965be971b94a`，原 App 不变。本轮未更改个人指令、两条巡查或授予新写权限。

当前云端连接六项只读调用均已实测。list_authorizations 返回一项，get_authorization 读回原件第 1 版，check_authorization 检出缺独立核验，get_authorization_receipt 对不存在的执行号返回 UNKNOWN，list_authorization_events 与 list_authorization_policies 各返回一项。错误项目返回 scope_unavailable。

[云端 Dot 新会话复验](../authorization/docs/acceptance.md#云端-dot-新会话复验)已确认 multica-dot 与 decision-service 随包内容通过。六项 Guard 工具均发现并成功调用，六项错绑均被拒绝。余额 1 → 1，登记 0 → 0，Run 482 → 482。P023 缺独立核源，未放行。安装发行号及 Multica 具名主体仍为 UNKNOWN。其余待验事项集中在[验收 Todo](../authorization/docs/acceptance.md#todo)。

### 2026-12-17 · 外部等待分级复查

[规则和测试](https://github.com/CF-FE/multica-4-dot/commit/a9c5c86) 已发布至 cloud-work。workspace-coordination 1.28.0（修订 68）和 multica-backend 0.16.5（修订 41）按原 ID 读回，正文和附件一致，19 位 Agent 挂载未变，Mike 两项均启用。平台读回脚本按 production 核 [CLOU-170](../docs/native-wakeup-cloud.md#2026-12-17-首次部署)，结果为 scheduled、cadence_matches=true。云端连接复核唯一规则修订 2，间隔 3600 秒，触发 0/4。首次自然执行和跨班防重沿原卡记录，未另建计划。

[Multica Backend Cloud 1.0.8](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 `splugrel_6b234604d8b0819181e6541ce9d2b95e`。两份清单、原 App 绑定和三份 Skill 文件已读回，保留 USER / PRIVATE。两条巡查及个人指令未改。

公子转回的 [G8 新会话回执](codex://threads/6b2346b2-23ec-83e8-bdbc-b6d57249a00f?hostId=durable) 已按[发布验收标准](../docs/multica-upgrade-checklist.md#云端-skill-发布验收)核对。[维护端发行记录](https://github.com/CF-FE/multica-4-dot/commit/f5bd798)和会话实测分列。本轮无 FAIL。

| 验收项 | 结论 | 云端实测 |
| --- | --- | --- |
| 随包 Skill | PASS | 实读 `SKILL.md` 和 `references/reconciliation.md`。原生事件优先，生产受阻、后续受阻、普通等待、明确要求的长期观察分别为 1、4、12、24 小时。同一等待跨卡、跨班累计最多 4 次，调档不重置次数、不另建，到期不续。 |
| 会话安装发行号 | UNKNOWN | 连接未暴露。Todo · 平台提供直接回执后补证，不重复验收已通过内容。 |
| [原线程](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a27e55-589a-7da0-91b6-b0ff3598983e)及规则 | PASS | 完整读取 7 条评论。规则列表 `complete=true`，唯一原号修订 2 已启用，Mike 和父评论不变，间隔由 12 小时改为 3600 秒。 |
| 自然复查及回程 | Todo | 触发历史查全，0/4，`last_run_id=null`，无关联或在途 Run。此前交接不计入复查。 |
| 跨班防重 | 规则 PASS，实跑 Todo | [工作巡查](https://chatgpt.com/scheduled/automation/6ae9569d7e708191aa76e68dd4a92d16)与[休息巡查](https://chatgpt.com/scheduled/automation/6ae9569ea2648191b76ffd002538069a)均要求核原号、历史、合并 Run 与承接。尚无修订 2 到期换班样本。 |

以上为 1.0.8 当时快照，后续已取得[原规则跨班收口证据](../docs/native-wakeup-cloud.md#clou-170-跨班收口)。验收全程只读，未触发、派工、对外发言或放行生产。

### 2026-12-17 · 原线程读写解耦

[Multica Backend Cloud 1.0.7](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 `splugrel_6b23418d2ef48191bb2c6a1f864f4089`。两份清单、原 App 绑定、三份 Skill 文件已核对，保留 USER / PRIVATE。cloud-work 原 ID 更新 workspace-coordination 1.27.1（修订 65）和 multica-backend 0.16.4（修订 39）。正文读回一致，附件和 19 位 Agent 挂载不变，Mike 两项启用。云端连接已通过[原线程实读](../deployment/multica-backend/README.md#2026-12-17-原线程读写解耦回执)。

公子转回的 [G8 新会话回执](codex://threads/6b23421f-676c-83ec-b823-7c2bff00c004?hostId=durable) 对照[规则变更](https://github.com/CF-FE/multica-4-dot/commit/788af4e)和[部署记录](https://github.com/CF-FE/multica-4-dot/commit/754aac6)，原线程读取修复验收通过。

| 验收项 | 结论 | 实测 |
| --- | --- | --- |
| 随包内容 | PASS | 打开 SKILL.md 和 references/reconciliation.md，确认新项目沿原生可见范围读取、回复另授权、T5 受管单由 Worker 独写。 |
| 会话安装发行号 | UNKNOWN | 连接未暴露。1.0.7 为维护端已核发行号。Todo：平台提供安装回执后再补，不重复验收已通过项。 |
| 原线程 | PASS | 云端直接调用 read_issue_thread，未用 CLI 替代。[根帖](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a27e55-589a-7da0-91b6-b0ff3598983e) 从 scope_unavailable 恢复为 complete=true，1 根帖、6 回复，ID 唯一，父链均回到根帖。 |
| 权限边界 | PASS | 北京时间 09:18:38 [Mike 回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a28194-6ee9-7ae1-a671-51c774742af9)，09:19:02 [负责人直接核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a28194-cc9e-7d43-a3cc-e3d45b4a5e8a)。配置未改，回复仍单独校验，未试写，未认定 G8 有回复权。 |
| 外部等待 | 配置 PASS，执行 Todo | 规则启用，查全历史为 0 次、无关联 Run。09:19 的交接不计入定时触发。[后续核查](../docs/native-wakeup-cloud.md#2026-12-17-首次部署) |

上一版 1.0.6 的 G8 新会话已核对外部等待正文与对账参考，实际安装发行号未暴露。工作轮已识别已有覆盖，休息轮实测与首次自然触发列为 Todo。本次重查原 Wakeup 仍启用，触发次数为 0。

### 2026-12-17 · 外部等待接续

[Multica Backend Cloud 1.0.6](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 `splugrel_6b2339fee3b48191829fa3fc43547cbe`。两份清单、原 App 绑定及三份 Skill 文件已核对，保留 USER / PRIVATE。[G8 新会话](codex://threads/6b233a8a-5b28-83ec-8f78-68cbd2e1e030?hostId=durable) 已核对随包内容，安装发行号 UNKNOWN。未修改巡查和个人自定义指令。

cloud-work 按原 ID 发布 [36d5b3f](https://github.com/CF-FE/multica-4-dot/commit/36d5b3fb256b2c3f97973b72d2b242472adc5488) 的 workspace-coordination 1.27.0（修订 64）和 multica-backend 0.16.3（修订 38）。正文及附件已读回，19 位 Agent 的挂载未变。平台读回脚本与云端连接均查到 [CLOU-170 的同一条规则](../docs/native-wakeup-cloud.md#2026-12-17-首次部署)，Mike 为回收人，触发次数为 0。首次自然触发及结果回收列为 Todo。

### 2026-12-16 · 共享发布、简短确认和自然观察

[Multica Backend Cloud 1.0.5](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 `splugrel_6b225a4a61708191a827fc536bd43d6a`。两份清单、原 App 绑定和三份 Skill 文件已读回，保留 USER / PRIVATE。云端连接实读 [CLOU-169](http://10.207.56.3:3000/cloud-work/issues/CLOU-169) 为 backlog，音频和封面均在等待，无可办项。G8 新会话加载版本待验，原巡查及个人自定义指令未改。

cloud-work 同步 [协作与后端 Skill](https://github.com/CF-FE/multica-4-dot/commit/470f497d5275ff7b1bd18dfa28e52f5977d07716) 和 [凡人 Skill](https://github.com/CF-FE/fanren-work/commit/40bb889703193ec7ce432ffeddc60af474dc319b)，修订分别为 61、36、47。按原 ID 读回所有附件和 19 位 Agent 的挂载。发布接手检查使用平台读回脚本，从 [CLOU-121 运维请求](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a27ccb-ed49-7d15-9004-d52391e40671) 找到候选 844d8390 的[跨线程接手备注](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a27dcf-36be-74c0-be60-51069212a93d)。只返回需核的记录，不授予发布权。

处理新项目沿用[发布接手核查](../skills/workspace-coordination/references/continuation-triggers.md#发布接手核查)和[按具体事件复查](../skills/multica-backend/references/cli-v0.16.0.md#按具体事件复查)。本次在 CLOU-121 的指定返工 Run 配置了一次性失败或取消复查，超时静默结束。CLOU-164、165 工程结项，真实样本待验。CLOU-148 的真人听核仍属原卡范围。上述 Skill 发行未更改音频生产准入。

### 2026-12-16 · 自部署 v0.16.0 复审与 G8 经办分流

原私有插件从 1.0.3 更新至 [1.0.4](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4)，发行 `splugrel_6b21fa30e6d8819199dd29857e05e339`。两份清单、App 绑定及三份 Skill 文件已读回，受众和连接未变。受管请求沿 Worker 独写，G8 私聊核证与定时巡查分开。复审核实际候选和接手人，查 Docs 先核共享范围。

当前连接读回 CLOU-142 的状态与清单、16 条 Run、完整唤醒列表。未写业务对象。G8 已确认两条原计划更新并读回正文，腾讯自部署连接可读。目标会话实际加载版本、自然触发及回程等见[云端更新回执与 Todo](../docs/g8-project-patrol-prompt.md#2026-12-16-云端更新回执)。

### 2026-12-09 · v0.14.2 配套发行

原私有插件从 `1.0.1` 更新至 `1.0.2`。随包 `multica-dot` 已补充原评论定位、CLI 历史过滤、超长 Docs 与小队点名回退的操作说明。两份清单及 Skill 原文从服务读回，六个文件齐全，App 绑定及两份原有参考文件逐字节一致。插件工具和 OAuth 继续使用原有 App。[随包 Skill](multica-backend/skills/multica-dot/SKILL.md) · [上游发布](https://github.com/multica-ai/multica/releases/tag/v0.14.2)

插件发行后，先在 `v0.14.0` 验证原 App。北京时间 09:58，Vultr MCP `0.1.0-multica0142-49228c7e0386` 与腾讯前后端 `v0.14.2` 切换后，原 App 从现有连接发现 41 个工具，读回腾讯实例、三个项目、CLOU-154 的 `done` 状态、十条 Run 和指定的 `completed` Run。Docs 根目录返回一个可见文档和一个文件夹，指定文档修订 1 的正文读取完整。此轮覆盖只读业务入口。当前会话的本机缓存仍为 `1.0.1`，新会话加载 `1.0.2` Skill 需另外取证。

### 本地检查

- 用 `python3 -m json.tool` 逐个解析 `examples/` 下四个 `.json.example`。核 portable `$schema`、`extensions.com.openai.apps`、兼容版 `apps` 及 `skills`，以及两个清单的共同元数据。`./.app.json` 对应发行根目录，样例保留 `.example` 后缀。生成正式更新包时以真实发行的清单和引用路径为准。
- 用 YAML 解析器核 Skill 的 `name` 和 `description`，核名称与目录相同、相对链接在包内可读。审阅 Skill 中的能力描述，实际调用名及入参以目标发行的工具发现为准。
- 真实 URL、OAuth 授权、Multica App 发行号、Dot 工具清单、原生和信箱回执属于线上证据。此目录的检查只覆盖素材和格式。

### 2026-12-17 · 当前授权实例与默认关闭的受托审批

[Multica Backend Cloud 1.0.14](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 splugrel_6b23ac7b97cc819188e88dd5da6f1403，原 App、两份清单、主 Skill 和两个参考文件均读回匹配。Guard 六项仍只读。先从列表取当前 scope。

[Decision Service Cloud 1.0.7](https://chatgpt.com/plugins/plugin_asdk_app_6b16293e08d88191b24263b37f922185) 发行 splugrel_6b23aa755f5c81918a97e2ef08ffa475，包内仅一份主 Skill。[API 契约](https://github.com/CF-FE/decision-service/blob/9b47c95/docs/api-contract.md)及[巡查手册](https://github.com/CF-FE/decision-service/blob/9b47c95/docs/v2/dot-worker.md)在仓库。受托审批只适用独立登记的机密连接。原 G8 连接权限仍为 approval_read、approval_attest。详情见[验收记录](../authorization/docs/acceptance.md)。

### 2026-12-17 17:41 北京时间 · 长期治理原则

[源提交 2819a17](https://github.com/CF-FE/multica-4-dot/commit/2819a17) 将[长期治理原则](../docs/service-responsibilities.md#长期治理原则)落实到协作、后端、Guard 和云端 Dot。按原号复用许可与承接，证据由经办人补，结果未知先对账，只有新增裁决才请示。未修改服务接口、权限、委托或巡查计划。

| 发布面 | 验收结果 |
| --- | --- |
| 本地 | Guard 本地 Skill 链接指向仓库 1.0.8。四份主文件的名称和相对链接检查通过，两个 Guard Skill 契约测试通过 |
| 自部署 cloud-work | 按原 ID 及基准修订更新。workspace-coordination 1.28.8 r77、multica-backend 0.16.15 r54、authorization-guard 1.0.8 r9。正文与仓库一致，15 个附件不变。逐个核对 19 个智能体，三项启用挂载分别为 16、9、3，前后一致 |
| [Multica Backend Cloud 1.0.15](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) | 原私有插件发行 `splugrel_6b23ae4718e4819184a8f162ab9fae71`。读回两份清单、原 App 绑定、主 Skill 及两份参考共六个文件，与预期一致 |

#### 1.0.15 验收跟踪

2026-12-17 17:48（北京时间），维护端复查发行 ID 未变。两个清单和原 App 绑定符合发布预期，三个随包文件与 `2819a17` 逐字一致。[CLOU-121 维护端补验](../authorization/docs/acceptance.md#长期治理原则只读补验)只证明该连接当时的诊断结果。

**云端 Dot 新会话回执**　2026-12-17 公子转回。下表记录云端原连接实测。全程只读，未改计划、权限、配置或业务数据。

| 验收项 | 结论 | 证据与边界 |
| --- | --- | --- |
| 随包内容 | PASS | 实读主文件、对账与私聊审批参考，三份均与 [2819a17](https://github.com/CF-FE/multica-4-dot/commit/2819a17) 逐字符一致。实装发行号 UNKNOWN，Todo 由平台提供安装回执 |
| 长期治理 | 核心 PASS | 复用许可、避免重派、缺回程只补回程、经办补证、负责人协调独审、局部停办、简答及同号对账均有条款。本版未完整表达[新增规则的减负要求](../docs/service-responsibilities.md#长期治理原则)，优先复用现有能力，避免增加审批层、必填项和常驻服务。已在 [1.0.16](#1016-减负与动态查询) 补齐 |
| CLOU-121 与 G8 权限 | 读取、判断和权限边界 PASS | [原卡核收与 Guard 分层](../authorization/docs/acceptance.md#云端-dot-1015-原卡复核)。已有人承接，缺独立核源，未获生产放行。G8 仅有读取与见证权限 |
| 两条巡查 | 行为规则 PASS，旧版本标注 FAIL | [巡查正文对账](../docs/g8-project-patrol-prompt.md#2026-12-17-巡查文案对账)。当时两条均写 1.0.4。12 月 17 日 18:12 已修正并读回，配置复验 PASS |
| CLOU-170 | 到限收口与跨班防重 PASS | [原规则运行证据](../docs/native-wakeup-cloud.md#clou-170-跨班收口)。修订 2 自然执行 4/4，只有末次回原帖。此样本不能证明 1.0.15 首次自然实办 |

**Todo**　云端 Dot 与项目负责人在下一次自然业务中核实际加载、原号承接和回程。另待运行中跨班重叠及真实超时样本。不为验收另派工。

#### 1.0.16 减负与动态查询

2026-12-17 北京时间 18:09 复核。[41e3985](https://github.com/CF-FE/multica-4-dot/commit/41e3985) 把新增规则须说明风险、缺口、维护人和退出条件写入云端主 Skill。能复用原生权限、已有证据或共享入口就不新增审批层、必填项或常驻服务。保留既有约束及独审。按原卡和动作分页核授权列表，仅将唯一匹配项的 scope 原样传给详情查询。结果不完整时不盲选、不重批。

- [Multica Backend Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 原私有插件发布 1.0.16，发行 `splugrel_6b23b2f19efc8191a96f198ff7370922`。原 App 绑定未变。两份清单、绑定、主文件和两份参考共六个文件逐字核对通过。
- 自部署 cloud-work 原 ID 更新 workspace-coordination 1.28.9 r78、multica-backend 0.16.16 r55、authorization-guard 1.0.9 r10。三份正文和 15 个原附件读回一致，19 个智能体原挂载不变，分别启用 16、9、3。Mac 的 Guard 链接复用仓库源。
- [MCP 换版与验收](../deployment/multica-backend/README.md#动态授权实例查询)通过。旧会话工具目录仍可能留有旧描述。公子刷新后，新连接目录实读新描述。后续发布涉及工具说明时，分别核服务端、App 刷新后的目录及目标会话，勿用插件发行号推定工具刷新。
- [两条原巡查更新回执](../docs/g8-project-patrol-prompt.md#2026-12-17-巡查文案对账)确认已清除固定版本，正文一致，配置 PASS。由挂载 Skill 维护治理规则，巡查不再追随插件版号改写。

##### 云端 Dot 新会话验收

2026-12-17 公子转回原连接实测。**1.0.16 本轮功能验收通过**。维护端已核发行，云端会话未取得发行或安装元数据，实装发行号仍为 UNKNOWN。仅在有直接回执时补记，不重复验证已通过内容。

| 范围 | 结果和证据 |
| --- | --- |
| 内容与减负 | PASS。主文件、对账及私聊审批参考三份与 [41e3985](https://github.com/CF-FE/multica-4-dot/commit/41e3985) 逐字符一致，无旧规则冲突。复用已有承接、只补回程、按原号核账，新增规则须说明风险、缺口、维护人及退出条件 |
| Guard 动态查询 | PASS。目录 55 项，Guard 发现 6 项，5 项实调成功。旧示例已清除。无真实执行号，未调用回执查询。[权限及执行边界](../authorization/docs/acceptance.md#1016-动态实例补验) |
| 真实任务判断 | PASS。[CLOU-121 负责人已核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28314-408f-74e6-ae15-9d68ff246009)，保留 B 版采用，四槽停领。[CLOU-169](http://10.207.56.3:3000/cloud-work/issues/CLOU-169) 有负责人，等待自然样本，无 Run 不另建任务。[CLOU-170](../docs/native-wakeup-cloud.md#clou-170-跨班收口) 原规则 4/4，仅末次回程，未重建 |
| 巡查配置 | PASS。新会话不可见计划，云端原会话按两条原 ID 读回，均启用且正文一致，无固定版本。未改配置、触发业务或新增派工 |

**休息轮 PASS**　[首轮自然验收](../docs/g8-project-patrol-prompt.md#休息巡查首轮自然验收)三路读至末页，无重复派工、唤醒或签收。**Todo**　[工作轮与跨班补验](../docs/g8-project-patrol-prompt.md#todo--更新后补验)及真实执行回执仍沿原号核查。

#### 1.0.17 与 Decision Service 1.0.8 增量

沿用 9d72a60 记录的 1.0.16 新会话验收。换版前重新读到 1.0.16 的 release ID 为 splugrel_6b23b4679d8481919a0912d11bbec6fc，与此前记录不同，三个随包文件仍与 41e3985 逐字一致。按实际原 App 当前发行定向更新，未改巡查。

- [Multica Backend Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 1.0.17，splugrel_6b23b892dc1c8191b8c04e5a53c574d9。新增受限委托查询及历史修订对账指引。
- [Decision Service Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b16293e08d88191b24263b37f922185) 1.0.8，splugrel_6b23b8af421081918994d596fcd9aad7。普通连接沿 v2 登记读脱敏历史摘要。两款清单、App 和随包文件均已读回核对。Decision Service 本地插件 0.1.13。
- Multica 原 ID 更新 Guard r11、后端 r56、决策 r15、Qwen r54、说书 r25。读回原附件及增量，19 个智能体挂载不变。Todo 仅在新会话核新增内容实际加载和安装号。巡查沿已有轮次单独验收。

### 2026-12-17 晚间

Multica Backend Cloud 原 App 先发 1.0.18，再发 1.0.19（splugrel_6b23c80567b08191a0c72231ce8834ab）。两次均比对六个随包文件，保留 App、受众及既有工具。最终发行包含 Guard 查询诊断、同版证据与独立核查、单件回报规则。Decision Service 保持 1.0.8。平台协作 r80、后端 r57、Guard r13、Qwen r58、说书 r26 均按原 ID 同步并读回，19 个岗位挂载不变。新会话与排程后续证据见下节。

[两班正文](../docs/g8-patrol.txt)基准为 7f6bab9。维护连接按两个已知 ID 查询均不可访问，计划列表为空。不能从仓库或插件发布推定两班生效。只在原云端有权会话合并正文，保留计划差异、共享账、未结项、游标、排程、回程、通知例外与自定义指令。

### 两班巡查与原号回程

云端 Dot 回执确认 1.0.19 三份 Skill 与 7f6bab9 一致，连接实际安装号 UNKNOWN。原两班正文已于北京时间 12 月 17 日 20:04:09、20:04:12 保存读回（工作 672b983868c8、休息 491ef047d22f）。休息轮计划 20:30，回报实际 20:21:01，无独立 Run ID。3 项目 10 页 168 卡，21 未结核 Run，Decision 11 条 4 待签无变化。信箱 current，游标 126 至 127，P023 v1 对账无重报。工作首轮及 Worker 新样本 Todo。以上取代前条计划待证状态，后续增量通过原计划已引用的随包协作规则执行，不更改两班排程、原账或个人指令。

增量 9ac6349 已发原私有插件 1.0.20（splugrel_6b23eb459ed881918fe5710c2c002357），六文件比对通过。Multica 协作 r81（16 个启用挂载）、后端 r58（9 个启用挂载），读回正文并比对 19 个岗位挂载无变化。云端原连接可读 CLOU-121。

### 1.0.20 云端验收

2026-12-17，公子转交云端 Dot 新会话回执。验收会话未新增派工、触发或放行。

| 验收项 | 结论 | 证据与边界 |
| --- | --- | --- |
| 随包内容 | PASS | 实读 `SKILL.md`、`references/reconciliation.md`、`references/private-approval.md`，三份逐字匹配 [9ac6349](https://github.com/CF-FE/multica-4-dot/commit/9ac6349)。普通单独立核收与 T5 Worker 独写规则无冲突。 |
| 会话安装发行号 | UNKNOWN | 连接只显示挂载内容。Todo 待安装入口提供直接证据，不能从发行记录或内容推定。 |
| [P023 历史核收](../authorization/docs/acceptance.md#2026-12-17-p023-原号核收) | PASS | 原信箱仅 v1，完整原线程核到一次人工补交、一个已完成的负责人 Run 和一次具名核收。无重复，未授权登记或生产。 |
| [两班巡查](../docs/g8-project-patrol-prompt.md#普通单自动接续) | 配置 PASS | 两条原计划均启用、正文一致，引用当前挂载 Skill。无需改排程或自定义指令。 |
| 新版自动接续 | Todo | 工具入口可见，信箱从游标 127 查至末页，无新增合格单。旧 P023 无新版参数，不追溯投递。首笔自然交接、跨班防重及异常恢复按巡查清单分别验收。 |

### 2026-12-17 原生答复治理发布

Multica Backend Cloud 1.0.22（splugrel_6b2404f1af708191ad1337d0072a2827）及 Decision Service Cloud 1.0.9（splugrel_6b24040e009c8191b336ee10686d7750）在原私有 App 上更新。分别核对六份、四份文件，保留原连接及受众。Decision Service 本地 0.1.14 已安装并核正文。Multica 原 ID 读回协作 r83 挂载 16、后端 r60 挂载 9、Guard r15 挂载 3、Decision r16 挂载 11、说书 r28 挂载 1，19 个岗位既有挂载未变。未修改个人指令、巡查、受托权限或 G8 只读边界。Todo 云端新会话实载和安装号，运行实证见[授权验收](../authorization/docs/acceptance.md#原生来源上线与六类接续实证)。

### 2026-12-18 按需加载

Multica Backend Cloud 1.0.23（splugrel_6b240d2a551081918bd1c2cc02d230de），原 App 与受众未改，六份文件比对通过。原 ID 更新并读回平台 Guard r17、后端 r62、协作 r85、Qwen r62、说书 r31，分别挂载 3、9、16、1、1。新参考先上，主文件后切，核过相关链接和 19 个岗位挂载。Decision Service 无包变更。未改巡查及个人指令。Todo 新云端会话实际加载。见[性能口径](../authorization/docs/acceptance.md#性能口径)。

## 2026-12-18 答复语义增量

Multica Backend Cloud 1.0.24（splugrel_6b2476ba85408191b137b58a56a6474b），原插件更新后六文件一致。平台原 ID 读回协作 r86、后端 r63、Guard r18、Qwen r63，分别启用 16、9、3、1 个岗位。19 个岗位挂载未变。上述四份与云端 Dot 主文件合计 29192 → 28004 字节，不推断运行延迟。Decision Service 包无改动。Todo 新会话实载、安装发行号及自然回程。见[运行记录](../authorization/docs/acceptance.md#2026-12-18-答复分流和-windows-切换)。

## 1.0.25 答复治理

[原私有 Multica Backend Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 splugrel_6b248d5721bc8191b49f98ee95be796c。六份文件读回一致，App、受众及只读权限不变。Decision Service 原有 choice 足够，包未变。平台原 ID 更新 Guard r20、后端 r65、协作 r87，启用岗位 3、9、16，19 岗挂载及附件核对一致。Todo 目标云端新会话实载与实际安装号。见[验收记录](../authorization/docs/acceptance.md#62ff027-增量发布)。

## 1.0.26 条件接续

[Multica Backend Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 splugrel_6b248fd6c0448191b3684078eb147778，原 App 和私有范围不变，六文件核对一致。G8 只核同号结果与回程。平台 Guard r21、后端 r66、协作 r88，启用 3、9、16 岗，19 岗挂载与附件一致。Decision Service 接口及插件未变。Todo 新会话实载和发行号。[隔离验收](../authorization/docs/acceptance.md#cbb7fa9-条件接续)

## 1.0.27 具名核收与原号回程

[原私有插件](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 splugrel_6b249921eb188191bd7be1c6ccba2ca3。六文件一致，保留原 App 与权限。平台 Guard r22、后端 r67、协作 r89、Qwen r65 分别启用 3、9、16、1 岗，19 岗挂载与附件未变。未改巡查或 Decision Service 插件。Todo 云端 Dot 新会话实载。[验收记录](../authorization/docs/acceptance.md#2026-12-18-固定动作续办与负责人核收)

## 1.0.28 跨岗接续

[原私有插件](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 发行 splugrel_6b24a31613c481919ab0be8a9b6d3d50，六文件读回一致。G8 只核受管动作结果、负责人核收及同号回程。平台 Guard r23、后端 r68、协作 r90、Qwen r66 分别启用 3、9、16、1 岗，19 岗挂载和参考附件不变。未改巡查和 Decision Service。

**云端新会话内容验收 PASS。** 据公子转交的 2026-12-18 云端 Dot 回执，实读 [1.0.28 随包目录](https://github.com/CF-FE/multica-4-dot/tree/ae79d70/plugin/multica-backend/skills/multica-dot) 中的 `SKILL.md`、`references/reconciliation.md` 和 `references/private-approval.md`，三份均与 `ae79d70` 逐字一致。55 项工具可见，Guard 六项只读查询均调用成功。两条原巡查均启用、正文一致，共用游标与未结账，保留 Worker 独写。本次未派工、重放、扣额或修改计划、权限及自定义指令。

**活动安装号 UNKNOWN。** 会话未独立返回安装号，待安装入口提供时补记。发行包比对、会话实读和实际写入验权分开取证。工程已按验证范围收口，见[生产边界与自然验证 Todo](../authorization/docs/acceptance.md#1028-工程收口与自然观察)。
