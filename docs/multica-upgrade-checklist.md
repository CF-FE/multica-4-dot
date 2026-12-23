# Multica 全链路升级清单

涉及 Hindsight 或 Memory Curator 时，另按[项目记忆 Skill 发布流程](../deployment/hindsight/README.md)核对各宿主、工作区和私有云端插件。

每轮先从官方 Releases 选定已获准的 tag，解析到完整提交，记录各组件当前实际版本、目标版本、升级范围和维护窗口。核对这个版本的发布说明、适用平台、Compose、数据库迁移、API 与授权变化。服务端前后端和本轮纳入的宿主以同一 Multica 版本为目标。Skill、Backend MCP 和云端插件各自记录发行版本及验证范围。[官方发布](https://github.com/multica-ai/multica/releases) · [项目升级规范](../AGENTS.md#multica-升级规范)

服务发布前核对[JP 异机备份和恢复演练](../deployment/jp-backup/README.md)及[旧身份盘点](deploy/jp-migration-inventory.md)。日常快照不能代替本次停写后备份。

## 通用执行清单

开始前，定好本轮的官方版本，记下完整 Git 提交，把涉及的服务、机器和工作区列进[版本台账](#先建版本台账)。需要管理员或账号本人操作的步骤见[人工参与表](#哪些步骤需要人工参与)。

1. [ ] **拉取 Multica 前后端镜像。** 在腾讯云下载同一目标版本的前端和后端镜像。启用了文档协同，也要拉取同版 `collab`。核对镜像平台和官方摘要。
2. [ ] **更新 Multica 源码仓库。** 在腾讯云 `/opt/multica` 拉取同一个官方 tag。先保存本机部署配置，再切换到该 tag 对应的提交，读回实际检出的提交。[源码更新步骤](tencent-upgrade.md#1-核对当前状态并准备目标版本)
3. [ ] **运行脚本切换服务。** 前后端镜像和 `/opt/multica` 源码都准备好后，确认维护时间和在途任务，在腾讯云运行 `sudo /opt/upgrade-multica.sh "$target_tag"`。脚本负责备份和演练迁移。切换后，检查容器实际版本、数据库、API 和网页。[腾讯云服务端](#1-腾讯云服务端)
4. [ ] **逐台更新 CLI 和 Daemon。** 列全机器，等该机的任务结束，按原安装方式更新 CLI 并重启 Daemon。两者都要读到目标版本，并确认机器重新上线、能连回原工作区。[宿主 CLI 和 Daemon](#2-宿主-cli-和-daemon)
5. [ ] **更新 `multica-backend`。** 把仓库的 Skill 同步到各工作区，核对内容和 Agent 挂载。跑 MCP 的现有测试，再用它从新版 Multica 读取项目、任务和 Run。如果新版接口或权限变化影响现有功能，先在隔离环境验证修复，再发布 MCP。[Skill](#3-multica-backend-skill) · [JP Backend MCP](#4-jp-multica-backend-mcp)
6. [ ] **核对 Multica Backend Cloud 云端插件。** 读回云端发行、随包的 `multica-dot` Skill 和 App 绑定，在目标云端会话实际查询新版 Multica。包内容或绑定需要更新时，沿原插件发布新版。[云端插件](#5-multica-backend-cloud-云端插件)
7. [ ] **按台账逐项核对。** 确认源码、运行中的镜像、CLI 和 Daemon 都到了目标版本，线上 Skill 跟仓库一致，MCP 和云端插件已在新版服务端验过。离线或推迟的项目记下当前版本、负责人和补齐时间。[升级回执](#升级回执)

## 先建版本台账

用实际部署清单、目标工作区的运行时列表和已有宿主登记交叉核对。腾讯云 `/opt/multica` 的源码与运行中的镜像分别列。服务端 frontend、backend 和其他启用的 Multica 同版应用镜像分开列，例如启用文档协同时的 `collab`。每个宿主及 profile 都要列出 CLI 和运行中的 Daemon，离线宿主也入表。原生运行时按工作区核对绑定。仓库 Skill、各目标工作区的同名 Skill、已部署 MCP 和云端插件分开列。

| 对象 | 升级前实读 | 本轮目标 | 升级后实读 | 检查结果、证据和负责人 |
|---|---|---|---|---|
| 腾讯云 `/opt/multica` 源码仓库 | 当前 Git 提交、部署配置来源 | 官方 tag 及完整提交 | 实际检出的 Git 提交 | 官方 tag 对应提交，已核对本地部署配置 |
| 每个实例已启用的 Multica 应用镜像，各一行 | 镜像 tag、摘要 | 本轮官方 tag | 运行中镜像 tag、摘要 | readiness、数据库及迁移、Web、已启用功能 |
| 每个宿主及 profile，各一行 | CLI / Daemon 版本 | 两者同为本轮官方 tag | CLI / Daemon 版本 | 工作区、新心跳及适用的原卡验收 |
| 仓库 Skill | 版本、引用 | Skill 版本 | 版本、引用 | 上游差异和部署基线 |
| 每个工作区的线上 Skill，各一行 | 原 ID、版本、revision | 与仓库 Skill 一致 | 原 ID、版本、revision | 正文、引用、Agent 挂载 |
| 每个部署的 Backend MCP，各一行 | MCP 发行、已验服务端版本 | MCP 发行及本轮 Multica tag | 实际发行、已验服务端版本 | 契约测试及项目、Issue、Run 读回 |
| Multica Backend Cloud 云端插件 | 当前发行、App 绑定、随包 Skill | 兼容目标 Multica 的插件发行 | 云端发行、已验服务端版本 | 包内容、工具发现及目标云端会话读回 |

有在用的桌面或移动客户端，以及依赖 Multica 的 `unblock`、Run 补报器等，也对照本轮发布说明检查兼容性。受影响的依赖逐项入表并复验，沿用各自的发行方式和版本规则。

## 哪些步骤需要人工参与

先确认执行人是否已有授权、能访问目标宿主，以及是否有可用的运维身份。满足时可代办准备、执行和读回。出现下表情况时，只交给有权人处理对应的一步。

| 情况 | 谁需要参与，如何操作 | 执行人接回后核对 |
|---|---|---|
| 尚未确认生产切换范围或维护窗口，或在途 Run 需要强制处置 | 本轮负责人确认目标版本、窗口和影响范围。需强制切换时，由有权人明确决定如何处置在途 Run。 | 范围、时间及处置结果与现场状态一致。 |
| 腾讯云、jp-vps、Vultr 或某台宿主只有管理员能操作 | 由对应管理员在目标机器按下方对应章节完成需特权的步骤。仅能本人登录的设备，由设备持有人执行安装或重启。 | 实际部署或进程版本、健康检查及原绑定。 |
| CLI 登录失效、MCP 连接需要重新同意 OAuth，或确需轮换 PAT | 账号持有人在官方登录页完成登录或同意。换 PAT 时，由获准的维护者在目标主机的无回显提示中输入。 | 原身份、授权范围，以及项目、Issue 和 Run 的读取。 |
| 线上 Skill 的管理权限仅在工作区管理员手中 | 管理员按原 Skill ID 和最新 revision 同步仓库内容。[平台同步步骤](../skills/multica-backend/references/access.md#管理员挂载技能) | 线上正文、引用文件及原有 Agent 挂载。 |
| 需要实际领单或生产写入验收，当前授权仅覆盖只读检查 | 由有权人指定验证卡、允许的动作和业务验收人，或亲自执行限定动作。 | 原卡、Run、真实输出及回传，业务结论由指定验收人确认。 |

需要交接时，给操作者目标主机或工作区、目标版本、对应手册步骤和操作完成的判断。操作者回传版本、状态或错误即可，凭据和验证码留在原交互入口。

## 1. 腾讯云服务端

- [ ] 对应目标 tag 准备 backend、frontend 和其他已启用的同版官方镜像，核平台及官方摘要。对照当前和目标 Compose 的服务、profile 与实际运行容器，确认升级脚本覆盖启用项。审查环境变量和迁移差异，并核对依赖的数据库、附件卷和 EasyTier 配置。
- [ ] 按手册保存当前部署配置，拉取目标官方 tag，再将 `/opt/multica` 检出到已核准的完整提交。读回工作目录的 Git 提交以及运行镜像版本。若提前更新源码，记录容器仍在用的版本，留待切换后复验。[源码准备与核对](tencent-upgrade.md#1-核对当前状态并准备目标版本)
- [ ] 停服前检查在途 Run，等待完成或按已获准的方式处置。强制切换须有明确授权。备份并校验数据库、附件和配置，在隔离环境恢复备份并演练目标版迁移，确认回退路径。
- [ ] 确认目标镜像已经下载、`/opt/multica` 已检出同版源码后，在腾讯云运行 `sudo /opt/upgrade-multica.sh "$target_tag"`。`target_tag` 使用台账中已核对的官方版本。逐一读回运行中的 Multica 应用镜像版本和摘要，核对数据库及迁移状态、API readiness、Web 入口、已认证查询和本轮纳入的已启用功能。[腾讯云升级手册](tencent-upgrade.md)

### Authorization Guard 联验

- [ ] 按[受托审批复验](../authorization/docs/delegation.md)检查凭据默认关闭、成员撤权、触发器失效拒绝、原号重放、限次并发及恢复。
- [ ] 更新检出前按[腾讯操作步骤](tencent-upgrade.md#authorization-guard-升级联验)核当前与目标迁移、原生读取、任务身份、表列、评论触发器、角色与授权；记录差异和替代能力，不用版本号判定兼容。
- [ ] 暂停保护动作，按执行 ID 核对结果。备份数据库、Guard 代码和配置、角色授权与部署前连续性依据。隔离恢复带 Guard 的旧库并运行目标官方迁移；复测普通评论与旧帖改删、权限、并发、重放、跨项目、故障隔离、停用期留痕和旧票失效。
- [ ] 按[通用治理验收](../authorization/docs/architecture.md#上线验收)复测第二项目继承、授权隔离、旧包拒绝与在途对账。Mac 和 Windows 分别核活动写者，不用单端部署或静态策略代替实际接入证据。
- [ ] 升级后核受控入口、角色最小权限、基线、日志连续性及回执完整。原岗只读验真；缺口不明时 Guard 保持停用，独立业务按原边界继续。版本、演练覆盖和目标版 Todo 分别记账。

## 2. 宿主 CLI 和 Daemon

- [ ] 按目标工作区的运行时清点本轮宿主、profile 和安装方式，逐台升级。macOS Homebrew 沿用仓库脚本，其他宿主沿用各自的安装方式。重启前确认运行时空闲，等待目录的 Run 也计入在途。
- [ ] macOS 上分别核对下载代理与 Daemon 启动配置。用 `multica daemon autostart status --output json` 确认原 profile 的 LaunchAgent，读回它应用的代理、本机及内网直连规则，以及使用自定义 Codex 启动器时的 `MULTICA_CODEX_PATH`。CLI 版本变更可能触发 Daemon 自己在空闲后重载，升级前核对原 profile 的自动重载配置，升级后按实际 PID、心跳和运行时验证代理是否生效。[Multica v0.14.2 Daemon 说明](https://github.com/multica-ai/multica/blob/v0.14.2/CLI_AND_DAEMON.md#following-a-replaced-binary)
- [ ] mac-work 自定义 LaunchAgent 为 `ai.multica.daemon`。对照 `launchctl print gui/$(id -u)/ai.multica.daemon` 中的 PID 和 `multica daemon status`；磁盘有 plist 而作业未运行时，手动启动的进程可能没有继承代理。确认所有本机运行时空闲后，沿原 LaunchAgent 启动或重载。分别核内网原地址的直连、外网代理 CONNECT 和验证卡的首个实际工具输出。验证前核原卡在途，升级本身沿原授权范围办理。
- [ ] 分别读回 `multica version` 和运行中 Daemon 的 `cli_version`。按原 Daemon/runtime ID 核对绑定工作区、在线状态和重启后的新心跳。
- [ ] 有实际领单验收授权时，在原验证卡核对触发评论、目标 runtime、Run 终态、真实输出及原卡回传。`unblock` 用宿主当前 CLI 核关键能力与实际回执。[本地 CLI 升级](../README.md#本地-multica-cli-升级) · [Daemon 验证](../skills/multica-backend/references/access.md#daemon-重启与原卡验证) · [unblock 操作手册](unblock-operations.md)

## 3. `multica-backend` Skill

- [ ] 在仓库更新 Skill 版本、上游命令与权限差异、部署基线和当前引用。记录官方发行、目标 CLI 检查和实际部署验收各自的证据，保留历史实测。
- [ ] 在目标 Multica 工作区对照线上内容和原挂载。沿用原 Skill ID 和最新 revision，先同步变更的引用文件，再同步正文。读回线上版本、正文、所需参考文件和既有 Agent 挂载状态。[仓库 Skill](../skills/multica-backend/SKILL.md) · [平台同步步骤](../skills/multica-backend/references/access.md#管理员挂载技能)

## 4. JP Multica Backend MCP

- [ ] 在 jp-vps 核应用、发行与账本。在 Vultr 核原 Caddy 入口和 `migration-forward@8770.socket`，不得在旧网关目录切版。按[现网速查](../deployment/multica-backend/README.md#现网速查)核两端状态。

- [ ] 对照目标版涉及的 REST 路由、响应字段和权限语义，跑仓库契约测试，并在目标 Multica 部署上通过已部署 MCP 读回项目、Issue 和指定 Run。
- [ ] 如果兼容性核对通过，记录现有 MCP 发行与已验证的 Multica 版本即可。如果契约变化或需支持已获准的新能力，先在隔离环境验证受影响的写入、对账和回执，再按手册换版。切换后读回 MCP 发行、入口及项目、Issue 和 Run。[候选版隔离验证](archive/插件与升级/multica-backend-candidate.md) · [MCP 升级与回退](../deployment/multica-backend/README.md#升级与回退)

## 5. Multica Backend Cloud 云端插件

- [ ] 读回云端当前发行、两份清单和 `.app.json` 绑定，对照仓库的 `multica-dot` Skill 及其引用。包内容与绑定仍适用时，记录现有发行和兼容证据。确需更新时，由有发布权限的人沿原插件和当前 release 创建新版，按装配步骤保留原连接及受众。[插件装配](../plugin/README.md#装配方式与实证)
- [ ] 在目标云端 Dot 会话选中插件，核对实际发现的工具、调用身份和权限，再读取目标实例的项目、Issue 和指定 Run。记录该会话读回结果，写入和任务派发沿原授权单独验收。[Dot 验证](../plugin/README.md#装配方式与实证)

### 云端 Skill 发布验收

单独更新随包 Skill 也按下表验收。沿原发行记录写明时间、目标会话、预期、实测、证据、结论和待验条件。同一版本、身份、范围和场景已有有效证据时复用，只补缺项或变化项。

| 验收项 | 通过依据 |
| --- | --- |
| 发行 | 维护端读回版本、release ID、App 绑定和随包文件，与目标提交核对。 |
| 会话加载 | 在目标云端 Dot 新会话打开随包 SKILL.md 和受影响的参考文件，核对本版特有条款。只看到工具或仓库正文不足以证明加载。 |
| 安装发行号 | 仅采用目标会话或平台对该安装的直接回执。未暴露记 UNKNOWN，不能由发行号、Skill 版本或本机缓存推断。 |
| 功能及权限 | 用该会话的原连接复测原场景，记录对象 ID、实际返回和权限边界。CLI 或其他身份补证单列。读取成功不授予写权，写入测试按原授权单独办理。 |

发行、加载及本次功能与权限证据均通过时，可将对应功能记为 PASS。仅缺安装发行号不阻塞功能结项，不为此反复验收。若实读版本冲突、内容不符或行为异常，相关项记 FAIL，定位后再验。尚未发生的自然事件记 Todo，注明回收人、触发条件和核查入口，不提前唤醒或重复派工。配置通过与实际执行分别记录结论。

## 升级回执

- [ ] 在原升级记录逐项记目标版本、实际版本、检查结果、时间和证据链接。CLI 与 Daemon 分宿主记录，仓库与平台 Skill 分开记录，MCP 记录自身发行或提交及已验证的服务端版本。
- [ ] 收尾时用升级前的台账逐行对账。确认 `/opt/multica` 检出目标 tag 对应的提交，所有纳入本轮的 Multica 应用镜像、CLI 和运行中 Daemon 实读到同一目标版本，目标工作区的 Skill 与仓库一致，MCP 和云端插件分别在目标服务端通过验证。
- [ ] 已延期、离线或待人工操作的项目保留在台账，写明当前版本组合、兼容证据、负责人和补齐安排。整轮完成以逐项验收为准，静态核对、隔离演练和现网验证分别记录。腾讯云服务端回执追加到[升级回执](tencent-upgrade.md#升级回执)。
