# 通用生产任务接续引擎

[工程验收 CLOU-166](http://10.207.56.3:3000/cloud-work/issues/CLOU-166) 沿用 fanren-work 的 [音频](../fanren-audio/README.md) 和 [封面](../fanren-cover/README.md) 登记、岗位、授权及业务卡。视频为 TODO，未注册入口。

## 正常使用

负责人和执行者仍用 mac-work 的原命令。原登记器成功处理 record、pilot-observe、pilot-flush 或带 --registration-id 的 flush 后，按本机登记快照的工作区、项目、自然样本及场景选择一个适配器。未知登记、视频和范围外事件跳过。接续诊断进 stderr，原登记命令的输出和退出码保留。没有新增轮询或发送方。

- 音频沿 audio-cycle after、renew、resume、inspect。沿用原卡原槽的有效票、负责人演绎调整、原 GPU0 窗、Mac 锁和 Windows 认领。原 Job、回程和 WAV 独审按[音频指引](../fanren-audio/skill-section.md)办理。
- 封面沿 cover-cycle propose、resume、claim、finish、inspect。同版独审确认为未达标并核到有效提案、额度后才续派。设计师原 Run 领用，按[封面指引](../fanren-cover/skill-section.md)交三张同版 PNG。额度约束到派发和领用，实际生成调用次数另核工具记录。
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

首次迁移基线为 Mac 旧共享启动器 33d01a3f 和登记器 ad27ccfd。以下从本仓根目录执行。先在项目查两条原卡和在途 Run、原票窗、原 Job 和已领用件。stage 校验受保护文件、保存原入口并安装兼容包装，首次保持 legacy。每次调用只读取一次版本。部署锁只串行化发布，业务防重由原执行端承担。

```sh
py=../decision-service/.venv/bin/python
root=$HOME/.config/decision-service/fanren-cover
"$py" -B -m unittest discover -s deployment/production_cycle
"$py" -B -m unittest discover -s deployment/fanren-audio
"$py" -B -m unittest discover -s deployment/fanren-cover
"$py" -I -B deployment/fanren-audio/check_registrar.py
"$py" -I -B deployment/fanren-cover/registrar/check.py
"$py" -I -B deployment/fanren-audio/replay_cycle.py
"$py" -I -B deployment/production_cycle/rehearse.py
"$py" -I -B deployment/production_cycle/install.py stage
"$py" -I -B deployment/production_cycle/install.py audit
"$root/run" pending
"$py" -I -B deployment/production_cycle/install.py enable
"$py" -I -B deployment/production_cycle/install.py verify
"$root/cover-cycle" status
"$root/audio-cycle" --help
```

任一待送未回执时先查原账。enable 原子替换 production/active。已有进程继续用已加载版本，下一次沿原 CLI 读新版本。发行文件按内容摘要保存。安装器遇到不同的已启用版本会拒绝覆盖，维护时保留对应版源码以便核账和回退。

若需切回，先核原受理与两处待送。必要时按各业务指引停新并保留回程。用同一版源码执行 `"$py" -I -B deployment/production_cycle/install.py rollback`，随后用 audit 核 active=legacy，并核原入口摘要、原卡和认领。rollback 只换代码，旧流程仍会按原授权运行。不要单独回退音频或封面安装器，不删除账、备份、旧包或修改登记。若切换中断，核 active 和三个文件后复用同版 stage 或 rollback。

## 验收记录

2026-12-11 北京时间 17:06:50，mac-work 启用 173e226a92246b035d8ec26fd2a67816b2a83f7181be8d6b421a98ff1d9e80b5。run 摘要前缀 c50a603c6225。切换前后 13 条音频、1 条封面，待送均为 0，封面槽为空。CLOU-122 的 eda0ab31-d0d0-5c58-851f-da7f88e2fb8f 路由封面，CLOU-125 的 8294fa9e-a603-5c9d-a2e7-70e61167beb4 路由音频。两个原 Run 01a2645a-48b3-78c7-ad04-f7a701dbfd5c 和 01a26456-bef4-7772-9c63-a76b0ebeecb0 切换后仍在运行。

隔离通过引擎 7、音频 14、封面 17、登记器 19+8 项。额外用安装包复跑两适配器的 31 项，未重复计数。跨版交件、丢响应、切回和三版音频均用隔离账演练。线上只核原卡、原账、路由及正常入口。自然退件后的实际新领用和交件仍须按原号核实，不以在途或历史样本替代。
