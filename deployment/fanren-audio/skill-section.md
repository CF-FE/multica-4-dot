## 已接入音频槽的后续优化

凡人负责人在 mac-work 原卡 Run 使用 `root=$HOME/.config/decision-service/fanren-cover`。先用 `python3 -I -B "$root/audio-speed-bridge/audio_speed_bridge.py" mac profiles 原卡UUID` 核启用时间、原槽、台本和声线。仅接续已接入的同词同声整槽，每个合格来源至多一回。旧登记和专票沿原号核账。新增优化版本沿下列入口续办，免逐版发布。

- 已有逐笔批准时，读原批准和前序执行。沿原线程准备，保留前序登记号、目标版本、原声线和冻结指令。用同一份输入走 `"$root/run" audio-approval-check`，核 `verified` 及 `managed_ticket.status=eligible_before_registration`，再走原 `pilot-register`、具名采用、`record`。已有登记直接恢复。仅有批准且缺额度时不启动。
- 常设语速续录前先用 `"$root/audio-cycle" recheck 当前退件登记UUID` 只读复测。按项目现行下限比对同版原 WAV 和同范围前序原音，保留原冻结判定。收到 `FANREN-CYCLE/1 listen` 或 `listening_required` 时只处理返回的达标登记与附件，核原卡有无同版听核在途或回件，已有听核交接只核账。沿原卡由原审核者补听原词截词、声线、语义、相邻对白和技术项，记录实听覆盖与待证，再由负责人签认。不得新领额、续录、覆盖历史回执或自动装配。
- 仅在复测返回 `below_minimum` 且同版独审、当前直接结果 `not_met`、原授权和额度均有效时，按 `FANREN-CYCLE/1 renew` 写实质调整后的演绎指令，执行 `"$root/audio-cycle" renew 当前退件登记UUID --direction-file UTF8文件`。命令会重核原链，按唯一后继继续。缺件、口径不明或账不符时核原号，禁止绕过复测重录。其他缺陷不借用语速额度。
- 已采用时用 `"$root/audio-cycle" resume 本版登记UUID`。遇 `waiting_window`，本人沿 11-05 原 GPU0 排程核在途并按本 Run、本登记、目标修订和槽取得实窗，再执行同一 resume。冲突时沿原归窗事件接回。在途或结果未知只查原认领和 Job，禁止改号再录。完成后及时归窗。
- 生产者在同一 Run 先发同版结构化 execution 和实际 WAV，再从该执行线程具名交原定独审。审核者使用默认工作目录核原附件摘要和实测，回同版 verification 并交回原负责人。负责人补原结果和 pilot-observe。通过即停止优化。授权撤回、额度用尽、范围变化、证据矛盾只报具体缺项。
- 原登记器在采用或结果确认后检查一次性唤醒。当前 Run 能办的继续办，收尾唤醒先对账。触发失败用 `"$root/audio-cycle" after 登记UUID` 补查，已有同源唤醒不另派。无须重复请示或另开录音任务。新槽首次接入、换声线或能力改变才交维护者处理。

### 给独审的交件要求

在发起审核的原评论里写明以下要求，不能假定独审岗已挂载本 Skill。先发带 WAV 的 execution，确认首次执行已入账并读回登记修订，再由同一生产 Run 沿本次触发评论允许的父帖具名交原审核者，在正文引用刚发的执行帖。评论触发的 Run 用原 trigger_comment_id 作父评论，让审核请求与执行帖同父，不能把新执行帖当作可回复父帖。附实际登记修订、执行评论号、原基准和前后接话材料。前序目标修订不能代替已记载执行的修订。

请独审本人核原件，在原线程发不可编辑的初版原始回执。正文末尾独占一行写 FANREN-ADR005，下一行起只放一个 JSON 对象，不加代码围栏。kind 为 verification，逐项填写 unit_id、artifact_version、registration_id、registration_revision、execution_comment_id、audio_scope（逐字段复用原执行范围）、outcome、reason、evidence_refs（含 sha256:原WAV摘要）。checks 必须列 transcript、voice、target_defect、seams、technical，每项只取 pass、fail、pending。已冻结测速基准且作出明确速度结论时，按原方法附 speed_measurement，包括原基准、实测帧数、采样率、字数依据、摘要和各槽分项。未取到的资料和实际听审时长如实记录。仅在证据充分时判 met 或 not_met；未足以判断时明确待核缺项，保留原任务。回执后另帖具名交还原负责人核收。不得代评。
