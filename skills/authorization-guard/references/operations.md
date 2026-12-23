# 受管登记与运维

工作区原生授权按实际成员身份与当前 owner/admin 权限判断。同一主体、权限与范围下，API Token、浏览器、桌面端、CLI 和 MCP 等效，渠道仅供审计，缺失记 UNKNOWN。限定问题的唯一直接简答只覆盖原范围。原生自动绑定不追加签名、逐笔运维见证或重复确认。保留原权限限制、业务独审、撤销重验和额度。普通成员与 Agent 须另有有效委托。在当前 Run 用 native_qualification.py 生成 question，原卡有明确直接答复后 bind，指定独审具名核实后才可 register。按相同 --intent 查 receipt，P023 不重绑。

原卡完整简答先按原问题解释。批准、选择、样板采用、反馈、暂停撤销、接续分别核范围。「可以，但先不要执行」按暂停处理。「采用 B」只对对应候选有效。复杂答复按项目用 Decision Service choice、recall=skip 辅助判断，核原文和修订，建议不能签发、代审或替代执行回执。当前受派 Run 可用 native_qualification.py intent 场景 答复ID 查原件判读，场景为 approval、choice、adoption、feedback、stop、continuation。选择和反馈沿原问题保存并复核检查点。接续只核已交接回执。外部动作由真实写者固定，按原操作清单生成执行号。register 仅用于通用资格，样板采用另核候选，发布 L3 另核独审。

按用途验收、按风险设限、按证据判定、按缺口阻塞。先说明本次动作实际改变什么。只要求能证明本阶段目标的证据，复用同版且可核验的原件，保留来源、身份、修订、时序与冲突检查。实质缺陷或必要证据不足只停相关步骤。非阻塞观察交下游并注明未验，不推定通过。同源不重复计证，格式等效不改变原文摘要。授权、撤销、独立核源、正式验收和防重复仍由相应入口强制执行。

Guard 六项查询若返回 ok=false、read_status=unavailable，结果为 UNKNOWN。核 diagnostic.code、stage、trace_id 与 retryable，记录追踪号，禁止当作空列表或有效许可。invalid_arguments 核参数，scope_unavailable 核原生范围，不换身份。仅瞬时故障在确需时沿原参有限重读。

Win 身份验收以实际原生 Run 的任务、项目、Issue 和主体匹配为准。独立诊断包只验身份，不能证明生产桥、岗位许可或听审能力。P023 样板核同版独审、实质异议与随后限定采用，不代签实读、真人终听及母带接缝。换人先核资格和绑定。

在 get_authorization 读取当前实例的 delegation。none 仅表示该实例没有关联委托，not_collected、UNKNOWN、权限拒绝和服务故障分开记录。对照主体、当前与请求修订、状态和撤销影响，不推定获得审批或执行权。

CLOU-121 的授权依据是 Multica 原生决定。Decision Service 仅按原评论 UUID 镜像引用和已登记执行号，Decision Service 的 `get_v2_guard_reference` 用 project_id 和原批准评论 UUID（source_id）核 observed_at、sequence 及脱敏回执。观察时间、查询时间和同步完成时间分开。镜像不授执行权，实时诊断及按执行号对账仍查 Guard。回传落后或中断时按原执行号查询 Guard，只补回执。拒绝将建议、引用和 registered 推成业务成功。

一笔授权只认一个原件。P023 沿用 Multica 原批准。Guard 统一核验原生批准及已接入的独立签名原件，签发权属于有权人。Decision Service 按项目、场景和约束召回经验，沿原决定记录采用、实际效果和反例。复用 Hindsight 原来源，不重复入库，不以旧经验代替授权。核逻辑授权号、来源与版本、原问题和答复范围。短答不重复询问。模型转述、经办核收和镜像不授予执行权。原件失效或无法核实则停，不可换来源。

凡人生产逐动作核权。样板意见、代表轮登记、槽位领用、录音、返工、封面领用、整集验收及发布分别核原件。受管写者缺有效身份或绑定即停该步。committed 只证已提交尝试，writer_returned 只证程序已返回。结果不明先核原执行号、Job、产物和原卡，禁改号重做或切旧脚本。

## P023 执行者

限原卡当前获准负责人在有效 Run 使用 mac-work 受管入口。核实际部署与原卡归属。综合质量独审、采用及异议处置按原卡音频交付契约和项目仓库同版 fanren-audio 核原件，直接听辨可补强。purpose_or_limit_unverified 表示登记用途或次数未证实，执行者不能自行消除异议，须独立复核。

