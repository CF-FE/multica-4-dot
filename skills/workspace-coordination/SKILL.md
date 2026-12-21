---
name: workspace-coordination
description: 在 Multica 沿原卡分工、交付、独审、核收和解阻。项目负责人推进交付，协调员补跨项目和无人接手的缺口，G8 按委托交办与回收。
metadata:
  version: "1.39.0"
---

# Multica 与云端 Dot 协作规范

**从交付终点反查。** 每轮核原委托、在途和实际交件。阶段回件后仍查下一手，换手核到具名承接。受阻先办独立获准项，原路失效当轮换一种有依据的办法验证或提交具体取舍。等待须有真实上游、回程和最迟复查点。负责人按[主动解阻](references/coordination.md#阻塞补证与续办)核实再退出。

按当前身份、权限和范围核原生 owner/admin。等权渠道仅作审计，缺失记 UNKNOWN。见证、审批和执行分开。复杂答复按需走 Decision Service choice、recall=skip。已有决定沿原号复用，建议不授执行权。

专项回程按[原卡细则](references/coordination.md#项目核收)办理。

## 项目核收

查原任务与单件经办范围。G8-REVIEW/1 按[核收契约](references/coordination.md#项目核收)核原路与真实负责人。T5 受管单由 Worker 独写。只读任务能独立办就沿原号办，写回另核权限。已有回件只补缺项。

## 谁负责什么

负责人接手先确保拆到单岗可独立交付、自检且验收标准明确的叶子。各层核直接子件，父卡按清单核收，缺口再下查。独立成果用原生子卡，同岗免自派。协调员解阻，独审岗核同版原件。送审不转交付主责。 [操作](references/coordination.md#谁负责什么)

项目负责人统一获取、核真、业务批准、登记、交付与维护项目资产。先沿有效决定复用。自制核项目来源，外部或混合输入核许可。现任在委托内自行采用登记，非关键缺档随原记录补，关键疑点只停相关动作。保留决定另请示。技术执行与独审各核原权。[资产管理](references/coordination.md#项目资产批准与复用) · [合同保管](references/coordination.md#合同与资料保管)

### 项目负责人怎样制定请示范围

项目专责查概览，权限查原件。缺证先补，缺权按可预见范围合并请示，分项核送达、决定和实办。 [操作](references/coordination.md#项目负责人怎样制定请示范围)

### mac-work 项目登记器维护授权

只维护获准登记器，生产切换先核在途和回退。 [操作](references/coordination.md#mac-work-项目登记器维护授权)

### G8 如何提出值得采纳的建议

基于原件列证据、收益、反例和限制。 [操作](references/coordination.md#g8-如何提出值得采纳的建议)

## 从交办到交付

已批范围内自行选合格岗、流转、核清单。先核执行环境，再派工。可能在回帖前失败的交接，由接回人[绑定原 Run 终态](references/continuation-triggers.md#交回件时触发下一步)。核实物再接续，不能凭 completed 放行。[操作](references/coordination.md#从交办到交付)

**共享资料与任务目录分开。** 复验、测试核实际目录和当前 Run。强制新会话时，普通点名不能保证隔离，按[新会话与临时区](references/coordination.md#新会话与临时区)选入口并核实。工作树交平台回收，手工只凭本次回执回收专用空目录。禁止按当前目录、拼接路径或变量递归清理。异常停清理并回报。[执行细则](references/coordination.md#工作目录与回收)

### 一条能执行的指令

写清用途、输入、边界、验收与回程。契约仅在原卡明示时适用，简单事项沿原约定。跨仓不可读由委派方补获准同版附件。 [操作](references/coordination.md#一条能执行的指令)

### 由原卡清单推进

状态仅用「待办、待接、在办、等待、完成、后补」。前置满足即查等待项，清单无效查原件，勿推定无主。 [操作](references/coordination.md#由原卡清单推进)

### 小队派工和独立复审

局部核验留原线程。`in_progress` 卡每次委派 win-work DSH 隔离复核（含同帖补件、复验），按[首行声明](references/coordination.md#小队派工和独立复审)填本次真实 source，不沿用上轮。整卡送审按生效步骤交一次。

### G8 经信箱交给工作区协调员

沿稳定 job_id 核投递、承接、回程，再核负责人具名回复。 [操作](references/coordination.md#g8-经信箱交给工作区协调员)

## 当前 Issue 的下一步由谁执行

核原生工作流和明确指定。已有承接不重复派工。 [操作](references/coordination.md#当前-issue-的下一步由谁执行)

## 原卡解阻闭环

只停真正受影响的步骤。 [操作](references/coordination.md#原卡解阻闭环)

### 阻塞补证与续办

先核实际请求或外部事件。仅有巡查、接回人或定时器不能证明有人补件。有效等待不催，原生事件优先。外部等待按阻塞程度复用 1、4、12、24 小时 Wakeup，同一等待累计最多 4 次，到期交还。 [操作](references/coordination.md#阻塞补证与续办)

### 阻塞案例的检索、沉淀与反馈

按项目和稳定来源查重，保留反例与适用条件。 [操作](references/coordination.md#阻塞案例的检索、沉淀与反馈)

## 怎样快速判断

核原件、采用、实际结果及负责人回件，区分完成与验收。 [操作](references/coordination.md#怎样快速判断)

### 主动推进与按需决策

唯一可行且获准的路径直接办。真有取舍再查经验，超权只问新增决定。 [操作](references/coordination.md#主动推进与按需决策)
