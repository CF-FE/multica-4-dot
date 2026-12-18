# 凡人项目的动作、写入点与授权核验

2026-12-17 入口核对与分批发布。腾讯 cloud-work 项目 `be3d81b3-9bbd-4b58-98f6-6180911cea96`。本页标明实际入口及验收判据。代码中存在命令、策略或检查，不证明运行中的写者已强制接入。生效范围以部署读回和对应执行回执为准。

## 原卡与分工

- [CLOU-121](http://10.207.56.3:3000/cloud-work/issues/CLOU-121) 保留修复件 B 内部装配和 C053 声线、节奏样板采用。代表轮登记的最新状态以[原号核源和执行回执](acceptance.md)为准。四槽及 `9517ceed` 继续停领。
- [CLOU-164](http://10.207.56.3:3000/cloud-work/issues/CLOU-164) 和 [CLOU-165](http://10.207.56.3:3000/cloud-work/issues/CLOU-165) 已按工程范围完结。音频与封面自然样本由负责人沿 [CLOU-169](http://10.207.56.3:3000/cloud-work/issues/CLOU-169) 收集，盘点时为 backlog。[CLOU-148](http://10.207.56.3:3000/cloud-work/issues/CLOU-148) 在审核中，既往批次领用与实际采用分开记。

## 执行入口矩阵

以下为接入前事实和分批验收条件。L0/L1 在已获准的原生范围内读取、检查和隔离测试。实际后果更高时按可信动作策略加严。

| 动作 | 真实写者、权限与状态 | 必须核对的证据及旁路 |
| --- | --- | --- |
| 样板选择、正式采用 | 负责人沿原评论核问题和答复。记录意见为 L1，实际改变生产选版为 L2。Mac 的 audio-cycle 分派 adopt-role 和 sign-role | 绑定候选、用途、时序、作者、版本和异议。样板意见不扩张为批次许可。手写采用文件需由下游重新验真 |
| P023 资格登记 | 负责人活动 Run 经受管客户端提交，腾讯 Guard 的 execution 行为登记结果，L2 | 当前授权实例只覆盖该登记。核 [Guard 回执](acceptance.md)，不以余额、预检或技术独审替代业务签认 |
| 音频领用、正式录音、批量与返工 | Mac 的 [role_record.py](../../deployment/fanren-audio/role_record.py) 复核窗口、原生派发和负责人 Run，经受管桥接到 Win 写者，L2 | 逐槽核对象、版本、可用额度、窗口、执行号和 Job。登记器、直调脚本、底层语音服务、历史包分别查控制。复用既有文件先对账，不因换班重录 |
| 封面返修、领用与生成 | [cover-cycle](../../deployment/fanren-cover/README.md) 由负责人派发、原设计师在指定 Run 领用及交件，宿主 cover/slots.sqlite3 防重。受限资源为 L2 | 区分本地排版、获准生图和正式采用。原生工具直调不经过本地领用账，须另核工具回执和实际数量。交件摘要不能替代独立视觉验收 |
| 整集验收、发布 | [episode_delivery.py](https://github.com/CF-FE/fanren-work/blob/06f1e70/scripts/episode_delivery.py) 的 collect 核交件，正式 accept 按 L2 核验收人和结果摘要。实际发布按 L3 管 | 状态文件与验收记录不等于外发。未证明发布渠道、人工上传和第三方客户端均接入；视频仍未启用。无独立发布许可不得外发 |

## 原生答复与实际写者

以下按[动作表](../policy.py)和业务调用点核对。新来源复用工作区原生 owner/admin 对唯一问题的明确答复和指定岗位的独立业务审核。绑定只确定授权范围。接入 [external_effect](../guard_writer.py) 的写者沿原项目、动作和冻结对象生成同一执行号，执行前重验。消费只证明已提交执行意图，writer_returned 只证明写者返回。新来源在各宿主的真实执行均待自然样本验证。

| 动作 | 当前调用点 | 仍须核实的范围和责任方 |
| --- | --- | --- |
| sample.adopt | [role_adopt](../../deployment/fanren-audio/role_adopt.py) 经 run_delegated， [win_assembly](../../deployment/fanren-audio/win_assembly.py) 验实际写入挑战 | 音频维护人核两端相同执行号、候选和挑战。只有原问题明确限定 B 及用途时才按「采用 B」办理采用，不带出登记、领用或录音许可 |
| recording.claim、recording.produce、recording.rework | [role_cast](../../deployment/fanren-audio/role_cast.py) 在 reserve 和 produce 前调用受管入口。凡人仓库的 audio_speed_slots.py 另有领用和返工调用点 | 语音维护人核 Win 生产岗身份、桥与底层模型直调隔离。旧脚本能否继续直调须按宿主复验 |
| recording.batch、recording.reuse | 仅见对应策略，未找到这两项动作的独立受管业务调用点 | 负责人区分逐槽生成、只读复用和正式改版。批量或改变正式状态须在实际写入处核原许可，不能合并推定 |
| cover.claim | [cycle.py](../../deployment/fanren-cover/cycle.py) 在 layout 领用写入前调用 guarded_claim，另核 SQLite 触发器 | 封面维护人核领用号、额度和原账。此入口拒绝 imagegen |
| cover.produce、cover.adopt | 独立制图工具未受控。Win [封面索引写者](cover.md) 在替换装配索引前核 cover.adopt | 设计师与负责人核工具账户、实际消耗和最终 PNG 版本。领用、交件和视觉内审均不能代替正式采用 |
| artifact.freeze | [受管冻结评论](freeze.md) 与制作输入摘要分别核验 | 台本负责人核正式版本写入与人工替换权限 |
| episode.accept | [b537fa0](https://github.com/CF-FE/fanren-work/commit/b537fa0) 在最后的检查点事务核同版原件和 Guard，外层脚本及直接 decide 共用 | 原负责人核新流程宿主、旧包退出和真实回程。未在生产做验收动作 |
| media.publish | L3 策略要求独审。尚未核实人工上传和第三方客户端的最终拦截点 | 渠道持有人核对账号权限、发布前重验、平台回执与未知结果恢复。未获原件不外发 |

通用 qualification.register 与专项 representative.register 分开核账。P023 已沿原号登记一次，余量为零，仅查回执，不用新来源重绑或重跑。读原件、记录选择和不消耗资源的隔离验证继续走原生权限。

### 七项缺口的写入追踪

本次只读检查 Mac 的 `production/active` 指向 e662ce16，核对包内三个模块及凡人仓库 69048b3。以下区分业务动作、单纯读取与最终写入。未查到调用的结论仅限这些代码和在用包。

- **批量与复用**。[role_first.py](../../deployment/fanren-audio/role_first.py) 的 segments 校验批次来源和分段范围，真正的领用和生成仍在 role_cast 逐槽执行。[role_record.py](../../deployment/fanren-audio/role_record.py) 的 adopted_existing 和 [audio_cycle.py](../../deployment/fanren-audio/audio_cycle.py) 的 adopted_selection 用于原号核对。不能额外按 batch 或 reuse 再扣一次。音频维护人须对照下一笔合法批次的父许可与逐槽执行号，核实是否存在另行扣费或跨版改选的独立入口。
- **封面生成和采用**。当前包的 [cover_cycle.py](../../deployment/fanren-cover/cover_cycle.py) 对未受控生成返回 cover_produce_writer_unavailable，cycle.py 只允许 layout 领用。独立工具的实际账户和调用仍在此包之外。设计师提供原工具回执，负责人将采用原件与最终 PNG 摘要相核。单独记录交件、评论或图像索引不能证明已控制采用写入。
- **正式冻结**。role_first 读取 freeze_sha256，audio_cycle 的 freeze 固定的是本轮执行计划，两者均不能证明已写入正式台本版本。由台本负责人定位实际冻结原件和最后替换正式版本的入口，再接入 artifact.freeze。
- **整集接受**。旧版 69048b3 的直接 decide 可以跳过外层原件校验。现行 [workflow.py](https://github.com/CF-FE/fanren-work/blob/b537fa0/workflows/episode-delivery/workflow.py) 对 episode_delivery 的 accept 在 import_record 持写锁后重核负责人原件与同版产物，调用 episode.accept。提交后保存 acceptance_execution，才回报写者返回。历史检查点 6e7efb7a 只读，旧版二进制或直接写库仍可能绕过。普通单元和 hold、revise 保留原业务流程。旧在途单由总卡负责人按原号核对，不能直接改版本摘要。Windows 新版脚本已安装，原生生产 Run 未验。
- **发布**。当前包没有可核实的平台上传调用。渠道持有人沿原卡明确最终账号、客户端、发布对象及回执位置。人工入口仍在控制范围外。历史角色样片的公开归档许可仅覆盖原范围，不能推及整集发布。

退出旧路径时核对[桥接退役与只读验真](../../deployment/fanren-audio/role-scopes.md)。已移出的 20 个桥接脚本和改用只读验真的单集旧包，与已删除的 CLOU-99 两个旧直调脚本分开核收。禁用旧路径不等于已证明所有底层凭据均受控。

## 按用途复核执行入口

本轮按实际副作用检查代码。原审批、实际写者的验权和结果证据分别保留，未知事项只阻断依赖该证据的动作。

| 当前动作 | 此时需要 | 留到后续或不重复执行 |
| --- | --- | --- |
| 在授权范围内读取、隔离验证 | 由原生身份和资源范围控制。测试必须与生产资源隔离 | 无实际消耗的测试不要求生产凭据。会扣费、改正式版本或外发的测试仍走对应写者 |
| 音频预演、装配与正式采用 | role_adopt 和 win_assembly 对预演核输入和版本。原地提交仍重核原件、挑战和执行签名 | 已应用的同版同号只查账。正式采用不产生新录音权 |
| 领用、正式录音、返工与复用 | role_record 复核范围，role_cast 在资源写入点校验。运行时身份、窗口、同槽候选和剩余额度影响实际资源消耗 | 不给只读复用新增生成要求。原结果未知先查原 Job，换岗换班不自动重录 |
| 封面派发和回程 | 原生任务、项目归属、负责人、原派发内容及父帖必须匹配。已派发回查只读本地原账及原卡，丢响应时仅在 sending 且有唯一原派发时补记原号 | 不再为已有回执建立 Decision Service 连接或申请写锁。新派发仍按需读取最新观察和适用的审批原件，缺权拒绝 |
| 封面内审、领用、交件 | 视觉内审核同图及实际交付目标。layout 领用仍有配额风险，须经受管入口。交件核原领用、交件人和版本摘要 | 不把文件齐备当作采用。独立制图未证明受控，保留 imagegen 拒绝和旧写者拦截 |
| 整集收件、正式验收和发布 | episode_delivery 允许收集进度。正式接受仍核验收人、原任务及当前制品摘要，已提交同号同版只读回 | 不以收件替代正式接受。episode.accept 的 Guard 最终写入点、人工及第三方发布渠道均须另取实证。对外发布仍按 L3 独审和验权 |
| 原信箱交接 | 按[项目核收规则](../../deployment/multica-backend/README.md#普通单的项目核收)区分核查、回报、定向接续和具名核收 | T5 汇总滞后不阻断可独立核实的普通单。已有在途或回执不重复派工 |

隔离复验覆盖封面 29 项、共同生产引擎 45 项。其中持有其他写事务且没有决策连接时，已派发回执仍能核回；同条件下新增观察读取拒绝。未为复验调用真实生成、付费、验收或外发。

## 发布与恢复

mac-work 的 `~/.config/decision-service/fanren-cover` 由宿主账号管理。盘点时 production/active 指向 `844d83908c2bdc2bf321e90460c6133740c5b7991a20429a6827f37d555451de`。audio-cycle 与 cover-cycle 读取该指针并执行对应包的 [entry.py](../../deployment/production_cycle/entry.py)。包内分开部署 production_cycle、fanren-audio 和 fanren-cover。原生任务令牌由 Daemon 为当前 Run 提供，项目登记身份、宿主桥接权限与工具调用权分别核对。不得把这些凭据交给云端查账者，也不要把共享宿主的文件权限视为岗位隔离。

1. 对照[发布步骤](../../deployment/production_cycle/README.md)核冻结包、当前指针、任务身份、授权范围、原生撤销记录、在途与未结账。仅修改仓库脚本不会切换已安装写者。
2. 按动作逐一验证相同候选的合法正例及错绑、过期、撤销、超额、并发、服务故障和重放。检查 CLI、定时、Agent、MCP、直接调用、历史包和重试是否确实共用受控写者。不能控制的路径保留缺口，不以 Skill 说明代替拦截。
3. 执行结果不明先停相应新动作，沿原执行号、派发号、Job 和制品摘要核对。仅补缺失回程。不得清账、换号、回退至 legacy 绕过验权或自动返还未知用量。恢复前核旧票失效和已用额度。由负责人在原卡分别验登记、业务效果与独审结论。

## 受控执行协议

- 固定写者在原生检查和原号查重后、首次实际写入前调用 [共享客户端](../guard_writer.py) 的 `run_protected`。由项目、可信动作、业务号、资源、版本和写者补充的不可变约束计算执行 UUID。服务端只接受绑定内的 UUID，候选摘要绑定排好序的完整执行号清单，逐次核定剩余额度。签名原件、项目、执行者、用途、有效期、独审和动作等级均须匹配。仅在明确批准按尝试计费的范围配置此策略。签名证据入口见[原件规范](signed-evidence.md)。
- prepare 短暂占用可用名额，过期未消费后同号可重验。consume 在主库锁内重新核撤销、身份与版本，扣一次尝试并登记意图。此前先提交的暂停或撤销会阻断消费。消费后撤销按在途处理。外部效果与主库无法同事务提交，消费后窗口到期、进程退出及写后断连均可能出现已扣一次但实际效果未知，禁止自动退额、补扣或重做。
- sample.adopt 由 Win 提出一次性随机挑战，Mac 主责沿原 Run 重验，Guard 对已提交意图的挑战、任务和执行号签回执。Win 在目录改名前按固定公钥验签。签名只证明本次已提交的执行意图。Win 不接收原生任务令牌。使用独立的 dispatch.key，严禁用作业务签发密钥。轮换时停新并同步公有证书后再恢复。
- writer_returned 由原执行 Run 回报，只证回调返回。失败或丢应答保持 unknown，按执行号核原业务账。发布、生成、采用或整集交付的完成必须由业务原件与原卡核收证明。Guard 既有 P023 的 registered 仍只表示资格登记。
- 盘点时真实生产绑定仅 P023。其他路径已接入的部分在无绑定时拒绝新写。没有为验收创建真实许可。独立生图工具、旧 Win 目录及手工脚本、底层模型、人工上传和外部发布渠道尚不能由此入口兜底。旧 Herdr 单元核收仅供历史，未改写。Win 录音端缺原生执行身份时须先解决身份传递，再核原条件授权，不能移用 Mac 令牌。

## 2026-12-17 实际切换

- Mac 生产指针从 844d8390 切到 ce5c1d6e，复验音频 17、封面 1、无待回传或在途槽位。封面旧写者保护两次检查一致。语速桥 Mac f6bd98f6 / 1f46abb0，Windows bd0c423b / 5a54b541。首次 Windows 命令过长，改为在一次 PowerShell 调用中复用校验函数，保留切换前后摘要检查。Windows 角色包 cdc29186 两个范围只读复验均未加载模型、未写音频。
- 生产周期、音频、封面分别通过 45、87、26 项，登记器两组 19 和 8 项。另验三次丢响应恢复，未调用模型。真实可执行结论限于[原卡回件](acceptance.md)，无录音、付费、领用或发布样本。
- Mac 原 p023-guard 移至同级 retired-292e51d 只读目录。腾讯旧脚本归入切换备份。Windows 在 audio-speed-runtime/retired-292e51d 按包摘要归档 10 个旧包共 17 个入口，移出后逐文件核摘要并设只读。当时保留的整集校验依赖已由下述只读包替换。只读归档不能约束持有宿主权限者复制执行。
- **Todo** 运行时维护人补 Windows 原生身份和旧脚本隔离。业务负责人定位独立制图、整集正式核收及发布的最终写者，沿既有授权分别核证。尚未控制的入口不得据此启动生产。

## 旧写者退出复核

ec91e6c 之后，资格登记只通过原生任务发现当前 grant 实例。P023 保持单次、同版、独立核源和异议处理要求。受托审批不能解除当前缺证。

| 写入点 | 最新证据 | 仍需处理 |
| --- | --- | --- |
| Win 角色和历史整集 | CLOU-123 改用四文件验真包 c62ed591，切换前后 53 件、索引 ee460973 一致。旧整包、两个单集入口、先前 17 个旧写入文件合计 29 件按摘要归档 retired-c123-readonly.zip | 仅保留 check，主机管理员仍有解包能力 |
| Win 语速 | 退役 runtime 下旧槽位写者和 8 个回退目录中的 17 个 Python 文件，归档 retired-slots-292e51d.zip，文件摘要复核一致。bridge 的现行槽位与监督器保留 | 原生任务内运行 [check_win_identity.py](../../deployment/fanren-audio/check_win_identity.py)。无身份的 SSH 预检拒绝，不能转用 Mac 令牌。真实 Win 原生 Run 正例 Todo |
| 语音与封面生成 | 角色和桥接有局部拦截，clou99-0904 历史脚本仍可直调模型。独立制图工具没有统一资源闸门 | 由宿主维护人和项目负责人确认模型服务身份、共享路径及运行依赖，未证明无法直调 |
| 正式验收及外发 | 旧 Herdr owner_acceptance 的 run_workflow 是历史状态写入。未识别现行最终验收、人工上传和第三方渠道写者 | 按岗位确认真实终端和控制权，保持未知，禁止从制品存在推断已发布 |

## 18 时段受控入口复验

- mac-work。生产选择器从 ce5c1d6e 到 d7a67d20。受管封面派发、领用和 SQLite 均拦截未接入的 imagegen，真实 layout 仍核原许可，既有领用沿原号交件。升级前无在途槽位、无待回传，SQLite 备份 slots.before-guard-20261217T102337280568Z，触发器 d8eacdd7 两次复验一致。回退先停新，保留拒绝旧写者的触发器，不恢复旧表覆盖后续记录。
- win-work。20 个旧 staging 和 releases 脚本退役，见[宿主检查](../../deployment/fanren-audio/role-scopes.md)。D:/fanren-workspace/audio-speed-bridge/check_win_identity.py 摘要前缀 65e7139a。SSH 实测 missing_native_run、execution_permitted=false。原负责人当前运行时在 Mac，Win 原生 Run 正例仍缺。未换人或转发令牌。
- 受管入口隔离测试通过生产周期 45、音频 88、封面 28、登记器 19 和 8 项。丢响应按原号恢复三次。腾讯读回 12 项，部分接入 9、未接入 1、未知 2。独立制图仍能绕过领用路径。历史单集两个直调模型脚本有 13 处摘要依赖。主机维护人应先迁移验真依赖，业务负责人和渠道持有人需确认正式采用、整集验收与人工上传的实际写者。

## 18:41 Windows 原生身份及旁路复验

[凡人项目 CLOU-172](http://10.207.56.3:3000/cloud-work/issues/CLOU-172) 已核收。首轮原生 Win 工具无权读取生产目录。分离诊断包后 TCP 超时。[限定 EasyTier 规则](operations.md#win-work-原生身份通路)生效后，运维 Run 01a28397-5b70-7476-93c8-e215e2bad39e 在 43bd3542 运行时正常结束。工具原始输出与本卡、项目、运行主体和任务号完全一致。原卡[回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-172#comment-01a28397-de36-7b44-80c3-38833668baa3)主动隐藏任务号，核收时已对照工具记录。bindings=0，未取得执行许可。仅覆盖原生运维任务上下文，未证明生产岗领用、生成或身份跨机传递。不得将已完成的运维卡重用于业务。

- 语音维护人核 [Windows 受管写者](windows-audio.md)。CLOU-99 两份脚本及专用执行链已删除，CLOU-174 实测产物岗无法读两套共享权重。高权限账号和真实语音生产仍未覆盖。
- 设计师与项目负责人。CLOU-121 [封面 r16 原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a24985-0cb6-76d8-9e21-c117bb69d418)仅覆盖本集封面。[负责人接件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2498a-e64b-7469-8f3f-511a0afcc194)与 Win 输入索引 1c940ad9 和图片 b73ce4e5 对应。历史 package 链只能核随包引用与文件摘要，仍需在正式采用前将批准评论、版本与实际 PNG 摘要核对。独立制图工具无法由领用账拦截。
- 总卡负责人和发布渠道持有人。CLOU-115 的 delivered 及 G8 核收只证明约定范围的内部交付。CLOU-87 至 89 所载本人发布安排不能推定适用于其他集。现行第三方发布账号、人工上传与正式回执控制点待核，外发不放行。

## 2026-12-17 按样板用途接入

同版限定采用单独使用 FANREN-P023-SAMPLE-ADOPT/1。Guard 把已逐项核过的独审原文、负责人后续采用的 ID、修订、摘要、作者、原生 Run 及先后顺序锁定到同一绑定，核 B 和 A/B 包摘要、C053 范围、无影响样板的实质异议。明确保留实读测速、真人终听与母带接缝观察，不导出实读字数。不得作为录音槽位、正式语速、母带通过或外发的凭据。全量审核路径仍按原用途要求实读和全部结论。

结构化标记与 JSON 之间允许空格、制表、换行和缩进。只解析一个无歧义对象，重复键、重复标记、错版和冲突均拒绝。核摘要使用未经标准化的原字节。回复由原生评论触发时，使用 --parent 指向触发评论，不能假设必须顶层。技术解析不代替人工判断。

Mac 生产包从 d7a67d20 切换 e662ce16，stage、enable、verify 实读一致。两份待送为零，未创建新槽。回退须从原受管代码恢复相同权限和回执，不切换 legacy。离线 QA 取凡人 69048b3 的 scripts/offline_qa_evidence.py，容忍等效标题及空白，仍拒绝歧义、未决或缺项。

## 2026-12-18 宿主切换

以本节更新前面时点记录。冻结、封面及整集只在已部署受控入口核验。验收覆盖与未受控入口分别见[冻结与制作读取](freeze.md)、[封面制图和采用](cover.md)、[Win 语音依赖](windows-audio.md)、[旧包退役](role-retirement.md)。原负责人沿原卡核候选与采用。生产状态不能从工程部署推定。

- Mac 的原卡冻结入口位于 ~/.config/authorization-guard/freeze_script.py。角色包按实际文件计算。原选择器算得 934262a7，Win 只有 cdc29186，差异为 guard_writer.py。先验证新包再切 Mac 客户端。该轮两端曾选 0341cc7b，现行 10c027b3。Mac 共享引擎 ac998798，两个待回程队列为零。
- Win 的 D:/fanren-workspace/cover-guard 存放受管封面写者，用户私有 .config/authorization-guard 提供整集 Guard 客户端。fanren-work、fanren-auth 仅更新已核对的工作流、入口和两个 Skill，保留各自分支及原有修改。未覆盖 D:/fanren-work 下独立历史资料、_work 审核副本和手工修改路径。Win 临时目录使用已有 python-tempfile-v1 受管解释器及私有可写目录。整集原件先同步文件字节，Windows 再读回硬链接，避免用 POSIX 目录描述符导致权限拒绝。此处没有承诺断电后目录项持久性。
- 切换前限定工作区查到两个 intake.sqlite 与一个 slots.sqlite，均非整集 checkpoint。未见整集写入进程，未迁移未知路径的历史状态。只读核对历史 LF 及 Windows CRLF 版本，禁用旧写入入口回滚。新客户端或服务故障先停对应写者，按原号对账。备份见[发布记录](acceptance.md#受管写入与加载优化)。

### 条件接续实际范围

[动作与核收操作](operations.md#受管写者及最终回程)。资格登记、正式冻结、样板内部采用、封面索引及整集验收使用固定写者。只在原生负责人同时是获权执行人时复用在途 Run。跨人换任必须重新核身份与交接，不能让新岗冒用旧检查点。Windows 当前没有凡人负责人本机 Run，因此封面采用保留隔离验证和代码部署证据，未在线强制。

- cover.claim 保留设计师原派发触发、layout 限制及槽位事务。项目负责人不代领，后续沿原交件回程。独立制图 cover.produce 未受控。
- recording.claim、recording.produce、recording.rework 保留 Win 受管写者、本机身份、父领用与 GPU 窗口约束。无合格生产岗，不从 Mac 自动调用。recording.batch、recording.reuse 没有独立执行点。
- media.publish 缺最终受控渠道，不自动发布。representative.register 历史单不重放。上述未接入动作不因核收或通用入口存在而推定完成。

### 跨岗适用范围

[跨岗接续与核收](operations.md#跨岗接续与核收)仅复用已获权的原卡承办人。负责人本人执行沿原路径。封面排版可由设计师在原派发之外沿已核委派领用，后续交件仍按原派发。封面采用可指向已获权的 Windows 索引写者。录音与返工只接 Win 角色录制包，联验父领用及有效 GPU 窗口。交互式语速桥不转递票据。三者均不自动分配岗位、补业务权限或绕过受限模型。独立制图与外发仍未接入。