```bash
guard="$HOME/.config/authorization-guard/qualify.py"
python3 -IB "$guard" --inspect
# 仅在已有执行号时对账
python3 -IB "$guard" --receipt --execution "$EXECUTION_ID"
```

两个只读模式均退出 2，读标准错误的结构化结果。调用失败不推断业务结果。仅在确已授权实际登记时使用下列参数，禁止用于验收或诊断。三组引用依次为原生评论 UUID、正整数修订号、原始 UTF-8 正文 SHA-256。

```bash
python3 -IB "$guard" --register --execution "$EXECUTION_ID" --ab "$AB_PATH" \
  --review "$REVIEW_ID" "$REVIEW_REV" "$REVIEW_SHA" \
  --adoption "$ADOPTION_ID" "$ADOPTION_REV" "$ADOPTION_SHA" \
  --clearance "$CLEARANCE_ID" "$CLEARANCE_REV" "$CLEARANCE_SHA"
```

客户端内部通过 HTTPS POST /v2/authorization 先按原生活动 Run 解析身份与项目，再执行 prepare 和 consume，120 秒一次性短票只在进程内传递。服务端重验后原子消费、扣额、登记并留回执。仅接受同一范围、决定、执行号的 registered 结果。外部动作另需幂等和对账。

超时或换班先查原号。仅本人有效 Run 的受管回执 not_registered 证明该范围当时未登记；not_readable 表示身份或范围不可读，unknown 表示结果不确定。registered 沿用，unknown 继续对账，unconsumed、expired 或 retired 查明在途和原授权有效性后才考虑同号重验。避免换号重试或重复扣额。只回报必要范围、原件编号、执行号、时间、状态和缺口。禁止向评论、提示、日志、记忆或看板输出任务令牌、短票、凭据摘要或敏感正文。原生核查挑战只随规定注记提交，其他回程不用复述。

## 管理员

独立岗核原件及异议，管理员核验受信绑定及其变化。执行岗用当前原生 Run 留限定注记，评论触发沿真实父帖回复。服务在受管 prepare 时自动校验已登记的独立回件，和短票同事务记录本次核验，consume 再核。无需等管理员逐笔写表。缺有效独立回件时由原岗补，不能从挑战或执行人自述生成许可。

按仓库 authorization/README.md 和 docs/multica-upgrade-checklist.md 核对服务绑定、数据库角色、连续性、版本与实际写者。升级前暂停消费并隔离演练备份恢复，恢复后核旧票失效、撤销留痕和原生权限。无法证明连续性则保持暂停。区分隔离正反例、实际只读接入和生产执行证据。

### 样板登记的核验顺序

登记用途由原问题和答复限定，原生账号确认、运维独立比对、主库撤销状态、核验记录与当前许可缺一不可。限定采用只核同版独审及其后负责人的用途、对象、范围和实质异议处置，不能推导正式语速或成品结论。标记与 JSON 可用空格或换行隔开，核摘要须用原字节。评论触发必须用 --parent 本次触发 ID 留注记，顶层身份确认保留实际位置。Guard 核验记录绑定当前变化序号及三份证据。其他新变更出现时停止并核对。回执缺失先查账，登记成功只沿原号读回。

## 正式写入

当前负责人使用已核对的运行目录和当前任务身份。沿现有原件调用，禁止将生产命令当作探针。

- Mac 台本用同目录 freeze_script.py plan 或 receipt，参数 --parent、--attachment、--sha、--version，附件在另一分支时加 --attachment-comment。仅 freeze 会提交冻结评论。动作 artifact.freeze，用途 internal_script_freeze。制作前核真实输入版本、清单及冻结摘要，原生手工发帖不能证明已受管。
- Win 在 D:/fanren-workspace/cover-guard 运行 cover_index.py plan 集号 版本 评论UUID 附件UUID。按 cover.adopt 和 episode_cover_only 核原生批准、独审及最终 PNG。apply 会实际写入装配索引。确认写者、索引摘要、原卡和 Guard 回执，不从交件或工具可见性推定正式采用。
- 以上 plan 只生成操作清单。对未绑定的新请求，native_qualification.py question auto 用途 --action 动作 --subjects 已核清单 --terms 独审UUID 明确次数 UTC起点 UTC截止 生成原题。有同范围许可直接复用，明确新增答复后才沿该清单 bind。执行重验，不把其他项目或设备的令牌复制到当前宿主。
- 整集仅 episode_delivery 的 accept 经 episode.accept。历史检查点只读，按 acceptance_execution 对账。工具直调、手工上传及管理员写文件仍须单独核权。
