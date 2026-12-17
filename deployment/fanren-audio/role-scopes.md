# 角色续制范围与正式选版

## 2026-12-17 Windows 入口复核

[CLOU-172 只读身份回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-172#comment-01a28397-de36-7b44-80c3-38833668baa3)已验收。原生运维 Run 使用隔离目录 native-check-172 中的 check_win_identity.py --identity-only。结果 verified、bindings=0、execution_permitted=false。该检查只验本机任务身份，生产桥完整性仍由具备原权限的维护人另验。禁止把诊断包当作生产入口。[网络及回退](../../authorization/docs/operations.md#win-work-原生身份通路)


| 入口 | 实测 | 边界与处置 |
| --- | --- | --- |
| Multica 本机身份 | win-work CLI 0.16.0（122478446），Codex 运行时 3dd5afbf 在线。负责人仍绑定 Mac ee00c659，CLOU-122 由该负责人承接，CLOU-123 已完成 | Mac 的 role_record.relay 移除 MULTICA_ 环境，win_role 仅接受受管 SSH 会话。SSH 端缺原生任务身份，不能代领或传递 Mac 令牌。仅在有权的本机 Run 执行只读检查，不能将此当作已解决跨宿主写入身份 |
| 当前语速桥 | bridge 14b3c1fd、slots bd0c423b、supervisor 5a54b541、Guard 8460aca1。角色包 cdc29186，单集验真 c62ed591 | 在原 Win Python 使用 `python -IB check_win_identity.py`。核桥接脚本、证书与旧入口后只读 resolve。SSH 实测退出条件 missing_native_run。无授权或无 Run 均保持停写。诊断不授予领用、录音、发布权限 |
| 桥接旧发布 | 两个 ops staging、一个 stage-before-guard 和 releases/private-approval-4414c8dcf094 共 14 个 Python、6 个 PowerShell 文件 | 检查在途及定时引用，逐字节比对归档后移出。原位置残留 0。audio-speed-runtime/retired-bridge-ec91e6c.zip 摘要 532237120dc484f84f14dba71e542061768fae607c0e0c251d9e3ba3f1cea71a。恢复仅供隔离核验，禁止回填旧 writer |
| 模型直接调用 | clou99-0904/tools 下 casting_proposals.py 和 dialogue_continuation.py 仍调用 generate_custom_voice。13 个文件固定引用两者之一的摘要 | **未接入**。先替换历史读者的摘要依赖，并将模型访问收敛至获准写者，再做切断直调的正反例。持有主机管理员权限仍可解包，归档不能证明底层隔离 |

## 如何用

在 mac-work 原授权身份下，按原卡 UUID 读本集的所有组。读取会查原登记、Multica 回执及其附件、当前 Win 生产目录和策略摘要。禁止用别的项目身份补读。已有绑定不需要逐槽重填。

```sh
root="$HOME/.config/decision-service/fanren-cover"
"$root/audio-cycle" role-check 01a22d2f-87b0-7b0e-a023-b9154df34c60
"$root/audio-cycle" role-check 01a22d2f-8b1c-7d59-84fa-c09b81e2f8f5
```

现任负责人从原登记分支的活跃 Run 依次执行 `audio-cycle inspect 登记UUID`、`audio-cycle recheck 登记UUID`。前者保留原观察结果，增加 adoption，后者优先核对已采用实物。来自另一分支的选版只按原评论、父评论、作者、Run、版本和文件摘要读取。原登记 Run 与所有写入的身份边界不变。

- `adopted_existing` 表示这份 WAV 已限定内部采用，停止该源的重复修复、送听及续录。历史 pending、not_met 继续保留。原音和派生件各有摘要。遇到后继、待送、证据缺失、更新索引或版本冲突，沿原登记核账；禁止由旧退件自动再生产。
- `groups` 显示角色范围摘要、选定声线、代表句、原生逐槽状态、待核条件和与原生范围取交集后的结果。整体试听反馈只标 `overall_ok`。未具备同版逐字证据时一律保留文本估算，目标与原专项分开判断。
- 当前三个组均为 `first_once`。组授权只覆盖冻结的 16 槽，首录额度均已使用。121 暂缓，免除的依赖仅限这批配音。整篇验收、既有选版和对外发布权限不变。旧续录回调继续拦截 16 槽和 3 个代表槽。

## 按角色绑定

[role_scopes.json](role_scopes.json) 由维护者根据项目原件制备。一次声明单集、冻结稿、角色、拟用声线、代表槽、目标集合与各槽的文本摘要。一个槽只能属于本集一组。项目适配器读取批次采用目录或单集采用索引，验证原始 Job、请求、源 WAV、选版 WAV、实际角色、版本与审核证据。其他项目可复用 [selection.py](../production_cycle/selection.py) 的源件核验，不能复用凡人批准范围。

放行代表资格时，授权与独审分别用原生来源核对。组内 `scope_id` 由单集 Issue、台本、冻结稿、角色、首件、代表句、声线、原音、候选和逐槽文本摘要产生。组批准及独审各自的原评论只读绑定，不从任务正文自动生成授权。独审记录须对应同版实读数、原词、声线、接话、代表性及准确 WAV。原首件使用其他声线或保留例外时，须明确同组范围。授权尚缺或核验结果不一致时不回落到首件自动通过。具体契约见凡人仓 `skills/qwen-tts-skill/references/dialogue-pace.md`，正例由隔离测试覆盖。

## 受管首录

[122 原授权](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26e1f-a00d-7268-a198-2725f622cd25)覆盖青元子 Ryan/960901 八槽。[123 原授权](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26e1f-a1cd-724a-b64c-a86cb7e602b4)覆盖虚灵 Eric/6734 七槽及青元子 P032 一槽。P032 按 P016 fresh1 的 Ryan/960903 参照，本批免除该参照原 1.30 倍专项，保留原 P016 采用。角色参照须有同版试听认可和明确范围，测量按现行下限 75%，记录计数依据。

原负责人在本卡授权直接子帖的定向 Run 使用 `audio-cycle record-role 原卡UUID [完整槽ID]`。初始状态只允许已核对的旧合同缺位或首次采用等待，其他原生冲突停止。只在 Mac 当前发行、项目与原授权有效时逐槽签窗，Win 持 GPU0 锁时再查冻结、选版、占用与计量，并对当次随机挑战核回原 Run、调度帖和原窗。每个槽由 `role-first-v1/claims` 独占保存，登记键由原卡、冻结摘要和槽 ID 决定。每次真实生成上限为一。成功须回读原 Job、GPU 锁、生成起止、WAV 与摘要，逐槽归窗。已录跳过，不自动追加额度。未明先对账，失败先评估原音能否另存修复，未获采用不写装配索引。

[首槽启动故障](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26e2a-06e6-7ccb-ba4c-642083ce066c)发生于读取 Run 身份，模型未导入。只对此原登记的认领、请求、终态和异常四份确定摘要，并核无生成记录、锁与进程已释放，才允许在原认领内独占 `resume` 一次。先由负责人核退旧窗，再用现任 Run 领新窗。原件和 action 不变。缺 WAV、非零退出、超时都不能单独作为恢复依据。

## 首录隔离后的单次补录

沿本卡原授权下的负责人定向 Run 使用上面的 `role-check` 和 `record-role`。这批只覆盖 [122 的 P026、P030、P033](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26f02-285a-7265-9f26-51a853acb0f5) 和 [123 的 P032](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26f02-2b96-7437-86ce-401bdbeb5060)。核对 `first_claim` 中原登记、请求、终态及 WAV 摘要。原件须已完成且技术隔离，当前槽仍缺、无占用，角色参照和新授权有效。P032 沿首录实用的 Ryan/960903，原生等待行的 960901 只核历史状态。

补录沿原 11-05 排程和监督器。每一首录号对应唯一补录号，认领与原音保存在原单集 `role-first-v1/retake-1/` 下，首录目录不动。查 `claim` 核补录，收到中断或不明结果只查原窗、原认领和 Job。换 Run 或切换版本不恢复次数。成件仍须听核及独立采用确认。回退前先停新、核清归窗，旧版只读首录，不能据此判断补录未发生。

## 正式装配与角色回执

适用于已绑定项目和冻结台本的角色组。选择范围必须有原权限，签认者是本卡现任负责人。负责人决定采用并备好回执后，签认与入账共用同一 Run。工具只处理原授权帖下明确指向该确认的定向交接，普通评论不触发入账。

```sh
cycle="$HOME/.config/decision-service/fanren-cover/audio-cycle"
"$cycle" sign-role "$issue" < receipt.json  # 仅负责人首次签认，自动接续入账
"$cycle" adopt-preview "$issue"  # 只读原卡，在临时目录验证
"$cycle" adopt-role "$issue"     # 已有签认、查明未入账时，原签认 Run 或其帖下的定向 Run
"$cycle" assembly-check "$issue"
"$cycle" assembly-plan "$issue" > audio-index.json
"$cycle" role-check "$issue"
```

新签认按[负责人操作说明](https://github.com/CF-FE/fanren-work/blob/main/skills/qwen-tts-skill/references/v2-audio-continuation.md)准备回执。统筹直接回复成员选版帖，具名交负责人，独占一行写 `sign-role 成员选版评论UUID`。原负责人 Run 主动执行上面的第一条命令，先在 Win 预检，再按卡和确认号生成稳定评论键，提交原附件、从原帖核回同一字节、按正式签认预检并提交。没有第二个发送者或额外轮询。丢回包先查原帖或原索引。进程中断时保留原签认，重入只核原号。需换 Run 时，由统筹在签认帖下具名交回原负责人，正文含 `adopt-role` 和签认评论 UUID，禁止再签。

单槽删停顿、删静音尾段的修复包须含 `source/槽ID.wav`、`review/槽ID.wav`、`manifest.json` 和 `cuts.json`。统筹在原包帖下定向交项目独审 DSH 或 OMP。随交接给出下列格式，只有独立复核确认删减关系时才在回件中写一行，另列听感及疑点。

```text
REPAIR-REVIEW/1 {"slot":"槽ID","source_sha256":"原音摘要","review_sha256":"副本摘要","package_sha256":"包摘要","result":"verified_derivation"}
```

负责人签认 JSON 顶层的 `repair_review` 填回件 UUID。独审必须在签认前发生，Run 必须已完成。该行只证明副本来源。切点为左闭右开帧区间，支持 `start/end` 和 `start_frame/end_frame_exclusive` 两种原件，每项附 `join_frame`。Win 按原 WAV 重建、逐样本比对、复测风险和语速。隔离原音仍禁用，未知或缺证不发布。P030 旧绑定仅按当次原确认匹配，不为后续同类修复新增配置。原登记的非删减处理仍沿原规则。

1. 沿原签认链核对成员 `FANREN-ROLE-SELECTION/1`、工作区、项目、原卡、原听核包 SHA-256、逐槽选版 SHA-256、负责人身份、定向触发、原 Run 和不可变附件。签认附件使用 application/json，支持嵌套 selection/items 与扁平 selections/receipts 两种历史原件，必须有原索引摘要和数量、确认 ID、选版决定、原音摘要、帧数、声线与冻结文本。新回执沿已接入格式签认。遇较新成员决定或撤回先核对。不能从 ZIP 或普通文本自证权限。
2. 仅取被选定且未隔离的 review 文件。逐一核原台本、角色、原生产 Job、请求、终态、原音、选版、现行计量与内容风险。每项只能填原索引同 ID 的完整缺槽，禁止覆盖、重叠、改动旧槽。原角色缺省或历史特例只按已核原索引和签认版本匹配，依然调用单集原装配校验器检查 WAV、帧和文本覆盖。
3. 在单集同卷临时目录写入。Win 挑战应答前再次从原卡验身份、签认链和有效 Run，发布前复核基线。将新批一次改名为 `assembly-prep-台本版本-累计件数`，保留上版及原音。每层保留 `receipt.json`、`role-selection.json`、`selected/` 和 `audio-index.json`。首次成功返回 applied。丢回执沿同签认查已存在的发布，重复读取返回 already_applied，不改文件或计数。冲突、未知暂存、不同回执占用相同原槽均停在核账。
4. 正式查询使用以上统一入口。旧 assembly-v2 和原 45 件索引作为基线保留。核收检查 `index_sha256`、`verified_pieces`、`missing`、回执 ID 和实际清单。整集未齐保持 held。角色结果中 adopted_internal 绑定实际选版，source_disposition 与 integrity 仍描述原音，不凭原音的待证状态重复送听已采用件。不同版本不得混用。

## 生成计划与质量检查

新 claim 采用 v2 请求，锁内首次消费前固定计划、目标原词摘要、角色风格、模型、语种、seed 和策略摘要。已冻结的 v1 请求继续原样读。生成计划沿凡人仓 scripts/audio_pace_policy.py 的 plan_generation，参考句只继承获准设置和结构化角色经验。按冻结字数生成目标时长和节奏，不移植旧句对白或慢读指令。95%–105% 为目标，75% 仅为下限。动态上限与目标时长分开，保留整句结尾、可修复慢读余量和短句保底。超过原锚或宿主硬上限的必要预算在认领前停止；仅额外余量不足则记录警告，不加额度、不自动拆句。

[完整性检查](../production_cycle/audio_integrity.py)分别核 PCM、结束证据与同版原词和尾词。原始终态无结束原因时只报告推测，缺少可靠内容证据不自动调速或采用。检测使用去局部均值的信号能量；直流偏移、长低能、长空白尾、末帧活跃和疑似触顶均保留诊断。模型转写只作线索。一次生成结果为 complete 仍须查独立质量状态，不能据此签认。

```sh
../decision-service/.venv/bin/python -IB deployment/production_cycle/replay_audio_integrity.py "$export" \
  --samples-per-frame 1920 --codec-rate 24000 \
  --adoption-receipt 122/CLOU-122-review-adoption.json --adoption-receipt 123/receipt52.json --expect 16 4 12
```

导出目录按原件保留 generation-audit.json、分卡 final.json、ASR.json、原 WAV 和选版。回放只反映导出时点，正式入账与否还须核实际索引。

## 发布、回退与证据

从 multica-4-dot 根目录，先验证两仓同版源码及项目规则。在 Win 按内容摘要部署读取、首录与选版适配器，保留原 pace-v1，随后在 Mac 原目录暂存。切换前查在途、活动锁、待送及执行票。按原 Skill ID 和逐次修订号同步有变动的附件并复核挂载。

```sh
py=../decision-service/.venv/bin/python
"$py" -IB deployment/fanren-audio/install_roles.py stage
"$py" -IB deployment/fanren-audio/install_roles.py verify
"$py" -IB deployment/production_cycle/rehearse.py
"$py" -IB deployment/production_cycle/install.py stage
"$py" -IB deployment/production_cycle/install.py audit
# 候选发行的 entry.py audio role-check 两卡，确认范围、无冲突及无在途后执行
"$py" -IB deployment/production_cycle/install.py enable
"$py" -IB deployment/production_cycle/install.py verify
"$py" -IB deployment/fanren-audio/install_guard.py verify
```

回退先停新并确认在途及两处待送为零，保留原卡回件、采用目录和旧认领。核对 [共享安装器](../production_cycle/install.py) 的 `PREVIOUS` 和宿主保留包。用 `"$py" -IB deployment/production_cycle/install.py restore-previous` 恢复相邻发行，再用 `"$py" -IB deployment/production_cycle/install.py audit` 读回活动摘要。回退后维持停录，复核当前选版及回执兼容性，不自动恢复旧单。不要撤销原桥保护或改写 Win 原目录。Skill 如需回退，按回退前最新修订逐件还原原附件，遇并发改动先合并。Win 无常驻启动器，Mac 版本选择对应目录。428bf449 有子进程身份核对故障，回退到该版只允许对账。

下列为放行前的历史基线。Mac 发行 `8c77d2c52882bc3f76c7bfa80f052a42345b8e49c6324144eb4115bb9b275d54`，Win 读取器 `1d057b34dd0f32d2c29f859dd06e0a43389cea1ab3ea2851abf8b483f6b3ebe0`，qwen-tts-skill 修订 38。

## 2026-12-13 放行前只读验收

两个负责人 Run 在原登记线程分别串行执行 inspect、recheck 和 role-check，六次均退出 0。独立读取两卡正式文件和受管角色范围，候选与启用后 JSON 逐项一致。原声源结果不变，新的采用状态均为 adopted_existing，待送与后继均为零。

| 原件 | 已采用版本 | 角色范围与原生状态 | 可领 |
|---|---|---|---:|
| [122 负责人回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26db6-6a09-7610-8c33-70d78909ea49) | P005 r2-trim-tempo110，41ba2b03…，原音 pending | 青元子 d5d8f483…，8 槽待原生首件采用 | 0 |
| [123 负责人回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26db6-409e-7c1b-a657-4b6f4aeadb34) | P005 手工停顿版，fdcefec5…，原音 not_met | 虚灵 08d4cd64…，7 槽待原生合同 | 0 |
| 同卡青元子 | P016 仍用原音 2a9cd30a…，fresh1 只作试听 | ea43ddb6…，1 槽待代表句及参数核对 | 0 |

[122 试听反馈](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26da7-d0d8-71f4-8112-b42a542e0910)和[123 试听反馈](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26da7-d28f-74eb-b62e-58077a3fe96f)按三个指定版本的整体认可保留，未替代逐项签认。P016 的 1.30 倍专项不改。两集各 45/53，Win 单集目录 WAV 数量分别维持 122、81，16 槽无新增认领。回退、重复处理、错版与生效放行只作隔离验证。没有用生产生成验证放行。

复验覆盖 multica-4-dot 的 production_cycle、fanren-audio、fanren-cover 三套共 103 项，另有 19 项音频登记和 8 项封面登记检查。fanren-work 全仓 185 项通过、177 个子测通过，1 项要求另一个本机私批候选服务的测试跳过。

## 角色首录实卡 · 2026-12-13

Mac 当前发行 `a2336583fc944cb41b26f5893b82dbad5a88e2645f636debf5b5de45d03a4a2a`，Win 发行 `625f535eab37e511571753741b40320162acb6cfe3cc3919ae9c5da36992674f`。qwen-tts-skill 由原修订 38 更新到 41，原 ID、正文、31 个附件与负责人挂载均读回。本次改动包括计量规则、角色参照说明及首录使用说明。未修改 121 及整篇验收依赖。

| 卡 | 原负责人 Run | 原音达下限 | 修复版达下限 | 隔离 |
|---|---|---|---|---|
| [122 执行](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26e38-e4b3-7058-b214-4b48423fabf4) | 01a26e2c-25a4-7a1b-8eae-7fe2cc49b9b9 | 无 | P013、015、017、024、037 | P026、030、033 |
| [123 执行](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26e42-84e7-71e8-82e3-11ab0a548380) | 01a26e38-ed99-764e-aa9d-ed060f5fa060 | P010、019、023、025 | P007、021、029 | P032 |

两集各 8 个稳定登记，逐一比对原卡签发、原窗和归还、Win 认领、请求、生成开始与返回、监督终态和实际 WAV。16 个 action 各生成一次、每次一份波形、子进程均清零。11-05 历史 19 窗，本轮新增 17 窗，合计 36 窗全部归还，其中 P013 首次启动零调用。原生 `role-check` 三组剩余可领 0。原 P005 选版摘要不变。两处待送 0。录音完成不代表业务采用或整篇验收。

- [122 听核包](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26e39-b8a6-748f-9044-49cb39664732) `a44cc865d3a2e4c072f9ce89b582962e8470d86e107a929e8e9484046d448b0c`。五件是独立的离线处理副本，在低电平区间缩短停顿、5 ms 交叉淡化。P015、017、037 另用 atempo 1.10、1.08、1.29，须核听是否自然。保留原音、每处切点、测量和完整邻句。该离线处理仅用于人工复核，未改变自动停顿修复的静音阈值。P026 仅识别出单字且尾部有持续高响度信号，隔离不播放。P030 缺“金兄”后文，P033 末词未证。
- [123 听核包](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26e42-bf85-7b9b-9443-4ec5555fd724) `5279d694285f74d5c7b4b825d3094aaa7fca9022fe1eab1d307b893ee5d5b5fd`。三件使用原停顿修复程序，P032 止于“那时心魔一起”，后文未证。两包均已从原卡下载核摘要。
- 两集四件隔离原音时长均为 38.32 秒。保留冻结请求及疑点，不将该时长单独当作技术根因。离线 SenseVoice 仅作缺词线索，绝不作为听核签认。语速用原冻结稿字数估算。
- 回归覆盖 production_cycle 32 项、fanren-audio 70 项、fanren-cover 23 项。相邻回退、认领后换版与未明拒绝重入已隔离验证。凡人仓 188 项通过、1 项跳过。受管发布期间只切换无在途版本，Win 无独立调度。

### 首录后的独立听核

[122 DSH 回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26e5f-9052-7b54-aa21-fee989f07b59)与[负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26e61-4749-79a8-8b0e-1f23662bdfdc)记录五个完整单句及接话。11 个离线模型 Job 均退出 0，P037 连听原回包在 UTF-8 字符中间中断，P015 后接完整邻对超过 30 秒未输入。保留原始字节，前项不补造回包，后项不裁切。五件去重目标音频约 54.84 秒。

[123 OMP 回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26e89-1a0a-7f13-9701-68ec9a2e27a3)与[负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26e8b-7e6f-761a-b121-389aec628ca8)记录七个完整单句、六组三段接话和 P029 两组完整邻对。15 个模型 Job 均退出 0，已核释放。P007、021、023 接话输出有中断或重复，未据此判定音频有同样问题。

两批实际输入是同版 WAV，模型转写与台本有分歧。没有真人覆盖，未签认实际读词、声线、剪点与接话，未自动写入采用或改动装配。接续时只核原件同摘要缺项，不重启原模型听核。四个隔离槽保留未完成，不能从本批授权再领一次。

## 2026-12-13 新批签认、正式装配与离线验收

上节为模型听核时点的历史结论。其后公子明确试听并同意 12 句限定内部采用。按原确认、负责人原件和指定的 review WAV 正式入账。真实装配运行使用 Mac `010ccb6f4b88`、Win `d12fced89953`，后续完善采用状态及导出格式。最终 Mac `9308f05292d23d85b184c0a62670e105cb37a4237682214d566539be4981c501`、Win `b962f1fcb97a19b3aa07a5abfad7c8834d6f86739d642e0902a3324e6ec67a18`，原 qwen-tts-skill 修订 44，31 个附件，现任负责人挂载保持启用。

| 原卡 | 原签认与受管 Run | 正式结果 | 当前缺槽 |
|---|---|---|---|
| [122 归档与索引](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26ec4-c59f-70ef-aac6-9a7f729289f9) | [五句](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26ea3-1e2c-76e1-baea-45f191b99497) · `01a26ec1-e009-709f-aeae-c2b15ca76ba8` | 45 → 50/53 · 清单修订 62 | P026、030、033 |
| [123 归档与索引](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26ec4-4f11-7205-bb04-6583f52994cd) | [七句](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26ea3-f39f-7ab7-baac-73dc5d47ce13) · `01a26ec2-1c45-7478-85df-b7dfe29b0ac5` | 45 → 52/53 · 清单修订 39 | P032 |

- `clou122-1107/assembly-prep-v1-50/audio-index.json` 的 SHA-256 为 `d305517d55e6112f9931289d239240f3f3f8b2714b7277cbff4d45c3c8e6d73c`。
- `clou123-1108/assembly-prep-v2-52/audio-index.json` 的 SHA-256 为 `ba9317257f82f4d921eb8b12c83d74aef45a0137fe024be33cb86d3830b7ac4c`。
- 两卡各一次实际导入，核对旧 90 件每项完全一致。新 12 件与选版 SHA 一致。正式导出与原帖附件逐字节一致，重扫同一回执均返回 already_applied。所有旧 Job 及终态摘要保持不变，可再领取 0。121 未动，整集均 held，无母带或发布。
- 16 个原音按原模型配置、实际 WAV、冻结台本与签认回放。四个 38.32 秒的异常原音都进入 technical_hold。122 P026 有直流偏移和长低能量段，P030 末尾低能量约 13.52 秒，P033 与 123 P032 末帧仍活跃。触顶按原始长度推测。其余 12 个原音没有这些技术风险，原词及尾词保留原证据状态，选版分别读回 adopted_internal。
- 新策略在同一批文本和声线上只计算计划。加入可修复停顿余量后，12 个已采用样本中预算短于原音的件数由初稿 5 降到 0。P026、030、033、032 的计划分别为 128、328、258、480 token，后者额外余量受限。数值是容量，不能视为实际语速。未追加额度、未调用合成模型，不能由此断言四句已修好或未来达标率提高。
- Win 临时目录用模拟模型与监督终态验证真实子进程路径，覆盖旧请求、新请求、触顶隔离及超预算认领前停止。共享引擎 41、音频 78、封面 23 项通过。相邻回退与重新启用在隔离检出验证。回退必须保留所有正式索引、附件和认领目录，先核在途与待送，不能通过切回旧版恢复任何生成许可。

## 2026-12-13 四槽补录执行回执

Mac `9763c5428bc243bef927363da7d97454464c5b50c51747ba43e4f2c4b27707ae`，Win `92b02e6e7eb3cc226266bf2102c247a1d98d12a9fd4518b36d1872180f923686`。原入口只放行三加一槽，生产前后比对 16 个首录记录无变化。四个 Job 均退出 0，余进程 0，各归窗一次，回读可领 0。逐份核对 Win WAV 与原卡附件字节一致。隔离验收 41 项引擎、80 项音频、23 项封面通过，已演练回退到 9308f052。

| 原卡与回件 | 槽 | PID | WAV 摘要前缀 | 时长 | 按稿估速 | 初检 |
|---|---|---:|---|---:|---:|---|
| [122](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26f0f-0d13-7909-be20-c29a216a0bf9) | P026 | 19944 | fc81031e2865 | 10.16 s | 45.63% | 低能量 3.10 s，隔离 |
| 122 | P030 | 45516 | 9f5bab3e3045 | 26.16 s | 56.48% | 静音尾段 1.72 s，隔离 |
| 122 | P033 | 43264 | 254d7aaed015 | 20.56 s | 52.46% | 达推测长度阈值，隔离 |
| [123](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26f09-d7ab-7821-a867-f4fe9a47414a) | P032 | 42448 | ee30cbb5f43d | 27.44 s | 74.11% | 未触发技术告警，原词和尾音待核 |

122 三件长度均到各自推测阈值，未收到实际终止原因。离线转写中 P026 止于“还有”，P033 止于“交到人”，P030 到“分量”。123 P032 转写到“过关”。转写只作排查线索。原 75% 下限不变，未自动调速或采用。

[123 OMP 独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26f11-4f8a-76bf-8b6d-b1b26ab97962)的 CPU 任务触发 GPU 空闲显存保护，退出 3758292996，无音频编码完成证据和有效回包。两组接话各超过 30 秒，未送入。保留原失败回执，技术测量与实听分开计。此时正式索引为 50/53、52/53。

## 2026-12-13 P030 隔离原音的同源修复版

Mac `a742d6d6ab4dc4fcab96175247f9a1ea050ada8a14f1afe261007da32554db5b`，Win `3d74d116e7727b90f03166493a695f9eaa348c604ca879041f753fdb3f633a75`。本次只接收 [122 P030 选版](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26f96-d04d-7525-88fd-e26f18adab78) 对应的修复包。沿原入口核对[单独独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26f9d-0cfe-7dc5-a002-af9e79a96b2f)的原生作者、触发与完成 Run，以及[负责人签认](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26fa1-0b2c-7c08-a6bc-a3f9bdac859f)。签认 Run 完成后预检，沿签认帖定向入账。Win 从原音按切点重建保留的 437177 帧，逐样本比对修复件并复测技术风险与语速。未匹配的隔离件继续拒绝。原音仍为 `quality_hold`，不能直接采用。

仅新增 P030，正式索引 `assembly-prep-v1-51/audio-index.json` 摘要 `07340100e5c9bb2b08e8a994f660f29c8ff83420f622c5428c820c4702220560`。51 件摘要均核符，重查同号为 `already_applied`。P026、P033 仍缺，保留逐字、听感与接缝疑点。回退到 9763c542 时保留已签认批次与隔离原件，勿重办。


## 2026-12-13 签认后接续与修复证据复验

Mac `3260be43a377e08aa6646720bd073f5812cb84f96835f8d823687d15decf3c0a`，Win `206a0289ceeab8c4d3783de357b507a8d5959b8f777d925c5cb1a2cc7ec48f11`。原 qwen-tts-skill `b0d5f029-f129-4a87-a692-84d73d677595` 修订 44 → 45，仅更新接续说明，正文与其他 30 份附件未改，负责人挂载启用。回退先停新签认并排空，依本页相邻发行流程恢复 a742d6d6 和对应 Win 3d74d116，用当前修订恢复原说明。新版修复签认若未入账，旧版只能对账，保留原包和签认，恢复兼容版后核原号接回。

| 原卡与签认 | 切换前后正式索引 SHA-256 | 结果 |
|---|---|---|
| [122 P030](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26fa1-0b2c-7c08-a6bc-a3f9bdac859f) | `07340100e5c9bb2b08e8a994f660f29c8ff83420f622c5428c820c4702220560` | 51/53，437177 帧一致，原音仍隔离。P026、P033 未入账 |
| [123 P032](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26f5e-ebd0-767f-8031-3b5debd465c0) | `ee460973e6d7b3f35c46f2a580f55140afd67b1d9141c9fc207ba8a2f3d8e7ef` | 53/53，649920 帧一致，仅内部装配齐件 |

- 生产只读。两卡重新下载原签认和听核包，按原独审作者、父帖、Run、原音和选版摘要复核，逐样本重建。候选与正式入口分别运行 assembly-check、assembly-plan、adopt-preview、role-check。两份预检均为 already_applied。16 次首录和 4 次补录的登记、Job、终态与 WAV 摘要保持不变，可领 0，待送 0。
- 隔离验证。用 50 件和 52 件历史索引、原签认字段和原音，在副本上模拟新交接标记及结构化回件，替换原生发帖、远端读写和主机环境，执行 sign-role、实际 prepare 和剪点检查。分别模拟签认与发布已成功但响应丢失，重入后每卡仅一次模拟签认和一次模拟提交。另验临时目录原子发布与篡改拒绝、相邻回退。引擎 45、音频 83、封面 23 项通过，凡人仓三组相关检查 13 项通过。
- 两份旧签认未重发。新入口首次线上签认及增量入账仍待自然单，未证明整集验收、母带或对外发布。

## 11-08 v2 整集装配与恢复

11-08 只使用[只读单集验真](assembly/selected_episode.py)。在 Win 单集根以原 Qwen Python 执行 `& $py -IB -X utf8 tools/selected_episode_check.py check`。固定索引 ee460973，四文件读取器 c62ed591。旧整包已退役，禁止从旧命令的缺件诊断重录或恢复交付。输入变化需按原卡核收。

[原卡交件](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26fd8-974f-739a-a5d3-742ba81c0837)的母带和 MP3 均为 12088560 帧，24 kHz，503.69 秒。抽取母带的 53 个保留区间逐帧与原 WAV 比较一致，填充区均为零。155 条字幕与冻结稿 2288 个字符顺序相同，无越界或重叠。转写分歧、真实听感和核签须另读原卡。ZIP SHA-256 为 `a9180950e390f9508a06a87fcb148daa87e4c5d1284d324881ed2b9b293e3e19`，复核返回 VERIFIED。

## 11-07 v1 受管分段补录

[原授权](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26fd3-de27-757b-b991-f21f911c729a)只覆盖 P026 和 P033 在正式索引中的两个缺位。按冻结稿句号切分，使用 Unicode 码点左闭右开区间。P026 为 [0,5)、[5,21)，P033 为 [0,8)、[8,35)、[35,52)。保留 C139 Ryan/960901。逐段从上次隔离登记和区间标识推导唯一登记号。Mac 3c2a0c99adbd，Win 77759569eb34，上一版 Mac 3260be43a377 保留。

本次只由[负责人原 Run](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26fd8-b750-7cf4-9c26-0d2b933fb815)在原 11-05 窗串行执行。复查用 `audio-cycle role-check 01a22d2f-87b0-7b0e-a023-b9154df34c60`，看原目标的 segments、原窗和归还。Win 证据在单集 `role-first-v1/segments-1/{claims,native}/`。首录和整轮补录账不动。已落认领即耗尽该段额度，后续只查原件，失败或未知不补次。原音异常按段隔离，未证实词句完整时不能自动调速或采用。回退先停写、核清在途及归窗，保留五段认领和原件。旧版看不到分段记录，不能用旧版重新签发。

[五段执行回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26fdf-bd94-776d-ba21-a7bbf477e16d)及原始 ZIP `cd4d204acf8eddceaf84d0c5d0f370ccdfc9c084ac00ff86821dd4550f43080f` 已复核。五笔登记对应五个不同 Job，签窗和归还各五次，退出均为 0，余进程和可领均为 0。原首录、补录及 51 件索引保留。下表中最长有效时长以冻结稿字数及现行 75% 下限估算，实读和听感仍看独审。

| 分段 | PID | 原长（秒） | 有效时长（秒） | 最长有效时长（秒） | 按稿估速 |
|---|---:|---:|---:|---:|---:|
| T026_000_005 | 9936 | 3.76 | 3.579 | 1.243 | 26.03% |
| T026_005_021 | 16740 | 6.16 | 6.005 | 4.349 | 54.31% |
| T033_000_008 | 22776 | 3.28 | 3.157 | 2.174 | 51.65% |
| T033_008_035 | 39084 | 10.96 | 10.212 | 7.455 | 54.75% |
| T033_035_052 | 17892 | 3.68 | 3.493 | 4.660 | 100.04% |

P033 中段疑似达到生成上限，未报实际终止原因，技术隔离禁播。独立的离线转写止于“总得把东西”，末段则到“便是”。首录 15–27 秒的转写覆盖“总得把东西交到人手里”，仅为后续核查来源线索，不解除隔离，不凭转写拼接或采用。P026 首段低电平停顿不足以补足 2.336 秒差额，不能仅剪停顿即判通过。

## 两张原卡的审核边界

2026-12-14 [G8 核签](http://10.207.56.3:3000/cloud-work/issues/CLOU-115#comment-01a271d4-a439-784c-bea2-752912fc8ead)仅限 11-08 v2 原三件包内部交付。[123 结案](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a271d6-42f0-7c74-965e-52eb43f74b2f)修订 49，[篇章回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-115#comment-01a271d6-ff46-727d-b30d-15d1df9b82e1)修订 28。122 五段只读核账，保留 51 件正式索引和原认领，不再签发。重建本批发行时配套使用 fanren-work 提交 `2de04ba6417e432f0763560a009a270da5107e3f` 的三个语速脚本。

[123 独审原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26ffd-ab3d-7340-b6cc-adcb4c1fc66d)和[质量队长汇总](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a27001-fa36-7b99-9533-bb4299a73694)确认三件、53 槽、52 个间隙及字幕结构。检查 MP3 应用解包后可寻址文件。管道解码会在末尾多留 575 帧，与最后一包的 discard_padding 一致。详见[实测](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26fed-51b4-7783-9912-f95a3c20df08)。十个实际接缝共 60 秒为模型抽核，真人覆盖为零。保留 45 处识别差异、P007 长字幕、P016 单件例外、P032 近下限风险和封面端裁切，负责人已沿[原篇章交 G8 判定](http://10.207.56.3:3000/cloud-work/issues/CLOU-115#comment-01a27002-9833-7234-ac14-d645ed069474)。技术通过、内部核签和发布分开记录。

122 [可听四件单独附件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26fe6-151a-78ca-802f-6678e1a2a579)分别与生产回执同摘要。共享机器上[原审核岗恢复](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a27004-2fe5-76ce-8c5a-7cf326c964e3)只核这四段。技术隔离件没有列入送听。

[122 原岗听核回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a2700f-c7c4-7ddf-bd08-ffc213568516)覆盖四个新段 16.88 秒及 P026 直连重复输入 9.92 秒，五个模型 Job 均退出 0。单段盲听对 P033 末句给出含“便是”的同文回复，其他三段仍有分歧。无可靠实听或可证安全剪点，未自动采用。审核岗当时未取到项目配置，统筹已用同版策略、实际 WAV 和本集 sample_peak 口径[独立复算](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a27010-7481-7d02-97cf-7a2a668d5cc0)。不得用 11-08 的 frame_rms 口径替代。
