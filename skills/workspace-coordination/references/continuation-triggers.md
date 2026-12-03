# 原卡续办触发与兜底

## 交回件时触发下一步

工程回件可用、验收通过或共享资源实际归还后，原阶段主责按原卡核授权余项、接续人和继续条件。同一原卡、来源回件、目标版本和动作由一名主责发送。先读原线程、在途 Run 和已启用唤醒，沿用适配的接手或触发；发现投递待核时沿原号对账。执行人已经在当前 Run 办理时直接续办。

用一条普通原生回复交实物并点名接续人。内容写明来源评论或附件、目标版本、已授权动作、当前余项、验证及回程。共享资源以原作业退出、互斥实际释放和持有人交还为据。跨卡时由现有排程主责在等待事项的原线程交窗，引用归还原件，每窗只交匹配的下一项。接续人复核当前占用、有效窗口和原账，再领仍缺的槽位。

```sh
multica issue comment list "$ISSUE_ID" --thread "$PARENT_ID" --full --output json
multica issue runs "$ISSUE_ID" --active --output json
multica issue wakeup list "$ISSUE_ID" --output json
multica issue comment add "$ISSUE_ID" --parent "$PARENT_ID" \
  --idempotency-key "$HANDOFF_KEY" --content-file "$REPLY_FILE" --output json
multica issue runs "$ISSUE_ID" --output json
```

正文在接续人姓名上写原生提及 `[@姓名](mention://agent/<Agent UUID>)`。运行内用宿主注入的 Multica CLI 和运行身份，评论触发的 Run 沿触发评论回复。发送前保存 `HANDOFF_KEY` 和正文，可用原回件 UUID、目标版本、动作键生成稳定键。回包丢失先读原线程；确需重放时沿同一发送身份、父评论、键及原文。其他操作者看到同一动作已投递时直接对账。以 `trigger_comment_id` 或 `delivered_comment_ids` 和目标 Agent 读回触发，再用具名接手回件或匹配的实际动作确认接手。

## 接续事实缺失时唤醒协调员

有明确复查点且需要兜底时，先比对原线程已启用唤醒，沿用同一动作的规则。目标是现任工作区协调员。指令附原回件、目标、原 Run、授权余项和复查条件，要求先查原账、接手记录、在途和有效窗口。同一动作在途、已完成或已有明确恢复安排时结束检查。仍有无人接的已授权余项，协调员沿原线程落实并跟到具名接手；业务签认沿原职责。

已知同卡主 Run 时，可绑定该 Run 的失败、取消事件，约定时点由同一规则到期复查，覆盖静默结束或完成后缺回件。只有复查时间时用单次 `--kind at --at "$CHECK_AT"`。

```sh
multica issue wakeup create "$ISSUE_ID" --parent "$HANDOFF_COMMENT_ID" \
  --agent-id "$COORDINATOR_ID" --kind event --mode once \
  --event task.failed,task.cancelled --task-id "$PRIMARY_RUN_ID" \
  --expires-at "$CHECK_AT" --on-timeout wake --instruction-file "$CHECK_FILE" --output json
multica issue wakeup get "$ISSUE_ID" "$WAKEUP_ID" --output json
multica issue wakeup runs "$ISSUE_ID" "$WAKEUP_ID" --output json
```

一条规则由一名登记者创建，创建回包未知时按原触发 Run、目标、父评论和期限查列表。已有的规则或已产生的 Run 继续对账。到期前核实业务已接续且后续已有有效安排时，停用该兜底并读回关联 Run。原生评论事件按 Issue 和作者匹配，无法筛选父线程或正文，跨卡释放用原排程回程交接。
