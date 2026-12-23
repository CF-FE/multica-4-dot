# Decision Service 引用与回执

**通用原则**　按项目、授权原件及修订关联执行号。Decision Service 只读引用，不拥有授权签发或续期权。迁移时复用原有证据和已用额度，不从旧引用创建第二笔许可。参见[一次切换](architecture.md#一次切换与退出条件)。

**当前对账样例**　凡人 CLOU-121 的 P023 代表轮资格登记沿用 [Multica 原批准评论](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278bd-bf16-77f3-b2f0-076000bea8b6)。外部引用的 decision_id 为评论 UUID。Guard 内部额度键与当前 scope 同号，引用端按受审配置校验，不重复计额。Guard 核对主库原件、作者、版本与摘要，执行前再次校验。独审、采用和异议核实另行核对。生产仅启用原生证据。Decision Service 建议、旧样板选择和引用镜像均无授权效力。

## 授权与学习分工

有权人的原生批准或可核验的[签名原件](signed-evidence.md) → Guard 唯一授权账本 → 受控动作与回执 → Decision Service 结果观察。Multica 负责身份、对象权限与原始工作流。L0/L1 走原生权限。两套授权中心会产生撤销先后和额度冲突，仅凭原生卡状态又无法把最终重验与登记放进同一事务。因此复用原件，集中执行。Guard 不可用只停受保护动作，决策召回不可用不影响原生许可。

Decision Service 按项目、场景和约束召回历史选择、依据、条件和反例。沿决定原号登记本次选择及可核验结果。Hindsight 复用已有项目 bank 和来源 ID，不把同一观察作为新事实重复沉淀。登记成功不计入实际业务效果。撤回建议不等于撤销许可，原件改变可能影响授权时先停后核。决定和许可各有稳定 ID，按需关联，没有前置决策服务调用要求。

## 接入与去重

Guard 的 sources 按范围绑定唯一 logical_id、唯一原始 source_id、证据版本和摘要。登记时固化 proof，不按后来版本回填历史。电子签名只是另一种原件输入。仅 Guard 运维可运行验证导入器。G8 有权经办时沿原审批请求登记答复；原生经办凭据不能证明答复人已签署。当前 Codex 简答和 Dot 连接均未提供可验证的个人签名。保留原问题与答复 ID，沿已授权渠道补核原件。无权自行配置签发人。现有业务许可复用，不因换端重问。

腾讯安装前确认没有旧 decision_authority schema 或旧导入器，原生 P023 票据与登记均为零。旧方案只在隔离库验证。历史升级使用[旧版一次性脚本](https://github.com/CF-FE/multica-4-dot/blob/f7c6a8b/authorization/upgrade-sources.sh)，当前按运维手册升级，先备份，停登记写者，升级原有函数，保持评论留痕与额度。若发现历史授予或旧写口，先冻结、备份和对账，未确认已用额度和撤销状态前不得启用新绑定。回退优先停 Guard 并保留完整账本，不能通过启动旧写者绕过新版约束。

## 一致性和恢复

撤销与执行在同一原生主库串行判定。评论变化使旧核验失效，明确撤销、歧义和留痕断链阻止登记。核验档案撤回与消费争用同一行，冲突拒绝。只有受控登记和额度扣减在同一事务。实际录音、封存和发布均未接入。

jp-vps 上的 `multica-guard-reference.timer` 每轮结束约五分钟后重新读一次腾讯固定范围的当前引用和全部已登记执行号，本期最多一个。由 [专用读取入口](../reference.py) 核独立服务身份，使用 [同一数据库快照](../reference.sql)。不传评论、原始票据或任务令牌。仅保留项目绑定、原始 ID、版本、来源摘要、观察时间、变更序号和登记事实。换任保留原执行者及历史登记，阻断旧绑定。未采集只读诊断和准备过程，查票据状态沿 Guard 原执行号。

普通 Decision Service MCP 使用 get_v2_guard_reference，传项目号和原批准评论 UUID（source_id）。v1 get_decision 仅查原调用方的求值记录，v2 get_v2_registration 仅查登记。历史结果按场景调用 list_v2_decision_outcomes，再按登记号与观察修订号调用 get_v2_decision_outcome。[查询契约](https://github.com/CF-FE/decision-service/blob/1736cb7/docs/api-contract.md#mcp-只读召回与查询边界)。

Decision Service 项目读者可查询 GET /v2/projects/{project_id}/guard-references/{decision_id}。核 observed_at 与 sequence。review_required 仍需业务证据，blocked 表示存在阻断或待核信号，unknown 表示连续性等未证实。registered 只表示资格登记。未返回原号时状态未知。超时、丢包、服务恢复或乱序时只重拉快照并按原执行号对账。镜像不可用不影响原生撤销，不阻塞无关任务。

## 部署与回退

2026-12-23 起，在 **jp-vps** 维护同步器和生产账本。Vultr 同名定时器停用并禁用。网关与同步器共用腾讯的公开证书，独立读取凭据按各自身份保管。同步器直接导入本机 SQLite，公网转发不会替它切换账本。

1. 腾讯 /opt/multica-guard/code 增加 reference.py，首次安装执行 reference.sql，配置独立只读密钥 /etc/multica-guard/reference.key。已有安装在备份后仅应用该函数和代码。确认任务身份、看板账号和 G8 无读取此密钥的权限。
2. jp-vps 部署已支持 guard_import 的 Decision Service 后，将对应密钥经受控通道放入 /etc/decision-service/guard-reference.key，仅 root 可读。公开证书沿用 /opt/multica-backend/guard.pem。在 /opt/multica-guard-reference 放 `sync_reference.py` 和受控的 `reference.json`，安装同名 service 与 timer 至 /etc/systemd/system。
3. systemctl daemon-reload 后先启动 multica-guard-reference.service。读回原项目、原决定、序号、状态和登记数，再启动并启用 multica-guard-reference.timer。失败检查凭据、固定证书、原生范围及版本。恢复只重启同步服务。
4. 回退先停用 timer，等待当前同步结束。核实目标机持有最新账本、引用范围与受限只读身份，再启用唯一同步器。保持历史引用和原执行号，不能重开旧票或重做业务。旧凭据与权限的撤销另行处理。

迁移时发现旧 timer 虽报告 `stored`，实际更新的是 Vultr 旧库。切换后 12:05、12:10（北京时间）JP 连续两轮成功，生产库 `observed_at` 前移，原修订 1、序号 120、唯一执行记录均未改变。未触发业务动作。复验时核查以下状态，再按上文的原决定号核生产引用。

```sh
ssh jp-vps 'systemctl list-timers multica-guard-reference.timer; systemctl show multica-guard-reference.service -p Result -p ExecMainExitTimestamp'
ssh vps-herdr 'systemctl show multica-guard-reference.timer -p ActiveState -p UnitFileState'
```

## P028 跨岗位历史引用

使用已获准的 get_v2_registration(project_id, registration_id, revision) 查询指定修订。Decision Service 877c17e 只沿服务端已经关联的 v1 决定号、请求号、原生产者、项目、对象和候选核证。linked_decision 仅返回决定号、状态、建议类型和 grants_execution=false。无引用或无法核实时不能补造关联。get_decision 仍按原调用域读取，不开放全局跨岗位检索。

2026-12-17 普通云端实读登记 01bc7e63-9eb4-5dc1-8adf-4e68f9c74aad。r1 没有该关联，r6 返回 4af69e44-0319-45bf-8f52-1ca0e774053f 的 complete、suggested 摘要。v1 直接读仍为 not_found，错项目为 forbidden_scope。get_v2_decision_outcome 的 not_met 针对登记 r2，观察本身是 r1。禁止用它推定登记 r6 的结果。

2026-12-17 晚间，P023 另有一次限定登记决定。Decision Service 仍沿原装配决定 UUID 观察同一逻辑实例的执行结果。Guard 的授权来源按当前 sources.source_id 核原生身份确认、原问答关联和独立核源记录。决策镜像引用与授权来源分别使用，不从旧决定重新计算许可或额度。
