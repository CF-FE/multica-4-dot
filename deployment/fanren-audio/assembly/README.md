# 11-07 v1 历史装配回放（40 → 45 件）

本节记录历史方法。现行[角色读取器](../role_reader.py)的切换方案见末节，历史发行仅在隔离环境复核。请保留固定读取器、原批目录和回执。缺槽按[正式索引](../role-scopes.md#正式装配与角色回执)核对。11-08 的独立工具见[整集装配与恢复](../role-scopes.md#11-08-v2-整集装配与恢复)。

适用 [CLOU-122](http://10.207.56.3:3000/cloud-work/issues/CLOU-122) 已批准的五个指定版本。供后续单集复用的方法是分开核历史回执和当前适用性，再校验新增选版与旧槽无冲突。此发行中的授权、冻结稿和原 Job 只对应本次五件。未改录制入口、GPU 排程或额度表。

## 历史批次核验

win-work 单集根目录为 `D:\fanren-workspace\clou122-1107`。从[正式入口包](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26d5b-c387-7dae-94c4-490eb28d0c2b)取附件，原包 SHA-256 为 `6ef3634012c1ac0f18513d55b5ef1d5d97a11fb500e98a44cd4587caef5601b3`。在已有授权的 Mac 工作目录解包，使用原 SSH 目标。

```sh
cd assembly-v2
shasum -a 256 -c SHA256SUMS
python3 -IB -X utf8 authority.py "$win" assembly-check
python3 -IB -X utf8 authority.py "$win" assembly-plan
```

Win 同入口为 `tools/assembly-v2/assembly.py`，读回使用相同子命令。正式索引每次从原采用账重建，校验器对原槽、声线、文本片段、音频字节、帧数、覆盖范围和重叠重新核对。只有 `ADOPTED_INTERNAL` 且逐项校验无误才计入指定选版。`preview` 在未入账时只读预装配目录，`PREVIEW_ONLY` 不计正式账。整集 `held` 且有缺槽时禁止生成母带。

## 如何验证历史兼容

- 原 P003 工具把历史策略摘要绑定到现行文件路径。策略由 80% 更新到 75% 后，原件虽然满足两条线，读取却在比对策略摘要时中止。新入口只在私有加载的历史读取模块中切换至固定快照，退出时恢复路径。原量测器、历史策略、原 Job、批准、采用回执和 WAV 的原有校验全部保留。旧脚本仍供审计，不能单独用它统计正式账。
- 仅为校验历史摘要，取当时回执中的未决清单，与原 40 个完整条目重建历史索引。五槽只允许原等待状态或后来已有的旧候选低速退件状态。其他后来合法新增的条目保留在现行索引中。遇到重叠、旧项变化或未知目标状态时停办。
- P003 和五件分别用现行策略重测。按冻结稿汉字数估计语速，不据此断言实读完整或接缝合格。副本通过原请求、原声源摘要、Job、用户确认包、负责人预装配索引和选中 WAV 摘要绑定。应用时读取当前负责人活跃 Run、原评论分支和附件。使用原无终端 SSH 挑战回读，不传 Multica 凭据。
- 一次性发布目录为 `continuation-approvals-v1/adopt-01a26d44-v1`，含 `adoption.json` 和五件 `selected/`。同卷新建、复核后一次重命名。并发以已出现的正式目录为准，复读全部内容。断线先查正式入口和同号暂存目录。禁止覆盖、补造或按未知状态重投。

## 复建和回退

用[原批准包](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26d44-040b-737f-a3d1-981df7b43090)、[P003 原工具包](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a24f42-66a6-7636-b2e3-8ae2412f9356)及 fanren-work 提交 `1222061094c111b701bdcdb67b75f6c24ce975d8` 的 `workflows/pace/project-policy.json` 在隔离目录复建。部署以 SHA256SUMS 的摘要 `2a87b7e5fa458a378cb2955c58698ff3db73c0efcaa6476f5fe1aea03fb6432e` 和七个包内文件为准，ZIP 的时间戳可不同。不要用现行策略替代旧快照。

```sh
python3 -IB build.py CLOU-122-v1-five.zip clou122-p003-r7-original-adoption-tools-v1.zip project-policy.json rebuilt.zip
unzip rebuilt.zip -d verified
python3 -IB check_release.py verified/assembly-v2
```

发布前在同卷独立目录逐件比对，再运行只读核查及预检，确认原卡无撤回、无同键在途和竞争后才将目录改名为正式入口。已办完的交接不要重复执行。异常时先停新写和后续装配，保留原账、正式批次和现场证据。恢复已核实的同版入口后重新核对回执、40 个原件和五个选版。旧工具只覆盖旧范围，不能据此回滚业务账或重新放行。

## 2026-12-13 实卡读回

[原交接](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26d5c-6174-7be6-b7d7-1f2bc74462af) 的负责人 Run `01a26d5c-618d-756e-a8b8-9838167a0d53` 已在[原分支登记](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26d5e-1a04-70ae-8e28-7dad0bc92688)。复读[负责人采用回执与校验附件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26d5f-a34d-7892-bf3c-e269e155ad01)和正式索引，原 40 件路径与摘要不变，五份新增 WAV 与批准包一致，45/53 件校验错误 0。历史 P003 采用回执仍为 `3ee8e109…`。余 P013、015、017、024、026、030、033、037 仍缺可采用音源，本轮没有重录。[总卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-115)四集已采用源位合计 200/221。整集仍待齐件、接缝核验和验收。

| 原件 | SHA-256 |
|---|---|
| 历史 40 件索引 | `7e3cd35fb401f725698ecc81b48e774af1f8344d06912719eb367b1cf313853f` |
| 恢复 40 件、五项空槽原因更新后 | `3e150b05fd92d951ff9205e0946634c3c81a6a632bf7bd4cc389d6061e8628d5` |
| 五件正式采用回执 | `1746bd30eb153389a87048c7c53ba381c3ed22cef7b5bbfb9365d58390943743` |
| 正式装配索引 45 件 | `03e0a6d3ce44c78d9d505f2f0782a132d5c0580239bc9f659cdd2fb92c14dbc0` |

## CLOU-123 只读验真迁移

2026-12-17，Win 工作目录 `D:/fanren-workspace/clou123-1108` 仅使用原 Python 环境运行 `& $py -IB -X utf8 tools/selected_episode_check.py check`。历史部署源 selected_episode.py（已退役），SHA-256 为 `b2bffb4557dbf0ea973d79e01a31920cbe87f15fc156b16adc6589ffa17680e6`。非 check 模式在读取证据前拒绝。正式装配、转录、恢复、交付和外发不经此入口。

[freeze_reader.py](freeze_reader.py) 仅用于离线重建。用 `python3 -IB freeze_reader.py <已解包原目录> <空输出父目录>` 核完整历史包，再截取验真依赖。历史部署仅使用输出的四文件目录 `c62ed591c64026e90efa730f1dde2754d27c5dea7d1c786aa8809f1cba1cd41f` 至 audio-speed-runtime/role-readers。原始代码不得回填运行目录。重新验真需 53 件、无缺失、无异议项、索引摘要 ee460973 与脚本固定值完全一致。

切换前后实机均核到 53 件，通过只读检查。无效模式退出 1。两版旧入口、206a0289 包和此前 17 份退役脚本共 29 文件，归档在 audio-speed-runtime/retired-c123-readonly.zip，SHA-256 为 `935ab4f9ff3ff451f2b85b976d1d31f204bc0ff0dc082c09d58540a7281eca31`。解压核全部文件摘要后已移除散落脚本。只剩 cdc29186 包含 win_role.py。归档防止沿旧路径直接运行，仍需独立约束宿主解包和模型直调能力。


## 2026-12-18 纯数据回放

[assembly_history.py](assembly_history.py) 与 win_assembly.py 在角色包同级部署。CLOU-123 另以相同内容替换单集 tools/selected_episode_check.py，运行目录和 check 命令不变。原 c62ed591 校验器和单集工具均曾导入 continue_episode.py，不能靠限制命令名隔离历史写代码。新验真只解析数据，不导入旧脚本，不生成音频。新入口的实际部署以宿主读回为准。

- CLOU-123 从固定 45 件索引和 P005 采用回执核到 52、53 件，逐层核已封存角色选择、负责人回执和索引摘要。逐件查冻结原稿、清单、说话人、文本切片、完整覆盖、WAV 摘要、PCM 格式和帧数。出现更高批号时停止旧版验真。
- CLOU-122 从固定 50 件索引反解本批新增的五个原槽，必须逐字节重建 03e0a6d3… 的 45 件底稿，再沿原选择链前进。T007/T009 的 repaired.wav 顶层 bytes 记录修复前大小，按原封存回执中的 final 摘要和帧数验证修复件，仍核实际 WAV 原字节与 PCM 长度，不改写史料。
- 本轮以 Win 解释器从标准输入加载新只读代码，核 53 件 ready，45 件及现行 51 件 held。CLOU-122 尚缺 T026 和 T033，不补造文件。仅验证原输出可回放，不证明新采用、真人终听、母带验收或外发许可。若取证失败，保留原始数据，停止依赖步骤，不恢复旧写者。
