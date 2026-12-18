# 2026-12-17 自部署验收

## 职责与取舍

```mermaid
flowchart LR
    owner[有权人] -->|明确许可原件| guard[Guard 唯一授权账本]
    multica[Multica 身份与原卡] --> guard
    guard -->|执行前重验| writer[受控登记与回执]
    writer -->|脱敏观察| ds[Decision Service 决策召回与经验沉淀]
    hindsight[Hindsight 项目记忆] -->|按来源去重| ds
    ds -->|既往选择、结果和反例| owner
```

只依赖原生评论难以在执行时原子扣额。两套授权中心需要同步撤销并对齐额度，故由 Guard 在主库锁内统一判定与登记。保留原生证据和独立签名证据两种入口。外部签名验真组件已从 Decision Service 移至 Guard，不存在第二个可放行的服务。无决定也能依据有效原件执行，只有决定时不放行。

## 生产读回

- [原卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-121) 只配置 fanren.p023，L2 单次代表轮资格登记。[独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282e6-1188-763d-9d78-3bb426c0fee3)覆盖核验撤销竞争和安装路径。[负责人最终只读诊断](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282fe-036c-7b61-83d7-ad5e48bd1f3e)核到 A/B，来源 multica 第 1 版，尚缺独立原件核验。主库复查 662 条起始记录，10 次变化后 672 条，7 个根帖，账实一致。独立核验、签名原件、票据、登记均为零。
- Guard 与看板部署版本 f7c6a8b。Mac 原生热会话通过同版 warm.py 读取活动任务。平台 authorization-guard 1.0.4、workspace-coordination 1.28.4、multica-backend 0.16.11、decision-service 0.1.9 和 qwen-tts-skill 分别读回修订 5、72、49、11、51。负责人实读五项，凡人 Skill 仅核到正文，未声明内部版本。凡人源码 06f1e70。
- Vultr 网关 0.1.0-guard-f7c6a8b1979e 的六项只读工具按当前连接核项目及原卡，错误项目拒绝，随机无记录执行号返回 UNKNOWN。查询时间不代替同步时间。G8 无授权写入口。
- Decision Service 代码 db08fab，线上运行代码等同 f5d8197。原生决定 UUID 01a278bd-bf16-77f3-b2f0-076000bea8b6 已同步，sequence 10、review_required、执行 0。每五分钟只读对账。255 项回归、58 项专项测试含历史反例、选择返工、反馈、重传、重启后同场景召回。此为隔离样本，不作生产效果依据。
- [腾讯看板](http://10.207.56.3:18741/) 仅内网 HTTP。公子确认登录后可见 CLOU-121。Mac 旧 LaunchAgent 已退出，plist 与启动配置备份保存在 ~/.config/multica-guard-board，旧端口已无监听。腾讯复测 200。滚动标签页以 22 个合成项目、1360 和 390 宽度核验滚轮、触摸、键盘及筛选刷新，线上仅一个项目。未为验收撤销真实用户权限。

## 隔离与回退

腾讯独立 PG 试验覆盖原生与签名正例、重复答复换号、跨项目、过期、换班、同号恢复、重放、超额、并发撤销、证据变更与写入失败。签名试验仅用临时密钥。恢复演练沿官方 v0.16.0 第 831 号索引迁移，854 → 855，暂停期间旧评论编辑、改回、插入、删除均有记录。恢复后的旧票不得复活。未升级线上 Multica。最终部署后再次从包含签名表的全库恢复，隔离库因连续性保护保持拒绝放行，4 次变更留痕完整。未来目标版本仍须单独演练。主仓库回归 505 项（跳过 5 项），MCP 包 169 项通过。

回退先停止对应的 Guard 写者，保留评论留痕、执行账本和撤销记录。腾讯升级前备份 /var/backups/guard-upgrade.eFnAHjpG，Vultr 网关备份 /var/backups/multica-backend.ZcvSHnom。依[运维手册](operations.md)对账后单独恢复。看板异常只停 board。确需临时回退时，核旧用户目录内容和权限，将 retired.plist 移回 ~/Library/LaunchAgents/com.cf-fe.multica-guard-board.plist，再以原用户 launchctl bootstrap 对应 GUI 域。旧版本仅适用兼容投影，不可用旧数据替代线上判定。

## 云端 Dot 回执（验收目标 1.0.9）

据公子转回的新会话实测，随包 `SKILL.md` 和 `references/reconciliation.md` 内容通过。连接可见 cloud-work 三个项目。实装发行号和具名调用主体均为 UNKNOWN。本样本不能替代后续发行的新会话验收。

六项 MCP 均可发现、调用，配错项目与原卡时六项全部拒绝（`scope_unavailable / INVALID_ARGUMENT`）。共 25 次调用，18 次正常、7 次预期拒绝，样本未见敏感原文或凭据。

| 查询 | 实测与边界 |
| --- | --- |
| `list_authorizations` | 匹配与空筛选通过，仅一项且已到末页。多页续读 Todo |
| `get_authorization` | [P023 原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278bd-bf16-77f3-b2f0-076000bea8b6) 限 L2 代表轮登记，两条来源。120 秒是[配置的短票期限](../README.md)，本轮未领票，查询未显示该值 |
| `check_authorization` | `independent_source_check_missing`，判定 UNKNOWN，未放行 |
| `get_authorization_receipt` | 不存在的执行号返回 UNKNOWN。真实登记样本 Todo |
| `list_authorization_events` | 仅见北京时间 15:20:11.597 起的一条基线。已到末页，未证明更早的撤销与拒绝历史完整 |
| `list_authorization_policies` | L2、强制执行、要求独审。仍须核独审原件 |

余额 1 → 1，可见登记 0 → 0。原卡 Run 480 → 481，新增 `01a282f1-eda3-7ab1-9cdb-5d9d7cddae94` 与[具名交办](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282f1-ed57-791c-b5ff-5948502269dc)、[负责人回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282f2-de24-7573-ba5a-7fde93b8b873) 已双向对上。原生 Run 的 trigger_comment_id 指向该具名交办，15:41:28（北京时间）完成。回件的 source_task_id 指回同一 Run。归因已核清，属于负责人只读诊断。

## 云端 Dot 新会话复验

公子转回的 2026-12-17 验收回执，目标为 [Multica Backend Cloud 1.0.11 与 Decision Service Cloud 1.0.5](../../plugin/README.md)。本轮两份 Skill 内容通过，Guard 工具发现 6/6、正常调用 6/6。两份 Skill 均未自标版本，连接未返回实装发行号（UNKNOWN）。上一节 1.0.9 的调用与 Run 变化单独记账。

- **multica-dot 通过。** 实读 SKILL.md、reconciliation.md 和 private-approval.md，要求核对 authority、source_id、source_revision、logical_id，按执行号对账。G8 不代领、代存或消费执行凭据。
- **decision-service 通过。** 实读随包 SKILL.md，无随包参考链接。按精确修订和适用条件召回历史与反例，区分实际采用和结果反馈，不签发授权。另查 [API 合同](https://github.com/CF-FE/decision-service/blob/db08fab/docs/api-contract.md)。

### 六项只读查询

| 工具 | 云端实测 | 判定 |
| --- | --- | --- |
| `list_authorizations` | 仅命中 fanren.p023，L2、动作、状态筛选匹配，L3 为空。complete=true，after=null | PASS，单页 |
| `get_authorization` | authority=multica，source_revision=1。L2 representative.register 仅限代表轮资格登记，额度与余额各 1。[批准原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278bd-bf16-77f3-b2f0-076000bea8b6)和[绑定回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278c8-df4f-7b16-8b71-fb1dec48665d)均为修订 1，未删除 | PASS，同步时间 UNKNOWN |
| `check_authorization` | independent_source_check_missing，授权状态 UNKNOWN，主责仍需执行前重验 | PASS，未放行 |
| `get_authorization_receipt` | 不存在的执行号返回 receipt=UNKNOWN | PASS，仅无记录样本 |
| `list_authorization_events` | 仅 1 条基线，北京时间 15:20:11.597 起，complete=true，after=null | PASS，完整撤销和拒绝历史 UNKNOWN |
| `list_authorization_policies` | L2、path=enforced、independent=true | PASS，仅证明策略要求独审 |

**隔离与副作用。** 腾讯 cloud-work 可见三个项目。Guard 共 16 次调用，10 次正常返回，6 次用可见的对照项目错配凡人原卡，六项全部按预期拒绝（scope_unavailable / INVALID_ARGUMENT）。本连接未暴露签发、消费、登记、撤销或改策略工具，样本未见敏感凭据。get_approval_connection 显示 G8 专用连接仅有答复见证和读取权限。余额 1 → 1，可见执行登记 0 → 0，Run 482 → 482。未写入、领用、录音或放行。

**决策召回与对账。** 历史 not_met 反例和 P023 旧整轮登记均不授予当前代表轮资格。Decision Service 出现一次参数错误，另一次按 v2 引用查询返回 not_found，按 v2 登记读取成功。先核对象类型、版本与 ID，不能凭单个入口未命中认定原件不存在。[原卡负责人回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282fe-036c-7b61-83d7-ad5e48bd1f3e)、MCP 和 Skill 口径一致。云端未读到专用看板，公子先前的浏览器验收单独保留。

## 2026-12-17 只读召回补验

[Decision Service 1736cb7](https://github.com/CF-FE/decision-service/commit/1736cb7) 已将原有项目结果和 Guard 引用接入普通 MCP。公子刷新后，本地和云端原连接各发现 16 项。两端均以 list_v2_decision_outcomes 读完 audio.targeted-rework 四页（5 + 5 + 5 + 2）。get_v2_decision_outcome 读回 01bc7e63-9eb4-5dc1-8adf-4e68f9c74aad，登记修订 6、观察修订 1，not_met 可作为反例复用。跨项目请求返回 forbidden_scope。将登记号交给 v1 get_decision 返回 not_found，应沿 v2 登记与观察分别查证。

get_v2_guard_reference 以原生批准评论 UUID 读回 observed_at=2026-12-17T08:29:36.942292Z、grants_execution=false。该值是引用观察时间。Guard 自身的 sync_at 未采集，不能用镜像时间替代。Guard 在北京时间 16:12 以 limit=1 查询列表与事件，均仅一条并到末页。决策召回的多页正例不能代替 Guard 分页。

[运维核源回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28313-71de-755a-a9eb-7b941274a0b9)已由[负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28314-408f-74e6-ae15-9d68ff246009)。运维参与过发布和协调，只采信文件、作者和时序核对。原有装配与 C053 声线、节奏样板采用继续有效。负责人已请 G8 原转达经办在获准会话查原答复、样片、覆盖和异议处置最小引用，沿原帖回收，不再派单或重问。四槽及 9517ceed 继续停领。

## 通用 Guard 切换与生产复验

北京时间 2026-12-17，主线 292e51d，凡人 7781e0b。腾讯以原 Multica 0.16.0 主库和原生 Run 身份切换。原授权逻辑号保留，配置核对后轮换 epoch 与 challenge，没有新建授权。迁移前后 676 条、7 根、14 次变更，连续性检查通过。短票和执行登记均为零。独审指出 resolve 少返回 max_uses，已修复并在 PostgreSQL 隔离库从 resolve 跑到 prepared 校验。5 项登记测试、2 项资源链测试通过。第二项目仅验证隔离与规则继承。生产未新增项目授权。

[原负责人只读回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2833e-7b43-730e-8496-27754c9b1130)对应 Run 01a2833d-64d8-7ed3-ade0-b3002d08b636。验收请求入帖后基线 677 条、7 根。A/B 已核，退出 2，diagnostic_only、independent_source_check_missing，余额 1。回件后再查无票、无登记。原答复不扩为完整独听或四槽许可。

Vultr MCP 0.1.0-guard-292e51dab622 的本机和公网挑战、发现和 PKCE 检查通过。原连接六项只读调用均返回，错配项目列表被 scope_unavailable 拒绝。引用同步服务读回序列 14、修订 1、review_required、执行为空。Multica 平台原 ID 更新后读回协调 r75、Guard r7、后端 r52、Qwen r53、说书 r24，决策 r13。19 个智能体的相关挂载不变。负责人回件核到六项内容或版本，Qwen 没有随包版本字段。

[看板](http://10.207.56.3:18741/)静态内容与提交一致，未登录数据请求 403。主库查看人投影一条基线，未授权查看人零条。桌面 1360 和窄屏 390 使用隔离数据。新版双视图仍待本人登录浏览器自然复验。详见[接入矩阵](fanren-chain.md)和[插件记录](../../plugin/README.md)。

## 17 日云端 Dot 回执及当日补验

验收目标为 Multica 1.0.13 和 Decision Service 1.0.6。两份主 Skill 已加载，Multica 两份参考已读。DS 仅随包主文件，仓库手册见[发行清单](../../plugin/README.md)。该新会话没有暴露实际安装号。以下数据来自公子转交的云端回执。

- 发现 74 项，调用 15 种只读工具 54 次。34 次正常，14 次预期拒绝，6 次未通过。余额 1→1、执行登记 0→0、Run 486→486，无业务写入。
- audio.targeted-rework 9 页 17 条，13 条未达成、4 条待核，与大页无差集。v2 r6 和历史 r2 可读，结果 r1 为 not_met。批准镜像 review_required，不授执行权。Guard 六项实调与错项目拒绝均 6/6。
- 原云端两个 v1 正例 not_found。维护端使用同一普通云端连接分别查询决定 4020a904-0005-46ee-8814-040a6bc77b7d 和请求 p2-mac-plugin-smoke-20261109，返回同一 complete 决定。v1 先核原 caller_scope，再核项目与冻结 bank 集合。原失败样本未提供 ID，原因仍未知，不推断越权或丢失。合法复验只需一个原号及原生产者域，无须重建决定。
- [批准原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278bd-bf16-77f3-b2f0-076000bea8b6)的原生线程根为 01a2317f-078d-75dc-bf85-bb37fac8d507。分页把恢复评论和子回复分在两页，按页过滤漏掉父评论，复现 thread_scope_mismatch。13 页 640 条。fed6539 仅对只读跨页缺父重取同一线程，校验原集合、唯一性及完整父链，写路径保持拒绝。部署后云端实调 complete=true、641 条，包含批准原件。

## 17 日通用实例与委托复验

- ec91e6c 用通用实例号替换活动 scope 与逻辑额度键，原批准 UUID 不变。预演拒绝重复迁移。首次生产脚本传输丢失 SQL 定界符，事务回滚。逐字对齐演练稿后提交，前后 678 条、16 次变更、7 根，余量 1、登记 0。云端六项新号查询通过，旧号 scope_unavailable。Decision Service 重放 unchanged，序列 16、修订 1。原卡仍缺 independent_source_check_missing。
- fed6539 与 Decision Service 9b47c95 已部署。腾讯生产查询委托、身份、审批请求、短票及执行均为零。匿名看板数据及无效受托凭据各 403。主库看板投影一条基线、无委托，未授权查看人零条。六项通用查询不授写权，G8 专用连接无 decide_delegation。独审指出委托触发器停用风险，已在 bind 锁内检查并验证拒绝。
- 隔离测试覆盖明确持续与限次、三层范围、身份及原件变更、并发、批准/拒绝/退回/升级、重放、禁用触发器、真实写者路径及中断。仅使用临时制品。桌面 1360、窄屏 390 通过。MCP 172 项、音频 88 项。平台原 ID 协调 r76、后端 r53、Guard r8、Decision Service r14，保留平台专属说明，19 个智能体相关挂载不变。新发行与实装分别验收。

## 长期治理原则只读补验

2026-12-17 17:48（北京时间），维护端通过本会话 Multica Backend Cloud 连接对 [CLOU-121](http://10.207.56.3:3000/cloud-work/issues/CLOU-121) 先执行 `list_authorizations`，返回 1 条且已到末页。沿返回的当前 scope 调用 `check_authorization`，代表轮登记为 L2，剩余 1，`authorization=UNKNOWN`，缺项为 `independent_source_check_missing`，须由负责人重验。只读诊断未核完活动 Run、撤销或业务独审，不能据此放行。

经办人沿原件补证，负责人协调独立核验，无需重复询问相同听感。本次只查列表和诊断，未领票、登记或触发 Run。后续目标会话回执见 [1.0.15 验收记录](../../plugin/README.md#1015-验收跟踪)。

## 云端 Dot 1.0.15 原卡复核

2026-12-17，公子转回云端 Dot 新会话只读验收结果。以下数字为该次观察，和维护端的查询分别留证。

- **原卡读取 PASS**。[CLOU-121 原线程](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2317f-078d-75dc-bf85-bb37fac8d507)完整 641 条，无重复、缺父或循环。486 个可见 Run 无运行中或排队，15 条 Wakeup 均未启用、无待发，清单无就绪项。[负责人已核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28314-408f-74e6-ae15-9d68ff246009)，当前领取细节 UNKNOWN。无活动 Run 不能推定无人接手。
- **接续判断 PASS**。[分项结论](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28311-7a21-798a-b61d-5ab6b4a1a2cc)保留「自然，采用 B」的装配与样板用途。经办补原转达依据，负责人协调独立核源。四槽停领，其他核查和准备可继续，不重问听感、不换号重做。
- **配置读取 PASS**。代表轮登记为 L2、余 1，诊断仍为 `independent_source_check_missing`。不能从样板答复推导代表轮用途及一次额度。有效许可、实际强制验权与执行回执均为 UNKNOWN，整集未验收。
- **连接边界 PASS**。G8 专用连接仅有 `approval_read` 和 `approval_attest`，未发现 `decide_delegation`。此次只证读取与见证，未取得受托审批或执行权。

## 1.0.16 动态实例补验

[服务端及刷新后的工具目录](../../deployment/multica-backend/README.md#动态授权实例查询)已核实动态说明。CLOU-121 的列表与详情同号匹配，旧示例问题在新目录复验通过。历史回执保留当时原号。新会话 Skill 加载另见[插件验收](../../plugin/README.md#1016-减负与动态查询)。

**云端 Dot 新会话补证**。目录发现 Guard 六项，五项调用成功。按凡人项目、CLOU-121 和 `representative.register` 调用 `list_authorizations`，唯一匹配、`complete=true`、`after=null`，原样传入 scope 调用 `get_authorization`。其余三项为 `check_authorization`、`list_authorization_policies`、`list_authorization_events`。

- [原批准评论](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278bd-bf16-77f3-b2f0-076000bea8b6)为 Multica 原生来源 r1，支持修复件采用与装配签认。L2、独立核验、路径 enforced、上限 1 和余 1 属于配置，不能从该评论推导代表轮用途和一次额度。诊断缺独立核源，须负责人重验。事件仅一条基线，接口不覆盖完整撤销与拒绝历史。
- G8 实测仅有 `approval_read`、`approval_attest`，未见 `decide_delegation`。本轮未试写，前后可见 Run 均为 486，余量仍为 1。原经办补授权用途、次数和来源证据，负责人协调独审，不重问原样板意见。
- **Todo**　无该绑定的真实执行号，未调 `get_authorization_receipt`。有效许可、真实写入时的强制验权与执行结果仍为 UNKNOWN。只在合法自然执行后按原号核回执，整集验收另核。两条巡查[配置已核](../../docs/g8-project-patrol-prompt.md#2026-12-17-巡查文案对账)，自然运行另验。

## CLOU-121 负责人核收

2026-12-17 北京时间 18:18:59 [原会话补证](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28383-2310-7061-9c9e-2436bd0ba26e)，18:20:13 [凡人负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28384-45da-7038-9715-1c9c7597bd35)。原卡仍在进行中。[休息巡查首轮](../../docs/g8-project-patrol-prompt.md#休息巡查首轮自然验收)确认已有承接，没有重复派工。

**已核范围**　保留 P023 修复件 B 内部装配和 C053 声线、节奏样板采用。12 月 15 日 16:07 修复件采用、16:19 装配签认均早于 12 月 16 日 16:01 A/B 交件。沿用「自然，采用 B」「完整，清晰」，不把提问中的时间段或检查项倒填为实际听审覆盖，也不要求公子重述。运维核源和 DSH 两次复核已有回件，模型疑点未定性为实错。

**Todo · 登记前缺项**　四槽及 `9517ceed` 继续停领。本次核收仅对账，未重跑诊断、代签或放行。

- [ ] 原 DSH 独审岗补可核实的同版对照范围、实读字数、尾音、淡化与接话结论。沿用模型及 PCM 回证，有权独立复核岗核异议处置，运维核来源。
- [ ] 负责人在合格独听后明确引用审查结论，核代表轮采用及先后关系。原经办对接有权来源补登记用途和次数依据，系统上限 1 不证明已获一次许可。

## 18 时段增量复验

[负责人核收](#clou-121-负责人核收)对应 Run 01a28383-2444-78e2-a735-02f26fd108dc 已完成。138004c 部署后原连接核项目、原卡和 Run，CLOU-121 仍为 in_progress。实际核收未证明代表轮登记许可。主库无委托、无票、无登记，配置余 1。[委托查询](delegation.md#原连接读回)返回 none，错项目拒绝。[P028 历史引用](decision-service.md#p028-跨岗位历史引用)已由普通云端读到，保留 v1 原调用域。[入口复验](fanren-chain.md#18-时段受控入口复验)仍有真实旁路。

## 18:41 Windows 身份和 18:49 审听资格复核

[Windows 运维原生回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-172#comment-01a28397-de36-7b44-80c3-38833668baa3)与 Run 01a28397-5b70-7476-93c8-e215e2bad39e 工具原始 JSON 相符，退出 0，项目、任务、主体和原生 Run 匹配。CLOU-172 已完成。[EasyTier](operations.md#win-work-原生身份通路)仅增指定两端 TCP 18443 及回包。运维身份验证不证明生产录音岗权限。平台 Guard r12、Qwen r55 已读回，19 个智能体原挂载未变，云端插件和巡查未改。

[负责人复用同版 A/B](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2838f-d5b2-7a20-a571-1748ccae2b37) 后，[原 DSH](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28391-482a-7541-9c3f-0aeb9cbd3f2d)、[质量队长](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2839a-a36f-7da7-9fbc-df43121dd516)和 [OMP](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2839e-2819-7e9f-99d2-516ea28276fd) 均明确直接听辨 0 秒。队长已恢复隔离目录工具和原卡回程。[Mike 已核内部候选](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2839d-0e67-75eb-b729-c558f4abd6a0)。10 个运行时未找到已验证的直接输入方式，另一 DSH 也无正例。曾取 WAV、模型听核、转写及 PCM 不证明直接听辨。

[负责人最终核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2839f-303d-747a-9e70-f10f6560623b)确认实读、漏重、尾音、淡化、语气、声线、接话及异议仍待处置。只在具名独审具备合法直接音频入口、原件读权且未参与制作或采用后恢复。换岗先核绑定，后续采用须引用已完成独听。原经办仍缺登记用途及次数的权威依据。P025、P027、P030、P032 及 9517ceed 停领。已采用样板和内部装配不变，不重复问听感。

## Todo

- 沿用 1.0.16 及原轮次回执，仅补验 Multica 1.0.17 和 Decision Service 1.0.8 的新会话增量。个人登录新版看板待自然复验。G8 不代用个人登录态。
- 默认未启用真实委托，无业务审批或执行正例。现有受控写者的正式签名、版本、限次和独审要求保留。后续接入按[委托手册](delegation.md)核真实主体及范围。Windows、模型直调与外发入口见[接入矩阵](fanren-chain.md)。

- **连接维护方** 补两项实装发行号与 Multica 具名调用主体。不得用巡查文字、发行记录或 Skill 内容推定安装版本。
- **网关与平台维护方** 有自然多页样本后核续页去重；补核 sync_at 和事件覆盖范围。查询时间不代替同步时间，空历史不能证明从未撤销。
- **云端 Dot** 专用看板需 EasyTier 内网、获准个人登录态及查看人校验。当前用六项只读 MCP 核对，不代理个人身份。仅在有独立获准入口后补验页面。
- **凡人负责人** 有合法登记样本后核执行入口强制重验、真实回执和同号回程。不得为验收触发生产。

- 按[负责人核收](#clou-121-负责人核收)补齐登记前缺项。沿原号核领取细节和整集验收。未满足不得登记。录音桥及角色写者已部分接入。四槽、录音和整集发布均未放行。
- 当前本地 Codex 简答与云端 Dot 核收不能直接证明个人签名。管理员须先取得已有授权范围内可核验的证据，签发清单默认空。无合法样本前保留 Todo，禁止为验收制造授权。

## 2026-12-17 晚间增量

- 云端回执确认 1.0.17 / 1.0.8 随包四文件、P028 r6 linked_decision、CLOU-121 delegation.state=none。安装发行号 UNKNOWN。list_authorization_policies 曾返回 authorization_unavailable，外层 INVALID_ARGUMENT。18:42 及部署后原连接复查正常，原故障未复现，不能据此归因。
- [同版独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a283ad-fb47-7b13-9d55-f4d5c7b72af3)由[负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a283af-76cc-74b8-a6be-e5f4396acd85)。独立 ASR 有尾字，淡／但同音字差异，PCM 排除四处技术重建疑点。未确认音频缺陷，未直接听辨。实读、逐点听感与接话留终听观察，母带实缝随成品验。B 装配与 C053 声线节奏样板保持。质量队长连接重置单列未验，不重试。
- [负责人追源](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a283b2-6556-7500-bca7-e868e59deb4a)投到 G8 服务用户原生 inbox，查时未读。按原请求投 cloud-dot 信箱 p023-source-01a283b2-6556-7500-bca7-e868e59deb4a，事件 126。公子转回 Dot 已查完原件，未证代表轮登记的用途和次数。反馈“完整，清晰”仅限原问。原计划实跑日志不可见，T5 摘要 unknown 与未写回同时出现，无法证明因果。旧巡查未明确区分单件只读办理与回程校验，原 get_job 对普通件也未给出回程判据。
- 5733fc7 在执行判定及数据库消费处共同阻断用途或限次未证的登记。隔离 PostgreSQL 6+2 通过，看板 9 和契约 2 通过。腾讯原 scope 未变，变更 49 次、709 条、7 根连续，0 票、0 登记。Mac 与腾讯策略摘要 47d2ab10。异文须独立解释并绑定原件，不能由程序自动纠字通过。新增证据须经核实后纳入绑定，未代签。四槽及 9517ceed 继续停领。
- 原信箱回报与负责人核收进展见下方 P023 原号核收。回报完成不产生许可。后续业务仅沿合法自然样本验证，不以验收制造执行。

### P023 单件回报增量

信箱 40757f0 实际服务目录 sqlite-check-1797506928，保留原数据与写者校验。回退仅撤本次 zzzzzzzz-report-check.conf 覆盖后重载并重启，回到 sqlite-t56-a36e0759a66a。独立目录 16 项及 4 组回环通过。通过云端连接读回事件 126 对应的相同 payload_hash，report_check 为 ordinary / original_route，can_report_as_assigned_recipient=true，PERSISTED、结果版本 0。该字段是原收件人传输条件，不能以共享账户代 G8 写回。此为回报前快照，后续 v1 核收与此前音频独审核收分开记录。

## 2026-12-17 P023 原号核收

原信箱 p023-source-01a283b2-6556-7500-bca7-e868e59deb4a 已由 G8 回报 v1，REPORTED_COMPLETED，结果摘要 f485b730e19f02992383cfd574a7b325588f504d3875bc12631bd9f46a7bfce1。维护端读回相符。原请求后无新评论，核当时负责人及在途为空后[人工补交](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28442-ea7a-7ed3-b2a1-2631530bd72d)，负责人 Run 01a28442-eabd-7ded-8851-86e9e90dd277 已[具名核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28443-bd31-719b-9a31-877211bab74f)。先前 v0 与未核收 Todo 关闭。该单没有新版显式路由，不能回填为自动投递样本。

已有 B 装配和 C053 声线、节奏样板无需新决定。办理一次代表轮资格登记才需要有权人明确同版用途、次数，并由独立岗核源，负责人复核时序和异议。无录音、领用或发布授权。未变更 Guard 状态。

[1.0.20 云端复核](../../plugin/README.md#1020-云端验收)完整读取原线程。北京时间 21:48:27 人工补交，21:49:21 负责人直接回复。全链仅一次回报、一次交接、一个完成的负责人 Run、一次具名核收。核查结论为登记依据有缺口。该历史单不再投递，[自动接续自然验收](../../docs/g8-project-patrol-prompt.md#普通单自动接续)另计。

**Todo（仅在继续登记时）** 由有权人明确是否允许同版 B 作为 C053 后续四轮样板办理一次代表轮资格登记，再由独立岗核源、负责人复核。此前 P025、P027、P030、P032 及 `9517ceed` 保持停领。不重复确认已采纳的听感。

## 2026-12-17 P023 一次登记补证

[原件定位](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28468-8561-7e05-8b94-41611c90cc40)与[运维独立比对](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2846b-0cff-7ab1-9d4f-9d45982a5adc)已在原授权范围留痕，序号 714、716。[负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2846c-7b8e-7805-9db0-202a30d8e361)认可字节、先后、对象、用途及一次上限。仅限同版 B 的 C053 声线节奏样板登记一次。当前可查会话未见其后撤销，主库留痕连续且无撤销信号。不能将维护端转述或会话角色用作本人原生签认。保留旧批准来源及原额度，未写放行核验。后续仅补原答复与有权身份的可信关联，无需重问业务意愿。

[同版质量复核](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2846b-ac4e-7e91-bd32-b90f7da013db)未签认实读及全部 11 项。原岗只对既有附件归档，[单行 ASR 来源](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28470-2c52-77b0-8ec8-c05e3817c2ef) r1 已核作者、原生 Run、正文、175200 帧及原文件摘要，实际转写保留“但”。腾讯绑定仅新增该质量来源，三份配置摘要均为 4a5f169b，备份 guard-asr.PpTjBu73。不得追溯作为旧审查当时已有的依据。待能证明真实实读与各项结论后由独审岗按当前时序处置，再由主责正式采用。尚无合格 review、adoption、clearance 组合，0 票、0 登记、余 1。不得为补证重放生产。

## 一次样板登记闭环

2026-12-17 北京时间。本节更新前文的待核、停登记状态，仅覆盖同一 P023 修复版 B、C053 后续四轮的声线和节奏参考。没有授权后续录音、额度领用、返工或发布。

| 环节 | 实证与判断 |
| --- | --- |
| 决定与身份 | [原委托](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28468-8561-7e05-8b94-41611c90cc40)定位原问题和简答。[本人确认](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28473-119f-7c10-8715-94e5c726e3a1)为原生顶层评论，按定向身份核对请求、唯一匹配文字、账号和随后应答关联。未伪造父链，也未重问决定 |
| 独立核源 | [运维补核](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28475-08e4-7c47-9998-9883b0ec045d)完成，管理员复核主库连续性与撤销记录。原逻辑授权实例未变，sources 以本人确认作为授权来源，原问答关联与运维回件按原 ID、作者、r1 及原文摘要绑定。旧装配决定继续留作历史引用 |
| 独审与采用 | [同版独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a283ad-fb47-7b13-9d55-f4d5c7b72af3)后，由现任负责人[限定采用](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28473-79f5-7aba-808d-1c8345626c2e)。仅就指定样板无实质未决异议。未证明实读 28 字，未签终听或正式接缝 |
| 原生挑战 | [第一次](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2847b-9e1d-7155-8bf5-f064e082c843)因评论触发 Run 不允许顶层注记而止，主库 0 票。改沿真实触发评论回复，当前 Run 01a2847c-8c51-746b-8b83-414358ab7263，clearance 01a2847d-2a0c-757d-a861-6da7ec19e550。变更序号 70 时管理员人工关联三份引用与运维回件，未直接写执行结果 |
| 真实登记 | 22:53:32.992，执行号 96e71fb8-4f09-527b-a671-f9d00bf1c5dd，representative.register，c053_representative_only，B 摘要 42b97b33…，[原负责人回程](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2847e-acfb-7c96-93ce-d3c4e5d0e381)与 Guard 主库、云端执行回执一致。registered，1 张已消费票、1 笔登记，剩余 1→0。四槽与 9517ceed 停领 |
| 后续自动化 | c117486 自动关联在上述实单后发布。已登记只查回执。人工判断保留给核源人和采用人，受信原件绑定后取消逐笔手工入表、定时等待和额外管理员回帖。未对实单重放 |

首次未签票时旧 receipt 在身份校验后查无对应行返回 NULL，服务将无结果映射为 403，客户端所有非 200 都报 PermissionError。此路径复现并已修复，历史请求没有单独 HTTP 跟踪号。现行原生入口区分 not_registered、not_readable、unknown。后续评论会轮换挑战，当前查询与历史执行回执分别解释。

隔离库演练旧唯一约束升级及重复迁移，8 项登记与 2 项受管动作测试通过，含同版限用途、排版差异、错绑、过期、换 Run 同号续票、原票拒绝、并发单次扣额、停用核源岗、撤销、断链及回执丢失恢复。腾讯仅重启 Guard，备份 /var/backups/guard-auto.BMEQMUN9，原执行、核验、票据记录迁移前后逐行摘要一致。Mac 资格客户端备份 guard-auto-rBbKtRAr。未改 Windows 录音桥身份包。Todo 沿下一笔合法样本核自动关联与实际回程，不消耗本笔已用额度。

### 2026-12-17 原生答复与用途验收

上一轮 Multica Backend Cloud 1.0.21 发行 splugrel_6b23fa39c360819192e2cfd9e491f86b。网关 fd68c21 更新后，原连接沿 P023 执行号读到 registered、余额 0，诊断仅 quota_exhausted，current_attestation=absent 对应当前挑战。后续不重放本次业务。

原生 owner/admin 路径替代 11819c0 尚未部署的签名扩展。原外部签名导入器按原样保留。隔离库 37 条答复判例、14 项原生集成、8 项既有登记、2 项写者集成通过。原生账户渠道为合成元数据，未分别以五种客户端写生产评论。原生角色校验和受管写者使用隔离 PostgreSQL，任务 API 可见性模拟。外部动作以测试回调代替实际生产。封面领用、单候选采用、L3 发布验证登记后重放拒绝，原生审批独审与暂停后拒绝另验。选择与反馈走检查点保存和读回，封面接续的原件校验与结果映射用隔离数据测试。真实 DS v1 应用路由和临时数据库验证 200、重启同号 200、跨项目 403、改修订 200，模拟供应商共两次。Todo 沿真实合法新样本补六类运行、语义模型、独审后写者回程及跨宿主核对。原件缺失、无受管写者、实例未采集不能凭策略补判。

### 原生来源上线与六类接续实证

- 腾讯 Guard d8efb74 已部署，仅 cloud-work 启用工作区原生策略，既有专项卡排除。备份 /var/backups/guard-native.mjKym2Rn。主库 855 条迁移核对一致，三条新留痕触发器指纹吻合。已有 1 笔登记，新增自动绑定 0，故障记录 0。切换前后核对原授权、来源、短票、执行、核验记录摘要一致。证书通过，错误 Bearer 返回 403。看板及 Guard 均运行。回退时先冻结新入口，保留用量和新留痕，按[运维步骤](operations.md#原生资格登记)核对后恢复。
- Mac 客户端 d8efb74、4fcf73e 已安装，备份 guard-native-backup.5fw4oiE7。共享生产引擎 ac998798 已 stage、enable、verify，音频 17、封面 1、两类 outbox 0、槽账空。恢复时保留受管写者，禁止切 legacy。凡人 b537fa0 的整集脚本在 Mac 工作副本，19 项工作流测试通过。封面 30 项、选择反馈 3 项通过。
- 另跑 test_native_business.py 三例。样板采用用合成原件及独审核 nonce、执行号、重放和 writer_returned，模拟签名及外部效果。封面接续用原生隔离库读取，核现有交接、暂缓、拒绝、限次和撤权，只回传状态。整集验收使用凡人新工作流和临时 SQLite，缺权拒绝，同版签认后核真实检查点、同号回执及余量零。仅隔离环境，未替换 Windows 运行包。审批、选择、反馈、暂停四类由 test_native_sources.py 分别核绑定、检查点读回、反馈证据和签票后拒绝。选择与反馈不自动应用到生产。
- Decision Service 真实模型仅使用原本地 MCP 的 decision-service-smoke 测试项目。合成问答经 check_live_intent.py 生成 choice，recall=skip。暂缓 1a4ff15a-789e-4534-9204-594db82e29d2、限定 82f22430-427b-4f2d-9eb0-6a531976eea0、未决 6b4ddf60-12d4-417b-a5b3-9fa6dfb9654a。三条均 complete、各一次 attempt，首例同号复用。按 v1 原号读回复核摘要及候选，将已验标签回灌，不授执行权。原生测试问答为合成输入，测试桥使用专属非 UUID 项目，正式客户端的 UUID 项目校验保持不变。Todo 实际岗位在获准项目、同一权限下走真实复杂答复与回程，核完整原件与调用范围。未替业务开户或开通新许可。
- 实际动作与旁路详见[入口矩阵](fanren-chain.md#原生答复与实际写者)。新授权实例通过受管 Run 解析，既有云端列表和看板显示范围仍须按真实新实例单独核证。

## 受管写入与加载优化

2026-12-18，Multica b5d4144，凡人 4c89229、1ff9fcb。腾讯升级前无有效未消费短票。备份 /var/backups/guard-23.rRkhc1y0、Mac guard-attest.AgJ7Fn8k、Win 用户目录 win-native-24/before-episode.zip 与 before-skills.zip。退回时先停受影响写者，恢复只读核对和原用量，禁止把旧工作流、旧票或归档直接恢复成可执行入口。

腾讯兼容检查 855 条迁移、原登记一笔、当前无新增运行授权。两组 PostgreSQL 隔离回归 14 项原生来源、8 项登记、2 项外部写者。冻结 6 项、封面 35 项、历史依赖与退役 3 项，凡人套件 122 项通过。Windows 独立跑封面 5 项、整集 19 项。前者使用模拟 Guard 与临时文件，后者覆盖底层 decide 直接拒绝和受管提交。SSH 无原生任务的检查返回 missing_native_run。已验运维身份只限原 CLOU-172。当前 CLOU-115、121、122 均为 Mac 负责人，148 在审核，169 在积压。未为了验收改派、重开已核收卡或转用 Mac 凭据。Todo 沿实际 Windows 生产岗位的下一笔合法 Run，核 scope、当前凭据和隔离资源下的直调拒绝、撤销与回程。共享模型 ACL、手工直写和新冻结贯穿制作未验，不计入已强制。

### 性能口径

按 UTF-8 字节计算仓库主文件，比较 multica-4-dot 180b17b 与 b5d4144，fanren-work b537fa0 与 4c89229。仅计算默认加载，低频操作文件按需读，不把压缩比例当运行时提速。

| Skill | 之前 | 之后 |
| --- | ---: | ---: |
| workspace-coordination | 33497 | 4298 |
| multica-backend | 12467 | 7458 |
| authorization-guard | 11547 | 5127 |
| 云端 multica-dot | 21735 | 6967 |
| qwen-tts-skill | 29526 | 5342 |
| 说书 | 29478 | 3693 |
| 合计 | 138250 | 32885 |

平台说书版保留独立回程规则和已安装参考位置，4355 字节。明确答复走一次 reply_intent，由同一响应返回原生 actor，移除前置 resolve。复杂判断后仍重读，受管写者保留 prepare 和 consume。隔离 PostgreSQL 的 test_reply_roundtrips 交替测各 5 次，基线额外解析身份，客户端请求 2→1，中位 388.1→256.9 ms。含 docker exec 与 psql，原生 API 可见性模拟，不代表线上延迟。冻结查询按父线程取件，不再默认遍历全卡。封面采用复用同轮解析结果，执行前仍复核原件及授权。

## 2026-12-18 答复分流和 Windows 切换

腾讯 Guard 2a4400e 修复 reply_intent 在 HTTP 分流时被错误要求 scope。真实客户端经 TLS、Handler 和隔离 PostgreSQL 跑 19 项。身份、原生 API 和外部写者用隔离样本。线上无效身份现被鉴权拒绝。备份位于腾讯 /var/backups/guard-http.YzC0bDht。异常停相关动作，禁止绕过重验。Mac 和 Windows 两个安装目录均已更新答复客户端，Windows 两处导入检查通过。

| 场景 | 隔离入口与下游证据 | 边界 |
| --- | --- | --- |
| approval | 原生问答、绑定、准备和消费，重复领用及撤销回归 | 真实权限在写入前重核 |
| choice | 原题方案二、采用第二种和 B 比较自然，就用 B，按冻结候选写 checkpoint | 原号复用，不自动执行 |
| adoption | sample.adopt 通过受管写者，模拟签名与写入各一次，writer_returned、余额 0 | 不等于新录音许可 |
| feedback | 完整清晰及带尾音说明的反馈按原问答入账 | 未明条件留待核实，不改签通过 |
| stop | 先不要执行优先，准备后暂停阻断消费 | 不从前半句推定批准 |
| continuation | 封面 inspect_continuation 收到“按你的建议继续推进”查原回执，拒绝、暂停和限定分别处置 | 仅核原账，无新增授权 |

先前四笔真实模型测试只证明隔离调用。本轮未重复调用真实供应商。Todo 有权自然 Run 贯穿原生答复、复杂语义和业务回程。P023 原号 96e71fb8-4f09-527b-a671-f9d00bf1c5dd 只读核账，一笔登记，余额 0。

Windows 与 Mac 见[切换清单](windows-audio.md)。f720018 配合凡人 346573c、a3efec6。音频 104 项、监督器 5 项、配置与并发 6 项、看板 9 项、Skill 契约 2 项通过。并发使用真实临时 SQLite 和隔离许可，生成使用模拟模型。Mac 隔离切换演练通过，线上禁止切回旧写者。Windows 无监督器挑战直接进入 worker 被拒，随后 11 笔原回执不变。Mac 另删 3 份含旧 Win 入口的回退程序，仅留摘要。腾讯 board 容器读回 coverage.json e1e1e3b3，语音仍标部分接入。Todo 获权浏览器读回与 Windows 原生生产岗验证。

## 2026-12-18 Windows 隔离验收回执

[工程卡 CLOU-174](http://10.207.56.3:3000/cloud-work/issues/CLOU-174) 经负责人核收后完成，在途 0。[岗位、模型权限、回程与未验项](windows-audio.md#windows-资源边界与复验) 按工程样本记录。录音生产仍部分接入，独立批次入口未知。

- cf5d30f 与凡人 5a6ff2c 已推送。Windows DSH 启动器 89b6e65e，ACL 工具 fdb499ae，三处目录读回一致。复验 DSH 10、音频 104、看板 9、Skill 契约 2 项通过。腾讯 board 读回 ff7200ce。
- 平台原 ID 更新 Guard r19、后端 r64、Qwen r64，启用岗位分别 3、9、1。核 19 岗挂载及附件无变化。Mac 直连超时后用腾讯 SSH 临时本机转发访问同一实例，已关闭。Windows 项目副本核 Qwen 主文件及四份参考。云端插件无包改动，本机 1.0.24 缓存主文件与仓库一致，云端新会话沿已有验收，不重派。

## 云端 Dot 1.0.24 回执及增量修复

云端实读 Multica 三份 Skill 文件与 233887e 相符，Decision Service 主文件与 68a683c 一致，实装发行号 UNKNOWN。隔离六类 HTTP Handler 200，负例 400/403/503，客户端 50/50，已确认不再因缺 scope 提前返回 400。工作班首轮 07:52:33，三路末页游标 127，168 卡、11 条 Web 意见、69 个登记、零补发。Todo 生产 HTTPS、SQL 至回程的完整自然样本，自动接续与完整 dot_poll 分别核验。未重复派工或改计划。

### 62ff027 增量发布

- 24/24 隔离 HTTPS 测试通过。真实客户端与 Handler、临时证书、独立 PostgreSQL 17 数据库和受限读角色，原生可见性与外部效果使用替身。首轮传整行触发列权限拒绝，改为必要字段。再现合法 r2 被 anchor_changed 拒绝后修正修订绑定，未放宽数据库权限。重复升级两遍。另验语义 4、真实 ASGI 路由配模拟供应商 1、决策检查点 4、封面 11、Skill 2 项。
- approval 从限定原问绑定、独审、签票到消费，合法编辑重新核验，旧票拒绝。choice 用 B、A 顺序选第二项得 A，结构化标签、名称、越界与重名另有 SQL 测试。adoption 使用隔离单次签名与写者回执。feedback 混合反馈分项入账并重读。stop 同卡两笔只撤目标，重报返回同一序号，撤销后拒绝消费。continuation 先核原反馈或封面交接，在原号记核账结果，未触发交付生产。详见[规则和查询](operations.md#原题和修订)。
- 腾讯备份 /var/backups/guard-replies.mxucZK64，升级时有效未消费票 0。生产 Guard 代码 0497abe3、66b8e9bd，数据库工作区触发器指纹差异 0，故障记录 0，唯一登记与变更计数未变。验证证书后用无效身份发六类诊断及 stop_receipt 均 403。在线 SQL 仅用常量验证乱序及混合反馈。未造生产问答、回执或撤销，未重放 P023。
- Mac 活动生产包 437b9ffb，前版 ec36efbb，切换时两个回程队列为空，隔离相邻回退和再启用通过。Mac 决策检查点及两处 Win 客户端已读回。Win 两处 stop-receipt 帮助可用。按[升级手册](operations.md)停写恢复，保留历史和撤销，不回滚用量。
- Todo 真实岗位自然问答从 HTTPS 到业务回程、获准项目的复杂语义真实推理及云端 1.0.25 实载。先前四笔模型回执不作本轮端到端通过证明。

### cbb7fa9 条件接续

[受管入口与恢复](operations.md#条件满足后续办)。原生主责 Run 调用 continuation 时，只有原题明确冻结的 CONTINUE/1 能从核账进入 qualification.register。前置支持选择命中同版候选和同版全正向反馈。无明确动作、仅核封面交接、混合反馈、其他受保护动作不自动执行。没有新增监听器、派工、信箱写入或 T5 回报权限。

- 28/28 隔离 HTTPS 回归。两种前置均经过实际客户端、Guard Handler、隔离 PostgreSQL 17 的同号登记、消费和回执。注入消费响应丢失与回帖响应丢失，重入各保留一次登记、一次原卡回报。注册前已撤销、准备后条件改版均为零登记。身份、可见性和原生评论 API 用替身，回帖写入隔离评论表，未连接生产业务。
- Decision Service 虚拟环境下决策流程 73/73，包含四并发八次回程及新 Run 复读、错对象和非许可动作拒绝。语义测试 4、Skill 契约 2 项通过。跨班并发回程与 Guard 竞争消费分别验证，未模拟多台宿主同时运行同一负责人。
- Mac 主责 reply.py 49fae592，reply_client.py ea152cbf、native_qualification.py 44da46fc 与两处 Win 安装及腾讯源文件匹配。Mac 已读回 --plan、--read 帮助。腾讯沿用原生签票与消费服务，无数据库或服务端接口变更。恢复只切客户端并核原号。
- Todo 原生负责人真实 Run、有效既有授权和适用链路的自然回程，云端新会话实载。未重放 P023，不以隔离写入宣告业务完成。

## 2026-12-18 固定动作续办与负责人核收

工程 cc2f34e、凡人 e9b9b48。[适用边界](fanren-chain.md#条件接续实际范围)和[回程命令](operations.md#受管写者及最终回程)。

31/31 隔离 HTTPS 测试通过。共用真实客户端、处理器、PostgreSQL 17、票据、独审、撤销及检查点。原生身份可见性和评论 API 使用替身，核收结论由测试输入明确提供。原号资格登记与四个固定外部动作均核对单次消费、结果回读、未核收等待、具名审核评论和最终回程的同号读回。故意丢失写者报告响应与评论响应，复跑未重复消费或发送。

| 动作 | 实际下游与边界 |
| --- | --- |
| qualification.register | 隔离真实登记，双前置、撤销、条件变化、丢响应。未触碰历史 representative.register |
| artifact.freeze | 真实冻结逻辑、附件字节校验和隔离评论表回读，原生文件下载及发帖接口替代 |
| sample.adopt | 隔离挑战、签名与装配状态替身，另测真实选版编排、丢回执和索引复读条件，未运行真实 Windows 采用 |
| cover.adopt | 临时目录实际索引和 PNG 读取，模拟原卡、设计师交件与 Windows 路径。现任负责人无本机 Windows Run |
| episode.accept | 凡人工作流临时 SQLite 落账、成品摘要与 FINISHED 回读，无正式验收 |

另验 73 项决策流程、104 项音频、6 项专用写者、4 项原生核收、2 项逐动作边界、9 项看板及 2 项 Skill。并发回程、跨 Run 补账、未知状态和条件变化按共享逻辑隔离验证，没有将每个宿主逐一做生产竞争测试。

- Mac 原子启用 ad10744f，前版 437b9ffb。切换时回程队列与槽位为空。加载样板模块并校验整包，冻结和整集适配已导入。Win 角色包 4ab61169，双卡只读无模型和音频写入。三处权限边界保持。前一受管包移出活动目录，归档 retired-guard-10c027b3.zip 摘要 575bd20e0abe。Win 本机入口已验 CLI 和封面模块加载，未借用 Mac 身份。
- 腾讯 Guard 客户端文件 ff361523，board 容器清单 c8c1b7d9，原执行 1、故障 0。服务端协议不变。发生不兼容停新，按原执行号及原卡核账，优先恢复匹配的受管客户端和选择器。禁止降级旧写者、清空回执或重置额度。
- Todo 新会话实载、合法自然样本及跨人换任交接。当前实现限负责人同时为执行人，复用该 Run，等待其实际判断。未支持跨人自动授予或转移权限、跨通道送达证明及无人值守代签。

## 2026-12-18 跨岗接续与核收

[实现 3c2271b](https://github.com/CF-FE/multica-4-dot/commit/3c2271b) · [凡人 6f746cb](https://github.com/CF-FE/fanren-work/commit/6f746cb) · [操作与恢复](operations.md#跨岗接续与核收)

负责人本人执行沿原 Run。跨岗由当前负责人复核原请求与条件，在原帖定向交给已获权的原卡承办人。route_check 仅读取，不能代领。执行岗重核委派与写入条件，取得实际效果证据后交还。负责人核原派发、授权和结果并作出具名判断，程序将该判断沿原帖回传原答复人。原生评论触发的岗位须调用对应 CLI。程序不代签，原帖读回不证明请求人已阅。

| 动作 | 隔离证据 | 生产边界 |
| --- | --- | --- |
| cover.claim | 原生问答与 Guard HTTPS、真实临时 SQLite 槽位、回件及核收。模拟 CLI 与宿主前置 | Mac 仅设计师 layout，须有原派发，未领用 |
| recording.claim + recording.produce | 父子分别消费各一次，模拟写后断连，同号重入仅对账、回程 | Windows 本机角色包、同一 Run、资源窗口。未运行模型 |
| recording.claim + recording.rework | 独立返工授权，父子各一次，复读检查点与回程 | 仅受管角色返工，交互语速桥不转交凭据 |
| cover.adopt | 共用委派入口，沿用 Windows 索引隔离验证 | 未单独跑跨岗全程，无正式采用 |

腾讯临时 PostgreSQL、隔离 HTTPS 与合成任务身份全套 35 项通过。追加原派发摘要与检查点校验后重跑 CrossHTTP 4 项通过。覆盖无权、在途、换任、撤销、错检查点、重复调用及回包丢失。正例原号均只出现一份派发、结果、具名判断及最终回程。Multica CLI 和通知用替身，音频用模拟写者与产物，独立检查子进程消费后同号同任务约束。另跑决策流程 73、跨岗和写者等 20、音频 104、封面 35、看板服务 9 项通过。Mac 相邻版本切换与恢复演练通过。

- 腾讯备份 /var/backups/guard-replies.QsEwtw9q。容器 authority.py 8b9f745b、native.py ea1e7d06。TLS 下无效任务身份返回 403。原执行仍 1、故障 0，未重放 P023。看板清单 5133fdc2 已在容器读回，未上调覆盖等级。
- Mac 从 ad10744f 切换至 a3988dd8，队列与槽位为空，封面模块可加载。Win b83b3331 为唯一活动角色包，三处 ACL 复验 sealed，17 个旧成员按 .retired 归档，摘要 fa59de08。双卡只读 1746bd30、4899b78b，未加载模型或写音频。Win 核实部署及导入使用管理通道，未模拟生产岗身份。
- 恢复时先停新派发，核原号、在途、父领用与实际输出。恢复匹配服务和受管客户端，按原检查点补核收及回程。若不能证明结果，保留 pending，不回退旧直调、不清账或解禁。

### 1.0.28 工程收口与自然观察

**2026-12-18 按已验证范围结项，转入原巡查自然观察。** [云端 Dot 新会话回执](../../plugin/README.md#1028-跨岗接续)已补齐随包实读。未发现本版新增业务阻塞。上述 35 项隔离联测及其中 4 项复跑支持工程验收，生产全链路稳定性仍待自然样本。

| 核验对象 | 结论与证据 |
| --- | --- |
| 跨岗回程 | 隔离 PASS。缺负责人判断时停在 `awaiting_review`，不得代签。[CLOU-174 岗位回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-174#comment-01a28682-ba87-70aa-a530-8685870f1c24)和[负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-174#comment-01a28682-f9a8-7eed-9564-d2b1f8ba6096)只证明工程隔离验收，未执行生产录音。 |
| 线上强制验权 | UNKNOWN。云端策略查询未能证明九个入口在实际写入前都强制验权。只读调用成功不提高入口覆盖等级，也不能据此断定未启用。 |
| [P023 历史回归](#一次样板登记闭环) | PASS。原号仅一笔 `registered`，余量 0，仅限 C053 声线与节奏样板，无后续生产许可。 |

#### Todo · 随自然业务核验

- [ ] 下一笔具备有效授权、必要独审、承办人及资源窗口的任务，沿同一原卡和执行号核齐专业岗实际 Run、真实产物、负责人具名核收及向原请求方的最终回程四份证据。`returned` 证明原帖已读回，请求人是否已阅须另有证据。
- [ ] 按实际发生的动作分别核写入前 Guard 验权及同号执行回执，逐项更新[入口矩阵](fanren-chain.md)。封面正式采用尚缺单独的跨岗全程样本，不能用排版领用替代。
- [ ] Windows 录音及返工待[获权生产岗与合法任务](windows-audio.md#windows-资源边界与复验)齐备后核本机身份、父领用与子动作、真实产物及回程。当前无获授语音生产权限的 Windows 岗位。

不为补验临时放权、造单、重放历史登记或新增计划。仅在出现实际阻塞、缺陷、重大风险或明确新需求时重新评估工程改动。
