# 凡人封面返修接续

> 2026-12-11 起，mac-work 三个入口的发布、验证和回退统一按[通用生产任务接续引擎](../production_cycle/README.md)操作。下文单独安装步骤保留作原始部署记录。业务停新、核账和执行端约束继续有效。

[工程卡 CLOU-165](http://10.207.56.3:3000/cloud-work/issues/CLOU-165) 属于原 fanren-work 项目。沿原登记器、视觉设计师和独立质量岗工作。视频接入列为 TODO，当前不启用。详见[岗位入口和原件格式](skill-section.md)。

## 执行与授权

Mac 原入口为 `~/.config/decision-service/fanren-cover/run`，新命令为同目录的 `cover-cycle`。仅接续启用边界后新建、以同一原卡和起始评论登记的自然单元。保留原项目、原简报、单元、目标、标准、审批对象、工作方法和总轮数。名额绑定在原提案上，每一个新的独审退件至多交一个候选。默认无额度。仅凭退件或业务卡的工程部署委托不能制图。

- 首次由负责人通过 propose 产生一份可读的冻结提案。授权来自现任工作区批准人对原提案的直接明确回件，或沿原项目正式批准入口核到的同一 G8 回执。两条通道按提案择一。私批模式仅输出原请求入参，由原经办人按已获准的项目入口开立。没有读写权限时保持待核。未核实的散文、历史授权和音频授权不能自动导入。批准人直接回复提案「撤回」可停新。
- 初次收到批准后由负责人的原生 Run 调用 resume。后续 record、pilot-observe、pilot-flush 和指明登记的 flush 成功后自动调用 after。只处理当前 not_met 观测。其他场景直接退出。原结果、原参与人、准备、返修目标、同组 PNG、核验摘要及上轮交件均须匹配。旧登记和未接入的业务按原流程办理。未形成独立结论时继续补证，不占新额度。
- 负责人在线读取 Decision Service。设计师没有独立项目令牌，只在原定向交办 Run 内从原帖、宿主账和同版核验证据领用。G8 的正式答复由负责人派发时读回并封存摘要，设计师不借用其身份。设计师领用时再次检查原帖撤回、当前工作区批准人、同版材料、最新本地观测及停新开关。服务端如有未同步变动，先在原提案声明停新或使用本机 stop-new，核清后再办。
- 设计师通过 claim 领取单次工作，原生工具仍按岗位权限执行。layout 只允许本机编辑，imagegen 仅在明确批准时允许每轮一张内置生成图。账本强制限制派发和领用，无法拦截岗位绕过本入口直调工具。实际使用量仍核对 Run 工具回执。finish 复核原生产 Run 的交件、完整三图清单及摘要，再沿原卡交还负责人。尺寸、PNG 结构与摘要不证明视觉质量。新一版仍按原视觉和独审流程核图后登记，不提前填通过，不覆盖、采用或发布。
- 原登记器在新单元第一次登记后允许 prior_registration_id 指向同一个已确认的 pilot 前序。既有普通登记不补成 pilot。跨版核验使用原 version_link 和显式 pilot-observe。自动回收只读取本版。

## 断点与回退

原登记与结果仍由 source.sqlite3 和原服务维护。cover/slots.sqlite3 只保存交办与领用防重记录。创建时以 SQLite 写事务锁住前序、轮次和授权范围。同一来源重开只核账；发送前预留可重新核权并接回，进入发送后丢回包要先找同一条真实派发。无法确认外部写入时禁止换键重发。领用后丢应答不再给第二份额度。原设计师在同一触发下可用原交件和完全相同的清单补 finish。设计师停新后仍可交已有产物。不得清账恢复。

先在原 Mac 上执行 install.py stop-new，核所有未结派发和在途 Run，交齐回程。保留额度和音频原账，排空后才可执行 rollback 恢复原启动器及原登记器。回退前核查已登记的新封面链，如仍依赖新后继能力，保留兼容程序仅停新。Skill 回退按当前修订仅撤本次段落。原修订附件备份在宿主 cover/skill-22.before.md。不要用旧版音频安装器直接覆盖共享启动器。

## 验收与复跑

在 multica-4-dot 仓库根目录，使用原 Mac 环境。stage 仅供初始化关闭状态，enable 执行安装并核摘要。部署前确认无登记器在途和待送。启用后用 verify 和两个真实岗位各自的 probe 复核。验收命令不触发制图。

```sh
python3 -B -m unittest discover -s deployment/fanren-cover
../decision-service/.venv/bin/python -I -B deployment/fanren-cover/registrar/check.py
../decision-service/.venv/bin/python -I -B deployment/fanren-cover/check_install.py
../decision-service/.venv/bin/python -I -B deployment/fanren-cover/install.py verify
../decision-service/.venv/bin/python -I -B deployment/fanren-audio/check_registrar.py
../decision-service/.venv/bin/python -I -B deployment/fanren-audio/replay_cycle.py
~/.config/decision-service/fanren-cover/cover-cycle status
```

2026-12-11 北京时间 16:48 启用。准入时间下界为工程卡建立时刻 16:32:43，期间无封面 pilot 登记。启动器 33d01a3f，登记器 ad27ccfd，接续 6850b5bf，Skill xianxia-yanyi-storytelling 修订 23，仅更新 references/fanren/15-series-cover-consistency.md。实测两岗均 ready，原负责人历史读取 HTTP 200，设计师无项目身份。43 笔历史普通登记保持原样，新链登记、领用及待送均为 0。

隔离测试覆盖连续三版、并发、丢响应、错目标、撤回、超额、停新回程与回退。用 CLOU-125 候选 A 和 CLOU-123 旧交件的六张 PNG 只读核对。历史资产不计作新版本生产。本轮未生成新图。下一笔真实授权下核准原提案、真实制作次数、三图交件、同版验收及去重。
