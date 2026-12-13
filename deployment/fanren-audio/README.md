# 凡人音频版本接续

> 2026-12-11 起，mac-work 三个入口的发布、验证和回退统一按[通用生产任务接续引擎](../production_cycle/README.md)操作。下文单独安装步骤保留作原始部署记录。业务停新、核账和执行端约束继续有效。

[工程与现场验收 CLOU-164](http://10.207.56.3:3000/cloud-work/issues/CLOU-164) 属于 fanren-work。录制、额度、角色和验收事实保留在各集原卡。负责人使用[接续说明](skill-section.md)，线上入口为 qwen-tts-skill 的 references/v2-audio-continuation.md。

## 角色首录与采用

现行入口为 [角色接续手册](role-scopes.md#正式装配与角色回执)。负责人签认时用 `audio-cycle adopt-role 原卡UUID` 自动核对原回执并合并正式索引。只读核对用 `assembly-check`，导出完整索引用 `assembly-plan`。新首录先规划节奏、再按锁内单次额度执行，原音技术状态与签认采用分开查。已有批次不重领。旧工具的固定批次只作为历史基线。

## 业务边界

2026-12-13 起，正式选版和角色续制范围先查[原登记与角色核对](role-scopes.md)。122、123 按角色授权 16 个空槽各首录一次。旧续录入口继续拦截，实际领取以原窗和 Win 单槽账为准。

11-07 冻结 v1 的正式内部装配按[装配校验与原件回放](assembly/README.md)读取。旧工具只复核其历史范围，预装配不计正式采用，录制和额度入口不变。

一次接入对应一个原卡、台本、整槽和可信声线。首批为 CLOU-122 的 11-07 P005 Ryan 和 CLOU-125 的 11-10 P028 Dylan。每一槽同时支持原项目受信单次私批和常设语速续额。前者按正式回执逐项验真，后者要求同版原执行、独审实测、冻结标准及当前直接结果均符合[原决定](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a23669-358e-7726-bc06-67fbfa90ab4c)。缺冻结测速基准时只接受已核验的历史原件。卡号、角色、台本、原声线和本机声线来源受保护，任务输入只承载批准内的演绎调整。新能力、换声、改词或超额不得借用旧授权。121 的原票和 123 的关闭态保持原样。

每个新版本由原业务 Run 沿原登记器办理。确认采用后，或独审未达标并已确认原回执后，原 run 入口调用 audio-cycle after。只有当前项目负责人身份、原线程和启用范围匹配，才挂一次原生 Run 结束事件。命中同一来源的既有唤醒即复用。负责人的原生 Run 读取新结果、给出调整方向和处理共享排程。没有新增后台计时器，也没有为新版本维护许可表。若注册或回报中断，先读同一来源的登记和出站状态；若已投递且执行未知，只核原评论和 Win 原键。核到已完成时优先返回原 Job。不可清理认领账来重试。

Mac 原来源账对同一失败件查重，Win 依项目、卡、工作单元、前序登记、原音频摘要和槽确定同一份额度。两种授权路径不能各消费一次。提交时继续复核在任负责人、原生 Run、原线程、动态票、11-05 GPU0 窗和 Win 互斥。每版必须有本版可核的证据。通过后停止；退件只有满足下一次授权和额度才续办。独审目录见[审核工作区](../dsh-ops/review-workspace.md)。

## 发布与撤回

1. 读取原卡、待发账、负责人在途和 GPU0 原窗。禁止用空账替代。release/manifest.json 按宿主列出原文件与投影 SHA-256。在隔离副本中按各自目录执行 patch -p1，分别应用 registrar.patch、mac.patch、win.patch。三者使用各自原基线。common/audio_managed_profiles.py 供两端执行桥共用，登记器读取同一宿主执行桥的目录。Win 另配 audio_managed_voice.py 和受保护的 audio-managed-cast-profiles.json。不得复制运行令牌或将业务卡输入用作模块路径。
2. 保留同卷回退件，经原受管签发通道安装兼容文件，逐项核验文件摘要和 ACL。在 Mac 原 Python 下执行 install_owner.py install 再 verify。入口最后原子替换，保留 run.before-clou164。核对 Skill 原 ID、修订、附件差异与挂载。复验 pending、mac profiles、mac probe 和历史 mac check，确认无新增领用。
3. 首次放行前将 common 的两份目录增量置于对应启用脚本旁，逐端审核脚本及原配置哈希，Win 脚本必须经原签发并传入已核签名件摘要。Win Enable 在前，Mac enable 在后。目录时间是资格下界，实际生效以双端读回为准。再次比对临界登记和在途。已有新批准只沿原卡交原负责人。
4. 回退先在 Mac 停新（enable_clou164_audio_profiles.py stop-new），再在 Win 用已签 enable-clou164-audio-profiles.ps1 的 StopNew。核原窗、原认领、Job 和回程，保留已提交动作的核账能力。排空后才可用 install_owner.py rollback 还原原 launcher，并按发布逆序从受保护备份恢复原配置和程序。若恢复 Skill，按当前 revision 只移除本次新增段落。停新后重启须重新核边界，禁止把历史件纳入新批次。

## 复验

从 multica-4-dot 根目录运行，使用本机原安装的登记器依赖。重放使用临时 SQLite、模拟批准与 HTTP 证据、真实出票和认领代码，不访问模型或生产写入。

```sh
../decision-service/.venv/bin/python -B -m unittest discover -s deployment/fanren-audio
node --test deployment/dsh-ops/review-workspace.test.cjs
../decision-service/.venv/bin/python -I -B deployment/fanren-audio/install_owner.py verify
../decision-service/.venv/bin/python -I -B deployment/fanren-audio/check_registrar.py
../decision-service/.venv/bin/python -I -B deployment/fanren-audio/replay_cycle.py
python3 -I -B deployment/fanren-audio/release/tests/test_managed_approval_id.py "$HOME/.config/decision-service/fanren-cover/audio-speed-bridge"
```

隔离验收覆盖三次连续换版、无实窗等待、撤权、错误版本/声线/归属、抢占、回执丢失后查原账、关闭后只读恢复。实卡须另查原登记、原生触发、生产窗、认领、Job、WAV、具名独审、结果读回和后续去重。不可为凑三次实绩而额外录音。

## 本轮生产留档

| 组件 | 已核 SHA-256 前缀或版本 |
| --- | --- |
| Mac 登记器、负责人启动器、接续代码 | a916892f、5dea28b2、ba386b8e |
| Mac 执行桥、Win 执行桥、Win 监督器 | 60d076ae、14b3c1fd、439dcad3 |
| 共享目录校验、Win 声线适配 | 543fad38、7f1642a7 |
| Skill | b0d5f029-f129-4a87-a692-84d73d677595，revision 19，26 份附件中只更新一份 |
| 双端已启用的受管目录 | Mac 16e6f400、Win 12a63b43。停新投影为 b046c47c、7fa28328 |

2026-12-11 14:15:00 北京时间为新目标冻结资格下界。边界前的 P028 Dylan1/2/3 和 P005 r1 按登记号和版本双重排除。Dylan3 可作为下一轮的来源，原认领不得再次执行。已签 Win 修复脚本将 File.Replace 引入的重复显式 ACL 还原为原继承 ACL，已比对原 SDDL、文件内容和同卷回退件。生产维护脚本的签名件另由原发布入口保管，仓库保留可审源码。


14:33:47 Win 启用，14:34:06 Mac 启用。已从两台原宿主独立读回配置。Mac 对照受保护的原文件，除新增目录外其余字段相同，原四笔目标与排除清单逐一吻合，原出站账和结果出站账均无待发。Win 目录签名件 3aee442b。原 P005 r1 只读查回 PID 39196、WAV 6cf112aa…，r2 当时未认领。14:34:35 用[原批准线程维护回证](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a263cf-876a-7bbf-ad44-648f8b536459)接回既有一次性规则 01a26351-558f-79b7-a847-9aff5011ec54，原负责人 Run 01a263cf-8bb2-7090-a188-c4ca23a4f2a3，触发计数 1、规则已自动关闭。本次切换有一次人工触发，不能计为无人介入的自然样本。

### 复用会话身份

122 的原负责人首次在复用会话调用 inspect 时，仅凭进程环境缺少当前任务身份。现由两个原入口调用 warm.py（067f387f），按原生 MULTICA_TASK_ENV_FILE 的 active 标记读取当次 Run 的四个任务字段，仅传给原入口子进程。拒绝不一致的 Run、过期状态和不完整凭据，不写入任务脚本、配置或日志。旧版 launcher 7e44b0e2 已替换为 5dea28b2。核验时用原 Run 的直接入口，禁止固化任务身份。

[125 原独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a263d1-124c-7673-8c33-a2b595824325) 在已接入目录取回历史 Dylan3 的同一 WAV，直接测量为 76.2728%，低于 80%。同版结构化执行、独审与登记范围一致，原生产未重做。结论仅针对该缺陷，其他听核项仍以原件为准。

### 原卡回程核验

- CLOU-122 原批准 f08ef61f-41ad-5b4b-99f2-beeafb587ada，经负责人原 Run 验证为 managed_private_retake，前序 ef3dcd25-eca2-576d-973d-44e2c2a310ce。目标 9c9c8243-7e7b-5c38-b92c-d9538afdd2be 的采用事件 cf1421b1-3e60-543a-bdd9-bcdafa41ae32 已入账，原生 resume 唤醒 01a263d5-ba1e-7705-aaf3-a309905864a4。
- CLOU-125 原 DSH 交回负责人 Run 01a263d2-1e30-7178-af2c-be75024093bf。14:41:01 服务端登记 69eebf50-8369-5dcb-83c0-31164245dfbe 验证修订 6 的直接结果第 1 版为 not_met。原生 renew 唤醒 01a263d5-99b4-77a5-86d2-bdc31257d2aa。
- 两个唤醒的 source_task_id 均等于 filter_task_id，对应同卡原生产者 Run；发起和接收身份均为凡人负责人，模式 once。唤醒只承接原流程，不能单独证明新授权或已消耗额度。

### 已发生的恢复

122 首次请求进入 reconcile，错误输出只保留退出码，具体原因未能确定。Win 原键未领，未见在途、产物或残留互斥，原负责人核清后在原 Run 和有效窗内，复用同一调度评论及完整参数补办。[Job 42584](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a263dc-3f9a-7516-9f18-5a8a904761f7) 退出成功，单次额度已领、原窗已还，WAV 426284 字节，SHA-256 083bc8bf4d3e62fec4c0c5d36dfd7c1dd85bf02c7e4f1cc38e580c4ce2c51fb4。负责人初测 53.4626%，未达到 80%。业务质量与接续技术分别验收。新入口仅输出已知安全错误类别，不输出完整调用参数或凭据。

125 的上一 Run 结束后原订阅尚无触发，人工调整同一唤醒的期限后，平台在到期前沿原任务启动一次 01a263da-30c2-7a3e-8316-75c9d4efb4c1。此次不能计为无人干预的自然唤醒。正式入口对新规则保留原任务过滤，十分钟到期时同一规则最多唤醒一次，仍须核源 Run、在途和原账。原决定只读查询首次发生 TLS 握手超时，未写入。负责人只读 GET 遇连接或读取中断时向同一服务重查一次。写入及录制均不自动重发。登记器子进程同样对原 GET 限一次恢复，拒绝、写入、普通业务请求不重试。


[122 独审回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a263df-b83d-7e03-be2f-9fd030f2c0b8) 已独立确认同一 WAV 及 8.715583 秒有效时长。回件未完整引用实际执行修订与冻结范围，且缺基准音和实际听核，不能签发正式未达标回执。Skill 修订 18 要求生产者将核验格式与完整输入随交件发给审核者。该改动不改写已发生的独审结论。

[125 新版本原准备](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a263df-02bd-71cc-872b-8d9600fdfef7) 归属前序 Dylan3，沿用同一输入、声线、检查项与额度上限。运行时只允许沿同一份准备续办。15:00 前两端已读回；现场原链路存在间歇 TLS 超时，直接登记的 GET 独立恢复已补到 b5e168df。复查沿原唤醒，不新下发。


[122 结构化补正](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a263ee-fcb3-7215-ba2f-b99c5c33db6b) 已由原 DSH 绑定 r6，技术项 pass，其余 pending。[负责人结果 r2](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a263f3-0032-770a-8886-66712b6799e8) 保留 pending。未因此再次领额。

15:06 原定复查自动触发一次。原结果、观察和历史检索均出现间歇超时，同一服务无凭据健康检查直接连接三次有一次读取超时，另两次为 12.56s、4.66s。通过 Daemon 已配的本机代理连续成功，分别为 0.92s、2.47s、0.96s。登记器 a916892f 只在原 Decision Service HTTPS 地址和现有 HTTPS_PROXY 精确匹配时使用原本机代理，保留证书验证，忽略其他环境代理、不跟随重定向。原接口、身份和内网地址不变。b5e168df 同卷回退保留。原负责人在核实无在途和无后继后，沿同一冻结恢复。

### 125 常设许可的实卡执行

15:15 沿同一冻结恢复原负责人 Run 01a263f5-2053-7944-95ca-151f0e4d4ca6。原判定、观测和历史查询恢复，首次接入后未给新版本追加名单或更改声线配置。由原独审 r1 和常设许可派生唯一后继 01bc7e63-9eb4-5dc1-8adf-4e68f9c74aad，原准备 01a263df-02bd-71cc-872b-8d9600fdfef7，原调度 01a263fb-93d1-79c7-8b1c-7aa37a5cff34。第 4 修订曾超时，原服务收到时间 15:19:02。云端逐字段复核与冻结提交一致，三处时间只差零微秒的显示。原登记器已补齐确认，待送 0。

[生产执行及原 WAV](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a263fe-1bf6-734c-97fc-f64a17e133e7) 对应 Job 45076，单次领用 1/1，互斥已释放并[归还原窗](http://10.207.56.3:3000/cloud-work/issues/CLOU-120#comment-01a263fd-b0cf-705c-abca-238b7b9692dc)。原附件、Win 文件和执行回执均为 9464f7319a016b422906d2be968ec9795b12dd4d9ad3646069c80f9df6dfbf95。以冻结稿 22 字、24 kHz、10 ms RMS −40 dBFS 只去首尾复算，区间 [2640,191760) 共 7.88 秒，原基准的 65.0448%。该值是技术估算，不能代替真人听审或产品采用。上一版的退件未移作本版结论。

两笔真实新版本均有恢复干预。它们证明已有授权可原号执行且不需要按目标版本配置白名单，不足以证明连续三次自然换版完全无人干预。三版连续验收限于隔离重放。后续仍由原卡按真实独审、授权和可用额度续接，不为验收而造单。

[125 具名交审](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a26403-a21f-75a7-999d-7480aad1deb2) 与执行均由 01a263f5-2053-7944-95ca-151f0e4d4ca6 在同一父评论下发布，执行修订 6 已读回。平台曾拒绝向本 Run 自己新发的执行帖直接回复。Skill 修订 19 说明同父关联方式。原 DSH Run 01a26403-a247-7aa2-a44e-4a402eaf1a37 已启动。后续审核以原卡签名回执为准。

## 续录前按现行标准重测（2026-12-11）

生产引擎 a45231ba32abd12ba15242e28e3b7eaa5b28c4e1b17b71b8c5f527bd6c7356a0，恢复入口 8e06cc608054dd295eb605c290cf6b2740bab3c903ff647fa5ca85fa5d6967ea。qwen-tts-skill 原 ID b0d5f029-f129-4a87-a692-84d73d677595 的接续附件已读回修订 20。

对已接入的整轮语速续录，原负责人可从原卡 Run 只读查询。参数为有直接失败观测的登记号。

```sh
"$HOME/.config/decision-service/fanren-cover/audio-cycle" recheck "$registration_id"
```

- 由新到旧沿唯一 speed 前序检查。限定同卡、同父线程、台本及摘要、台词、分槽、声音和基准。逐版核对当前直接观测、具名独审及原执行，取原帖唯一 WAV，用冻结参照、原检测口径与现行项目配置重新实测。核对原始 SHA-256、有效帧数、采样率，不修改旧登记。当前支持 10 ms RMS 184 和 −40 dBFS。缺失、重复、不支持的方法或矛盾证据均停止续录并核原件。
- recheck 只返回结果。自动 after、renew、未执行的受管语速 resume 以及专用决策恢复遇到 listening_required 时，按命中登记号复用一次 listen 交接。保留原生唤醒，先核原听核回件和在途；既有唤醒已经失效时只查原卡恢复，不重开生产。已认领或未知的原动作优先对账。逐笔私批和其他缺陷仍按原范围办理。
- 仅整段同源链均 below_minimum 才进入原授权与额度流程。实测通过只转听核，判定字数来自冻结稿。实际发音、截词、声线、相邻对白、接缝和采用需另验。
- 生产发布从相邻 fanren-work/scripts 取 dialogue_pace.py、audio_pace.py 和 audio_pace_policy.py 随版本冻结。每次读 mac-work 的 fanren-work/workflows/pace/project-policy.json，核对与 Win pace-v1 发布值一致后再放行生产。策略版本变更需同步两地。执行新写前检查本轮策略摘要。旧门槛只用于核验历史判定。
- 回退时先停本范围新生产，查所有未决原号和执行账，停用同号恢复入口，核清在途和两处待送。production_cycle/install.py restore-previous 可恢复原 173e226a 引擎，恢复脚本备份在 decision-recovery-v1/recover_decision.pre-pace.py。旧版缺少本次拦截，恢复新写前须逐件人工重测，不得自动恢复旧唤醒或还原旧数据库。

CLOU-125 的只读复测 Run 01a264bc-ad19-76ac-8b47-8986373a2f47 从 eb6515e9-6c85-5dc2-8074-0f50d591d18e 返回 listening_required，命中 8294fa9e-a603-5c9d-a2e7-70e61167beb4。两份原音分别为 180000 帧（68.3404%）和 162960 帧（75.4865%）。当前项目下限 75%，目标仍为 95%–105%。实卡只读复测与隔离续录拦截分开验收，不在生产用真续录试错。

[原卡复测附件与具名听核交接](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a264c0-6a39-7abd-b05a-eaffe70473df) 已触发原 DSH 审核员 Run 01a264c0-6a5d-7219-a570-6e607709b431。交接时 P028 登记仍为 7，音频授权使用记录仍为 13，最新版后继为 0，两处待送为 0。原两份 WAV 的 Win 生成回执各一次。听核结论与采用另看原卡。

### 凡人音频听核和专用发行核对

审核岗离线入口、原生回件及漏交接恢复见 [DSH 运行手册](../dsh-ops/review-workspace.md#单段补听与回程恢复2026-12-12)。122 P005 r2 的原件听辨和卡片采用分别核收。

[123 的 P005](http://10.207.56.3:3000/cloud-work/issues/CLOU-123) 仅绑定登记 54b8ff25-14fc-5069-8931-35a2cf1d19df、r1、T005_000_046、v2-P005-fresh1。2026-12-12 发布实物如下，启用状态每次读原卡控制和两本 Win 审计，勿从文件存在推断。

- [Mac 原岗安装回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a267fe-1038-7ef8-b38e-4887cf47a619)。原目录 clou123-p005-r5 保留两份审阅清单、绑定 CLI、回退源码 before.py。登记器 22b3b6c5 仅对本卡分流，同目录需有清单锁定的三个依赖。两份配置仅增同一专用控制。Mac 使用原生运维身份验证实际控制，替换受管 CLI 需重新核绑定。
- Win 用 [修订后原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a267fe-cb84-7905-9ce2-04aa8500b4f1)，不得用前两稿。创建文件时设置权限，避免事后设置引入额外 ACL 标志。签发端保持原始源码与签名块边界检查。原工作区签发入口核签后 SHA-256 40df034ed4cdf546cab2a1779b65fd691dc5cc542a971a8c0cd972464a46b35b，win-release.json 为 62796ce448000628fbbf03ce09e87d85b8e63f554cfbdf0ef40d8f3b6ad3ddc8。[Win 普通令牌实测](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26801-c84d-723d-9597-629e3ba6e2aa)。保留原 122 配置和凭据。仅用专用 FANREN_CLOU123_P005_OPS_KEY，禁止把内容放进回件。
- 回退先由原岗撤回 Mac、Win exact 与 episode，读回控制、审计及在途，未清先对账。Mac 原运维按对应审阅清单执行 mac_policy_install.py rollback，先核没有后续改动，再按原摘要恢复登记器，不回退共享桥。Win 由发布人核签后脚本、清单与基线，经原签后安装器 Rollback 同卷保全 active 下五文件和两审计，留存保护资料。现场只做同卷临时副本移动验证，不以生产回滚试错。控制验权不调用生产入口。

[统筹发布回证](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26806-ea2a-754d-a985-119a26402432) 时 Mac r4、Win episode r3、exact r2 均已发布。两端实际桥只允许原槽原版，错槽、错版、错批准拒绝，Win 两项陈旧修订拒绝。按原登记查 Win 认领 0。验权没有消耗原生产额度。

### 2026-12-12 签报恢复与生成前的语速规划

[123 独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a2682f-65b6-79b0-be59-ae5a03c0f403) 后，登记正文已写入，自动签报在 outcome_report_provenance.outbound_scope 读取 service_windows 时把场景名当作记录。[原结果](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26833-b175-725a-98ac-b321100448b3) 已经补齐，禁止再投递。Mac 实际入口换为 7847b564594f12b688dea2906775f3bf63da2c61aabf1b36ed90b557778177bf。配置按场景索引和旧列表都要求项目、场景、样本类型唯一匹配。回退前核在途及当前摘要，同目录备份 outcome_report_provenance.before-4e2bab9825.py 仅能处理旧列表，回退不会解决现有映射格式问题。

隔离回放使用原线程、执行 r3、审核节点、结果和冻结批准，模拟当时负责人运行态、测试签名密钥和 HTTP 服务。将检查点副本恢复到 r3，仅在副本运行 record 的节点和结果路径。r4、r5 主体分别与原登记一致。自动签报绑定当时登记修订，历史人工补报引用 r3，核两者执行、独审事件及结论一致，未要求两种签报字节相同。接收端签名验证通过。丢失首个响应后重送同一正文，已存在观测时零次新增发送。未在生产重发，线上新单待验。

原 qwen-tts-skill 修订 30 的 scripts/dialogue_pace.py plan 在冻结指令前使用。三个脚本从 fanren-work/scripts 取，同一组发布 audio_pace.py、audio_pace_policy.py、dialogue_pace.py。使用现行项目策略、同口径标准与原 WAV 摘要，不能据此改写历史标准、自动授权或重录。测量与资格判断仍沿 measure、eligible 及正式领取入口。

以 C001 的 47 字／10.95 秒比较七份现存原音。按 10 ms RMS 184 比较 121、123，122 按 −40 dBFS 逐样本峰值作参考对照，125 按 −40 dBFS 10 ms RMS。122 未补造冻结标准。150、200、250 ms 三种间隔假设下，121、122 都需要兼顾发音时长，123 两版均优先连贯意群。125 较早达标件转听核优先于新录。Win 的原受管请求测试及替换为两份 plan 草稿的隔离测试分别 7 项通过，仅核 Ryan、Dylan 的模型请求字段，未实录或改动既有票据。

## 停顿修复与自动转听

2026-12-12。原件与结果见[停顿修复验收](../../docs/production-continuation-acceptance.md#停顿修复发行与验证)。在 [接续引擎](../production_cycle/README.md#发布和回退) 发布，原业务目录和 Win 台账不迁移。

### 正常入口

1. 原负责人在原卡运行 `"$root/audio-cycle" recheck 原登记UUID` 只读判断。先核原号、同版独审和唯一历史链。历史有合格原音即沿原听核路径复用。所有已查原件均低于当前下限时，对无其他已证失败的同范围语速退件由新到旧尝试。参考、同版 WAV、项目策略或观测不确定时核原件，不直接转录制。
2. 修复只处理原测量识别出的句内低电平段。通用模块 `production_cycle.pause_repair.repair_pcm16` 接收 WAV 字节、预期 SHA-256、有效帧、低电平区间和目标／最长有效帧。输入为单声道 PCM16、8–96 kHz、每 10 ms 整数帧、至多 120 秒和 24 MB。逐个采样限制被删区域峰值绝对值 ≤3，每处保留至少 200 ms 及原间隔四分之一，切点两侧各保留至少 30 ms 近静音，且相接样本均为零。缩减量为 10 ms 的整数倍。保留的全部采样原样复制，不做合成、加速、降噪或音高调整。
3. 以同一检测器实测副本。优先靠近目标区间内的 100%，新副本保守地要求严格超过当前下限与输入原标准的较高值。未达到目标区间但满足硬条件时仍须补听相邻落差。稿本字数只用于技术估算。可行时给出 `listening_required`、`review_kind=pause_repair`。没有安全余量时才保留原重录评估路径，仍须有效授权、额度、原窗口与单槽认领。
4. 已启用的整轮语速链在 `after`、`renew`、`resume` 和决策恢复时检查。受管私人重录有语速目标时也核前序。只针对其他缺陷的独立专票仍遵循原授权。历史规则或前版缺结构化测速及独审时不可用推测值替代。已派发、已认领、未知先核账。修复判断不会给新槽开通录制权。
5. 可修时，原生负责人 Run 沿允许的原父评论给原指定审核员发送一条具名回件，附 `pause-review.wav` 和 `pause-review.json`。按工作区、项目、卡、源登记和原音摘要生成稳定请求号。发送前固化 intent，回读原帖、父子关系、审核员 Run 和两个附件的实际字节。已有同版、人工修复在途或回应未知只核账。已有标记却看不到回帖时先查真实原生受理，不删除 intent 或换键重发。审核员只核副本，时长超出听核工具预算时报告覆盖缺口。无自动装配、签认或重录。若副本被否决，本版保留显式待核，由负责人结合实际意见和有效授权决定后续，不能仅按退件文字自动领额。

### 只读预演及跨项目使用

在 mac-work 可对指定本地 WAV 独立运行，无需占用生产窗口。输出目录必须尚不存在。使用 [原测量格式](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/references/dialogue-pace.md) 的标准文件，明确使用何种计数、参考音、采样率与检测器。不要从文件名推断身份。

```sh
root=$HOME/.config/decision-service/fanren-cover
"$root/audio-cycle" repair-preview --wav "$wav" --sha256 "$original_sha256" \
  --standard "$standard_json" --policy "$project_policy_json" --units "$units" --output "$new_directory"
```

`review_original` 复用现有音频，`no_safe_repair` 表示无可达标方案，两者都不写音频。只有 `listening_required` 创建副本和切点表。预演不发评论、不写登记、不触发生产。新项目用 export_core.py 导出通用库，原适配器提供已核实的低电平区间和质量要求，并独立重测、核听。项目的音频权限、角色和阈值不会随库继承。

### 执行桥与回退

Mac 受管回调仍先核原票及有效授权，再核当前发行、工作区、项目、登记、槽、调度评论、当前 Run 和策略摘要。仅执行阶段持有的临时文件锁有效，进程退出后遗留文件不能继续使用。该检查防误调，不替代宿主的账号和目录权限。原始查票、Win 核账和非受管专票不改。遇未经过预检的受管桥直调时使用原 `audio-cycle resume`，先核原派发状态。保留原 SHA 钉住的 R5 启动器和桥主体，变化仅在 Mac 的 audio_speed_slots.py 回调。升级前先核在途和真实认领。回退先停新增、清点待听，切回 36d11d99 后才恢复旧回调。不得清空原账或意图记录。
