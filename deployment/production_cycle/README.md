# 通用生产任务接续引擎

[工程验收 CLOU-166](http://10.207.56.3:3000/cloud-work/issues/CLOU-166) 沿用 fanren-work 的 [音频](../fanren-audio/README.md) 和 [封面](../fanren-cover/README.md) 登记、岗位、授权及业务卡。视频为 TODO，未注册入口。

## 正常使用

音频正式采用、分段认领和整集恢复按[角色接续手册](../fanren-audio/role-scopes.md)执行。

负责人和执行者仍用 mac-work 的原命令。原登记器成功处理 record、pilot-observe、pilot-flush 或带 --registration-id 的 flush 后，按本机登记快照的工作区、项目、自然样本及场景选择一个适配器。未知登记、视频和范围外事件跳过。接续诊断进 stderr，原登记命令的输出和退出码保留。没有新增轮询或发送方。

- 音频沿 audio-cycle after、renew、resume、inspect。重录前先查历史，再试停顿修复，见[原件验证和听核](../fanren-audio/README.md#停顿修复与自动转听)。沿用原卡原槽的有效票、负责人演绎调整、原 GPU0 窗、Mac 锁和 Windows 认领。原 Job、回程和 WAV 独审按[音频指引](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/references/v2-audio-continuation.md)办理。
- 封面沿 cover-cycle propose、resume、claim、finish、inspect。同版独审确认为未达标并核到有效提案、额度后才续派。设计师原 Run 领用，按[封面指引](https://github.com/CF-FE/fanren-work/blob/main/skills/fanren-yanyi-storytelling/references/15-series-cover-consistency.md#同一封面按已批准额度接续)交三张同版 PNG。额度约束到派发和领用，实际生成调用次数另核工具记录。
- 登记成功但接续失败，先在原 Run 读原号、原线程、未结账及回执。原入口 after 仅在核明原受理情况后恢复。已有提交标记或发送状态不明时禁止改号重派。停新后保留原已领任务的交件与对账。迁移不改变采用、装配、发布或付费权限。

## 为什么保留两个执行端

只把两条命令放在一个启动器里，仍需在两个地方修复派发和恢复。强制合并扣额账又要搬迁 Windows 的真实 Job 认领和 Mac 的评论认领，丢失原子约束会产生重复消耗。这里统一控制顺序，保留现有权威账。没有迁表和双写。

共用模块负责当前原卡与 Run、父评论范围、唯一后继、当前未达标观测、原生调用与只读服务访问。engine.dispatch_once 先查既有结果，再核同源许可与正整数额度、预留、单次提交、核回执。授权内容由适配器沿原受信来源核实。Hold 在等待、缺提案或竞争失败时停止派发。提交出错只允许回查，禁止循环重试。

| 适配器 | 预留及最终防重 | 未知时的恢复 |
| --- | --- | --- |
| AudioDispatch | 同槽单次票、原派发标记和 Win 原键 | 查 Win 原登记、槽和 Job，未认领但已有标记时仍需核账 |
| 封面 Host | 旧 slots.sqlite3 中原图、授权、轮次及 sending 条件更新 | intent 可重新核权，sending 只认原帖，已领用沿原 claim 交件 |

后续适配器实现 engine.Adapter，补可信场景、独立证据校验及并发和中断演练。不得从业务输入导入模块或授予权限。

## 发布和回退

音频、封面和登记器共用一个版本指针。按[现行发布与回退步骤](../fanren-audio/role-scopes.md#发布回退与证据)核对两端、暂存和切换。不要单独回退某个入口或移除 Mac 受管回调。首次迁移的旧版本和原启动器见[历史记录](https://github.com/CF-FE/multica-4-dot/blob/73ed6638a407b89b4d54650120dc2d2caafa09c1/deployment/production_cycle/README.md#2026-12-12-历史迁移)。

2026-12-14 清理前基线为 [multica-4-dot c5eccc8](https://github.com/CF-FE/multica-4-dot/tree/c5eccc85f6f86e22e2e5730e77f447ab7b476c78/deployment) 与 [fanren-work 2de04ba](https://github.com/CF-FE/fanren-work/tree/2de04ba6417e432f0763560a009a270da5107e3f/scripts)。两仓重建的 Mac 发行前缀为 `3c2a0c99adbd`，Win 读取器为 `77759569eb34`。迁移前的独立安装脚本已退役。已接管宿主继续保留 `production/original-*`、固定依赖、相邻发行和原账。宿主恢复从已核备份还原这些文件，再用共享安装器核验，勿用历史单端脚本覆盖现役入口。

切换前从本仓根目录运行隔离检查，另核原卡、在途 Run、票窗、Job、认领及两处待送。未确认受理的操作沿原号核账。

```sh
py=../decision-service/.venv/bin/python
"$py" -B -m unittest discover -s deployment/production_cycle
"$py" -B -m unittest discover -s deployment/fanren-audio
"$py" -B -m unittest discover -s deployment/fanren-cover
"$py" -IB deployment/fanren-audio/check_registrar.py
"$py" -IB deployment/fanren-cover/registrar/check.py
"$py" -IB deployment/fanren-audio/replay_cycle.py
"$py" -IB deployment/production_cycle/rehearse.py
```

`stage` 校验受保护文件并保留原入口，首次安装保持 `legacy`。`enable` 原子替换 `production/active`，已有进程继续用已加载版本。部署锁只串行化发布，业务防重由原执行端承担。若切换中断，先核活动指针、三个入口和原账，保留旧包及备份。

## 受管动作启用后的回退

真实宿主不再允许通过安装器切回 legacy 或未接入 Guard 的上一发行。先停新、核对已有执行号、在途和两端账，保留已领取任务交件。只切到同样保留写入保护的修复版。下文早期回退实测是历史记录。详见[接入矩阵](../../authorization/docs/fanren-chain.md)。

## 验收记录

2026-12-11 北京时间 17:06:50，mac-work 启用 173e226a92246b035d8ec26fd2a67816b2a83f7181be8d6b421a98ff1d9e80b5。run 摘要前缀 c50a603c6225。切换前后 13 条音频、1 条封面，待送均为 0，封面槽为空。CLOU-122 的 eda0ab31-d0d0-5c58-851f-da7f88e2fb8f 路由封面，CLOU-125 的 8294fa9e-a603-5c9d-a2e7-70e61167beb4 路由音频。两个原 Run 01a2645a-48b3-78c7-ad04-f7a701dbfd5c 和 01a26456-bef4-7772-9c63-a76b0ebeecb0 切换后仍在运行。

隔离通过引擎 7、音频 14、封面 17、登记器 19+8 项。额外用安装包复跑两适配器的 31 项，未重复计数。跨版交件、丢响应、切回和三版音频均用隔离账演练。线上只核原卡、原账、路由及正常入口。自然退件后的实际新领用和交件仍须按原号核实，不以在途或历史样本替代。

## 决策检索超时后的恢复

服务端正常判断先给检索单独的时间上限。旧请求如果全部检索超时、判断预算耗尽且模型未调用，可以在原卡由负责人沿已经授权的原单显式恢复一次。原服务回执、原目标版本和原动作键保留。此入口不会替换候选，不能签发授权或替代审核。

在两个相邻检出中先验证服务端、部署对应版本，再安装 Mac 入口。安装器核已启用的引擎与原登记器；不会覆盖音频、封面、Win 入口。现场恢复必须在原项目负责人本人受管 Run 内完成。下列最后一条会在符合条件时提交真实工作，不用于探活。

```sh
py=../decision-service/.venv/bin/python
"$py" -I -B deployment/production_cycle/replay_decision.py
"$py" -I -B deployment/production_cycle/install_recovery.py install
"$py" -I -B deployment/production_cycle/install_recovery.py verify
"$HOME/.config/decision-service/fanren-cover/recover-decision" "$registration_id" "$decision_id"
```

入口沿原冻结快照核对 Decision Service、原审核失败、授权和 Win 原槽。已用、在途及未知只按原号查证。明确建议 retake-segment 并确认原登记更新后，直接调用原音频 resume。未取得合法实窗时返回 waiting_window，负责人在同一 Run 走原排程，然后以 audio-cycle resume 和同一登记号继续。候选为 hold-for-listening、无建议或未知时不执行。已有采用或已派发的动作由原 audio-cycle 和 Win 对账，不重复发起决策。

停新使用 install_recovery.py stop。先核正在处理的尝试、Mac 既有回执和 Win 实际领用。保留历史数据和已签回程；不得清除首次失败回执、修改执行目标版本或通过重开问题取得第二次推理。

### CLOU-125 同号恢复实测（2026-12-11）

原负责人 Run 01a2649e-5b01-7466-b60d-85c9ab8899f7 启动一次恢复。原登记 eb6515e9-6c85-5dc2-8074-0f50d591d18e、原决策 b2e218be-1612-4afa-826a-085c307ee7a9 均未更换。建议、采用按 r3、r4 写回，执行目标保持 r2。原负责人在 [CLOU-120](http://10.207.56.3:3000/cloud-work/issues/CLOU-120#comment-01a264a1-c63d-7858-b490-b5f477eedfdc) 领到 GPU0 窗后，由受管入口继续。Win 实际动作键为 eb6515e9-6c85-5dc2-8074-0f50d591d18e/r2/T028_000_026/generate_custom_voice/1。PID 27292，调用一次，退出 0，[归窗](http://10.207.56.3:3000/cloud-work/issues/CLOU-120#comment-01a264a4-7fef-7c3f-80a2-43b1c3e8dc6e)。

[原卡执行附件](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a264a4-853f-7d19-b5b1-fc601e3aa083) 与 Win 文件均为 372524 字节，SHA-256 为 48728bf9dbedd2929f97ac8b7f12665e849f20d08b9772e4cf0f8d7c7287c004。总长 7.76 秒，有效 7.50 秒，语速 68.3404%，低于 80%。r6 记首个实际动作，result 首次 ConnectTimeout，原事件补送成功，r7 已读回，无待送。验证范围为显式同号恢复、原负责人领窗、原票单次执行和回账。质量另验，不因语速不合格自动放宽标准或复用已耗额度。

## CLOU-166 工程验收收尾（2026-12-11）

[工程卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-166) 验收共用引擎、原账连续性和受管入口。Decision Service 提交 28762cd5d6abe2ee10e29b6f478429d066b55b43。mac-work 读回活动引擎 173e226a92246b035d8ec26fd2a67816b2a83f7181be8d6b421a98ff1d9e80b5，原账共 14 笔音频、1 笔封面，两处待送均为 0，未见占用槽。Win 独审并发实测见 [DSH 记录](../dsh-ops/review-workspace.md)。

- [125 独审及回账](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a264ac-6fec-7919-bfdf-248a99b8b77f) 已核登记 r7、当前观测 r1、not_met。独审核实测量，未听核。按暂停重录安排停用单次 renew 唤醒 01a264ab-864d-73c7-9b4f-19bfea3c9105，触发 0 次。
- [122 封面回账](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26493-f33b-7bb2-b565-0f921617a1bb) 已核 r13 沿原登记补证至 r5、当前观测 r1、not_met。160px JPEG 首读未达标，无损 PNG 首读待核，内部仍用 r12。
- 服务测试 254 项、接续及适配器测试 7+14+21 项、审核工具测试 4 项通过。同号恢复四组回放、切换及回退演练通过。上述业务退件保留原结论。

### 后续 TODO

- 音频语速优化策略，评估实测偏差和调整效果。
- 封面下一版自动接续实卡验证，沿下一笔有权任务办理。
- 视频适配器接入。

## 从现有项目迁移与新项目接入

见[分期规划](../../docs/archive/工作流与接续/production-continuation-plan.md)与[凡人原件验收](../../docs/archive/工作流与接续/production-continuation-acceptance.md)。通用包使用 Python 3.11+ 标准库，安装到本项目自己的发行目录，避免改变旧进程和其他项目的 Python 模块解析。Mac 上仍沿用原登记器和适配器。导出不携带任何项目的场景表、凭据、模型、生产入口、数据库或媒体。

```sh
py=../decision-service/.venv/bin/python
dst=$(mktemp -d)
"$py" -IB deployment/production_cycle/export_core.py "$dst/core.zip"
"$py" -IB -m zipfile -e "$dst/core.zip" "$dst"
"$py" -IB "$dst/production_cycle/project_probe.py" "$workspace_id" "$project_id" "$other_project_id"
```

导出时在临时目录对解包文件运行契约测试，文件已存在时拒绝覆盖。目标宿主独立比对归档摘要。目录探针只读目标项目和现任主责，模拟双向错投。它只能证明目录可见和路由隔离，不会修改权限。生产接入按以下模板逐项核对，优先使用项目既有来源。

| 接入项 | 项目提供 | 通用入口和验收 |
| --- | --- | --- |
| 项目与场景 | 受信启动器给出 workspace_id、project_id 和允许的场景映射。角色从原生目录读取 | engine.route_snapshot 只匹配同域自然样本。归档、禁用、撤权、角色变化须由宿主在写前重核 |
| 历史与原件 | 版本、原登记、唯一后继、冻结范围、附件下载限制、当前规则和实测方法 | engine.unique_successor、history.scan_history、evidence。歧义、变化或缺件停在核账；命中后按项目规则交验 |
| 审核与回账 | 完整线程、原始触发、目标岗位、按项目限定的 Run、登记回执和待送数 | handoff_trace.trace 与 outcome.summarize。回复、结果、观察、签认分别读回。禁止把回帖自动解释为通过 |
| 签认与采用 | 负责人原生签认、原包下的独审回件、项目授予的审核身份、目标索引及原子写入入口 | selection.derivative_review 核独审来源。selection.continue_signed 先查同一签认和选版，缺项只提交一次，丢回执只读原索引。适配器必须核对版本、变换、实物与写前权限，提交返回值来自正式读回。详见[凡人验证](../fanren-audio/role-scopes.md#正式装配与角色回执) |
| 执行与恢复 | 沿唯一写者实现 Adapter 的 lookup、authorize、reserve、submit、receipt。使用工作区、项目、原登记和动作等限定原子认领键 | engine.dispatch_once。先核原受理，认领竞争只有一个胜者，响应丢失或异常只按原号对账。重复提交不得新增效果 |
| 上线 | 先用隔离账回放，确认原写者、存量和在途，再选择原入口切换。旧账可读、已领可交、未知不重放 | 用本目录 test_project_contract.py 替换为目标真实适配器的隔离实现，再验旧领新交、回退、角色换任、额度耗尽。保留原命令、旧版及摘要 |

凡人只读核账可执行以下命令。第一条依赖保留的 a45231ba 历史路由基线和当前相同源码的发行，读取真实原卡及附件，用本地已存回执还原时点。第二条只返回本地登记和观察，不向线上补送。若已回退到旧发行，勿调用新版子命令。

```sh
"$py" -IB deployment/fanren-audio/replay_originals.py
root=$HOME/.config/decision-service/fanren-cover
IFS= read -r selected < "$root/production/active" &&
  "$py" -IB "$root/production/$selected/production_cycle/entry.py" inspect-result "$registration_id"
```

交接判断的维护源为本目录 handoff_trace.py。更新时比较凡人 Skill 的 scripts/handoff_trace.py 和源文件，按原 Skill 修订号先放依赖再换命令。只读入口使用 scripts/audio_return.py，统筹入口使用 deployment/dsh-ops/review_return.py。两者的 phase 对齐；后者还须独立核对经办权限。复盘禁用 --recover、--apply 及任何生产子命令。
