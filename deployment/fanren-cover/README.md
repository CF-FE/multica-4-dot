# 凡人封面返修接续

> 2026-12-11 起，mac-work 三个入口的发布、验证和回退统一按[通用生产任务接续引擎](../production_cycle/README.md)操作。业务停新、核账和执行端约束继续有效。

[工程卡 CLOU-165](http://10.207.56.3:3000/cloud-work/issues/CLOU-165) 属于原 fanren-work 项目。沿原登记器、视觉设计师和独立质量岗工作。视频接入列为 TODO，当前不启用。详见[岗位入口和原件格式](https://github.com/CF-FE/fanren-work/blob/main/skills/fanren-yanyi-storytelling/references/15-series-cover-consistency.md#同一封面按已批准额度接续)。

## 执行与授权

Mac 原入口为 `~/.config/decision-service/fanren-cover/run`，新命令为同目录的 `cover-cycle`。仅接续启用边界后新建、以同一原卡和起始评论登记的自然单元。保留原项目、原简报、单元、目标、标准、审批对象、工作方法和总轮数。名额绑定在原提案上，每一个新的独审退件至多交一个候选。默认无额度。仅凭退件或业务卡的工程部署委托不能制图。

- 首次由负责人通过 propose 产生一份可读的冻结提案。授权来自现任工作区批准人对原提案的直接明确回件，或沿原项目正式批准入口核到的同一 G8 回执。两条通道按提案择一。私批模式仅输出原请求入参，由原经办人按已获准的项目入口开立。没有读写权限时保持待核。未核实的散文、历史授权和音频授权不能自动导入。批准人直接回复提案「撤回」可停新。
- 初次收到批准后由负责人的原生 Run 调用 resume。后续 record、pilot-observe、pilot-flush 和指明登记的 flush 成功后自动调用 after。只处理当前 not_met 观测。其他场景直接退出。原结果、原参与人、准备、返修目标、同组 PNG、核验摘要及上轮交件均须匹配。旧登记和未接入的业务按原流程办理。未形成独立结论时继续补证，不占新额度。
- 负责人在线读取 Decision Service。设计师没有独立项目令牌，只在原定向交办 Run 内从原帖、宿主账和同版核验证据领用。G8 的正式答复由负责人派发时读回并封存摘要，设计师不借用其身份。设计师领用时再次检查原帖撤回、当前工作区批准人、同版材料、最新本地观测及停新开关。服务端如有未同步变动，先在原提案声明停新或使用本机 stop-new，核清后再办。
- 设计师仅可在原条件满足并通过 claim 后领取 layout 本机排版工作，禁止调用制图模型。imagegen 的历史提案与回执可对账。独立制图工具尚未接入 cover.produce 最终验权，哪怕有提案回件也须停止新派发和领用，返回 blocked / cover_produce_writer_unavailable。不得改成 layout 后调用模型。账本强制限制派发和领用，无法拦截岗位绕过本入口直调工具。实际使用量仍核对 Run 工具回执。finish 复核原生产 Run 的交件、完整三图清单及摘要，再沿原卡交还负责人。尺寸、PNG 结构与摘要不证明视觉质量。新一版仍按原视觉和独审流程核图后登记，不提前填通过，不覆盖、采用或发布。
- 原登记器在新单元第一次登记后允许 prior_registration_id 指向同一个已确认的 pilot 前序。既有普通登记不补成 pilot。跨版核验使用原 version_link 和显式 pilot-observe。自动回收只读取本版。

## 封面领用验权

`cover-cycle claim` 先核原业务条件，再由 Slots.claim 在原领取事务内按 `cover.claim` 调用固定的 Guard 客户端。登记号对应 operation_id，目标版本对应 resource，原图摘要对应 version，同时绑定派工号、轮次及提案摘要。没有获准绑定、身份不符或服务不可用时保持 posted，不能用旧命令领取。已领后的回包丢失按原号核对，禁止再次生成。此处只控制领取，不能拦截直接使用原生制图工具，也不授予封面采用或发布权。

在 mac-work 暂停新领用，部署统一客户端及同版生产接续入口后，从仓库根目录执行 `python3 -IB deployment/fanren-cover/install_claim_guard.py`。脚本在 SQLite 写锁内核对 JSON 支持、备份原账并安装领取触发器，仅升级已知旧摘要 ed8bdc52，遇未知实现拒绝覆盖。再次执行核对已安装的同一触发器。触发器要求原账冻结的 plan.method 为 layout，旧版授权函数也不能直接领用 imagegen。触发器仅阻止旧程序直接更新 claimant，不能抵抗拥有账本任意写权限的进程。回退保留账本与触发器，仅用旧程序查询和补交现有成果，待修复并重新核验后再恢复领用。不要恢复旧备份覆盖已领记录。

## 断点与回退

原登记与结果仍由 source.sqlite3 和原服务维护。cover/slots.sqlite3 只保存交办与领用防重记录。创建时以 SQLite 写事务锁住前序、轮次和授权范围。同一来源重开只核账；发送前预留可重新核权并接回，进入发送后丢回包要先找同一条真实派发。无法确认外部写入时禁止换键重发。领用后丢应答不再给第二份额度。原设计师在同一触发下可用原交件和完全相同的清单补 finish。设计师停新后仍可交已有产物。不得清账恢复。

在原 Mac 用 `deployment/fanren-cover/install.py stop-new` 停止新派发，核所有未结派发和在途 Run，交齐回程。保留额度和音频原账。若新封面链仍依赖当前后继能力，仅停新。共享入口按[统一回退步骤](../production_cycle/README.md#发布和回退)操作。Skill 原修订附件备份在宿主 `cover/skill-22.before.md`。

## 验收与复跑

在原 Mac 的 multica-4-dot 仓库根目录先跑[共享发布检查](../production_cycle/README.md#发布和回退)。封面 `install.py` 仅保留 `stop-new` 和共享发行 `verify`。停新不撤回已领任务。复验在临时目录演练停新和跨版交件，最后从原宿主只读查状态。

```sh
../decision-service/.venv/bin/python -B -m unittest discover -s deployment/fanren-cover -p test_stop_new.py
../decision-service/.venv/bin/python -IB deployment/production_cycle/rehearse.py
~/.config/decision-service/fanren-cover/cover-cycle status
```

2026-12-11 北京时间 16:48 启用。准入时间下界为工程卡建立时刻 16:32:43，期间无封面 pilot 登记。启动器 33d01a3f，登记器 ad27ccfd，接续 6850b5bf，Skill xianxia-yanyi-storytelling 修订 23，仅更新 references/fanren/15-series-cover-consistency.md。实测两岗均 ready，原负责人历史读取 HTTP 200，设计师无项目身份。43 笔历史普通登记保持原样，新链登记、领用及待送均为 0。

隔离测试覆盖连续三版、并发、丢响应、错目标、撤回、超额、停新回程与回退。用 CLOU-125 候选 A 和 CLOU-123 旧交件的六张 PNG 只读核对。历史资产不计作新版本生产。本轮未生成新图。下一笔真实授权下核准原提案、真实制作次数、三图交件、同版验收及去重。

## 同一登记补证

已有单版制作委托，明确只允许原候选 revise，冻结目标时还没有成品和独审的自然封面，可由原负责人在交件后沿原号补证。本入口只记录已发生的事实。它不签发下一版授权，不核销制作额度，不把制作方案的采用解释为成品采用。常规初次登记及已有回执的原件仍走各自路径。

1. 先核原卡、未编辑的准备与采用、同版设计执行、同一条交件评论及其三图和分层源、原审核员同版 JSON、负责人重导回证。独审附件需指向原登记、执行及实图；当时没有含执行修订时保留 null 和说明。若已有正式验证正文先查现有回账。未实测的分项不得补成通过。
2. 负责人在原线程发一条新评论，注明范围、实测结论及限制。末尾独占一行 FANREN-ADR005，随后一个 JSON 对象。字段见 [WITNESS_FIELDS](supplement_evidence.py) 和 [122 原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26485-065e-7adc-a416-6da97ce8cbda)。负责人须实核来源、同源重导和系列依据，不能从客户输入直接采信。设计师、负责人、审核员必须各自具名。命令的两个参数依次是原登记 UUID 和该补证评论 UUID。
3. 负责人在本卡原生 Run 中先执行以下预检。核 ready、缺项为空、实际 outcome 与范围无误后，才以相同参数加 --apply。审核原件不符或结果不确定时保留原件，先核账。

```sh
root="$HOME/.config/decision-service/fanren-cover"
"$root/cover-evidence" "$registration" "$witness"
"$root/cover-evidence" "$registration" "$witness" --apply
```

4. r1 和原 target 只读保留。按原规则提交重新求值，唯一合法候选仍须为 revise。r2 使用受限补证请求，r3 记录原方案采用，r4 记录原审核节点，r5 记录原执行与结果。各节点使用原评论时间，补证另留真实接收时间。每步使用原 outbox 和服务端确认，只发送该登记。写者只有 outcome 读取和相应写入权限时，沿原冻结目标及每次写入返回的完整修订核对。若网络中断，按原评论和原登记重入；无权读全量登记时只允许同号同体重放，由服务端比对原回执。冲突、错版本或新证据停在核查，不改键。
5. 直接观测是单独回执。由原审核员依据原附件补同版 verification 正文，引用已确认的含执行修订和原结论，不重审或编辑旧帖。负责人沿原 result_report、run flush --registration-id 或 pilot-observe 核到 current、独审引用及结果。没有独立可用额度、新授权和有效提案时不得派发新一轮。

### 安装、复验与退出

已有 v1 入口的 Mac 宿主沿当前规则运行时和原登记升级。候选 v2 将通用的原评论、附件及字节校验和封面补证一起封装。迁移前核对原卡在途、原登记和 outbox，以下从 multica-4-dot 根目录执行。回放只读取生产原卡、原附件及 r1 资料，写入临时数据库，服务请求走内存模拟。回放包含丢确认、重复调用和变更证据拦截。

```sh
py=../decision-service/.venv/bin/python
"$py" -B -m unittest discover -s deployment/fanren-cover
"$py" -B -m unittest discover -s deployment/production_cycle -p test_evidence.py
"$py" -I -B deployment/fanren-cover/registrar/check.py
"$py" -I -B deployment/fanren-cover/replay_evidence.py eda0ab31-d0d0-5c58-851f-da7f88e2fb8f 01a26485-065e-7adc-a416-6da97ce8cbda
"$py" -I -B deployment/fanren-cover/install_evidence.py stage
"$py" -I -B deployment/fanren-cover/install_evidence.py activate
"$py" -I -B deployment/fanren-cover/install_evidence.py verify
```

`install` 是 `stage` 的兼容命令，准备候选及依赖探针。通过原件对照后执行 `activate`，一次替换正式 `cover-evidence` 启动文件，原参数和读写方式沿用。核 `verify` 的活动目录、摘要及启用状态。v1 和 v2 共用 v1 下的每登记锁，已有进程可沿加载的版本结束。生产仍由原负责人和原 outbox 收发。

发现迁移异常后执行 `rollback` 恢复原 v1 入口，再核原号和待送。只需停止新调用时用 `stop`。回退保留实施当时的启停状态。候选、原 v1 源文件及锁、共享规则和账本均保留。与通用引擎的安装及回退分别办理。

### CLOU-122 回账实测

12 月 11 日北京时间 18:04:55–18:04:57，原登记 `eda0ab31-d0d0-5c58-851f-da7f88e2fb8f` 递增至 r5。服务端复核 r1 仍含七项缺证，target 仍冻结在 r1。r2 新增同版凭据，r3 采用 revise 方案，r4 关联 17:25:51 原审核节点，r5 记录 17:10:59 原执行及 not_met。首次预检读全量登记返回 403，已改用原有权限读 outcome，未扩大授权。

[原审核员补充引用](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26492-6a5d-7570-b892-d43bde9cf420) 和 [负责人结果报告](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26492-de6d-7aaa-bf34-12fd8758811e) 均指向 r5 与原执行。直接观测 revision 1 返回 current=true、duplicate=false、not_met，云端仅有一条，引用原独审附件。该观测没有额外的 report_source 签名归因，报告作者按原卡查证。登记待送与观测待送均为零。引擎返回 no_proposal，未发起下一轮。r13 的 JPEG 首读未达标；无损首读仍待核；内部装配保留 r12。
