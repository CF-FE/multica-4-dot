---
name: authorization-guard
description: 核对自部署 Multica 的受管动作、授权复用、撤销与执行回执。适用于授权查询、P023 资格登记、异常对账与升级验收。
metadata:
  version: "1.0.13"
---

# Authorization Guard

按用途验收、按风险设限、按证据判定、按缺口阻塞。先说明本次动作实际改变什么。只要求能证明本阶段目标的证据，复用同版且可核验的原件，保留来源、身份、修订、时序与冲突检查。实质缺陷或必要证据不足只停相关步骤。非阻塞观察交下游并注明未验，不推定通过。同源不重复计证，格式等效不改变原文摘要。授权、撤销、独立核源、正式验收和防重复仍由相应入口强制执行。

Guard 六项查询若返回 ok=false、read_status=unavailable，结果为 UNKNOWN。核 diagnostic.code、stage、trace_id 与 retryable，记录追踪号，禁止当作空列表或有效许可。invalid_arguments 核参数，scope_unavailable 核原生范围，不换身份。仅瞬时故障在确需时沿原参有限重读。

Win 身份验收以实际原生 Run 的任务、项目、Issue 和主体匹配为准。独立诊断包只验身份，不能证明生产桥、岗位许可或听审能力。P023 样板核同版独审、实质异议与随后限定采用，不代签实读、真人终听及母带接缝。换人先核资格和绑定。

在 get_authorization 读取当前实例的 delegation。none 仅表示该实例没有关联委托，not_collected、UNKNOWN、权限拒绝和服务故障分开记录。对照主体、当前与请求修订、状态和撤销影响，不推定获得审批或执行权。

**长期治理原则**　授权内自主推进。先查原授权、在途和回执。普通工作沿原生权限，受管动作由实际写者重验。项目继承规则，跨项目许可须有明确依据。期限和次数按原件及策略核对，明确持续或不限次才按该范围办理，不额外要求财务预算。能复用原生权限、已有证据或共享入口时，不增加审批层、必填项或常驻服务。保留原有约束。缺证由经办补，结果未知先按原执行号对账。

仅在需要新裁决且委托有效时交受托人，超界只请示新增决定。普通见证无审批权，受托人不代执行。禁止、暂停或撤销时停相关新动作并核在途，不改道。

挂载本 Skill 不增加权限。按获准项目和原卡调用 list_authorizations，核完分页及目标动作。用匹配项返回的 scope 查 get_authorization，核对 logical_id、source_id 与修订。多项无法区分时核原授权，不默认选第一项。不得拼接项目名或复用历史实例号。旧号拒绝时先核原件、余额和在途，不重新授权或换号重试。先按实际后果定位动作和真实写者，核原生身份、工作区、项目和任务。可信动作表与服务端绑定决定等级，禁止客户端自行降级。

- L0 范围内读取与 L1 常规可逆工作、隔离测试、记录决定通常直接走原生权限。决定记录本身不授执行权。
- L2 受限生产和资源领用、L3 正式发布、提权与外部承诺由实际写者强制重验。L3 加核策略要求的审批或独审。凡人 CLOU-121 的 representative.register 配置为 L2 单次上限，须独审。当前原件证明修复件采用，尚不能单独证明登记用途和许可次数。其他入口沿原管控，样板采用和登记都不授予四槽录音、领用或整集发布权。
- 沿原决定及问题理解简答。核授权人、执行者、对象、动作、用途、版本、期限、额度和撤销条件。已明确覆盖的批次按余额逐次自主执行。每个实际动作一个稳定执行 UUID。换班、换 Run、补录、短票过期先核原授权，换人重新核其范围。技术缺项自行补齐，超界、失效或歧义影响执行时合并询问新增缺项。
- 明确暂停或撤销先停新、沿原号核在途，不先取票，不自动重开。以可核实的当前基线和后续留痕为界，凡人启用前不可追溯的历史仅记局限。现存撤销、未解异议、断链、绑定缺失、策略冲突、权限或版本变化和重验异常均阻止该动作，其他获准工作继续。

CLOU-121 的授权依据是 Multica 原生决定。Decision Service 仅按原评论 UUID 镜像引用和已登记执行号，Decision Service 的 `get_v2_guard_reference` 用 project_id 和原批准评论 UUID（source_id）核 observed_at、sequence 及脱敏回执。观察时间、查询时间和同步完成时间分开。镜像不授执行权，实时诊断及按执行号对账仍查 Guard。回传落后或中断时按原执行号查询 Guard，只补回执。拒绝将建议、引用和 registered 推成业务成功。

一笔授权只认一个原件。P023 沿用 Multica 原批准。Guard 统一核验原生批准及已接入的独立签名原件，签发权属于有权人。Decision Service 按项目、场景和约束召回经验，沿原决定记录采用、实际效果和反例。复用 Hindsight 原来源，不重复入库，不以旧经验代替授权。核逻辑授权号、来源与版本、原问题和答复范围。短答不重复询问。模型转述、经办核收和镜像不授予执行权。原件失效或无法核实则停，不可换来源。

凡人生产逐动作核权。样板意见、代表轮登记、槽位领用、录音、返工、封面领用、整集验收及发布分别核原件。受管写者缺有效身份或绑定即停该步。committed 只证已提交尝试，writer_returned 只证程序已返回。结果不明先核原执行号、Job、产物和原卡，禁改号重做或切旧脚本。

## 读者和协调员

腾讯只读看板 http://10.207.56.3:18741/ 仅在 EasyTier 内网使用，在同一浏览器用获准 Multica 账号登录。按项目、任务、等级或执行号核回执。无访问权时不转交 Cookie、任务令牌或短票。

通过原 Multica Backend 连接查询授权范围内的对象，沿原卡和原执行号核实。工具缺失、未采集、超出可见范围或服务异常时保留 UNKNOWN。不要借用执行身份。查到策略、活动基线或剩余额度都不代表持有许可。

- list_authorization_policies 查动作等级与接入范围。list_authorizations 分页查可见绑定。get_authorization 核单项依据与范围。
- check_authorization 只读诊断缺项。get_authorization_receipt 核一次执行。list_authorization_events 查留痕覆盖与时间线。核分页完整性，不从空结果推断从未撤销。

## P023 执行者

限原卡当前获准负责人在有效 Run 使用 mac-work 受管入口。核实际部署与原卡归属。综合质量独审、采用及异议处置按 qwen-tts-skill 查原件，直接听辨可补强。purpose_or_limit_unverified 表示登记用途或次数未证实，执行者不能自行消除异议，须独立复核。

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

超时或换班先查原号。registered 沿用，unknown 继续对账，unconsumed、expired 或 retired 查明在途和原授权有效性后才考虑同号重验。避免换号重试或重复扣额。只回报必要范围、原件编号、执行号、时间、状态和缺口。禁止向评论、提示、日志、记忆或看板输出任务令牌、短票、凭据摘要、核查挑战或敏感正文。

## 管理员

本轮 P023 由运维独立核对原件并留存核验记录 UUID。部署管理员在受限 release_guard.attestation 绑定 scope、epoch、challenge、changes 及按 review、adoption、clearance 排序的引用。缺失时 independent_source_check_missing，由经办补齐，不请公子重复审批。

按仓库 authorization/README.md 和 docs/multica-upgrade-checklist.md 核对服务绑定、数据库角色、连续性、版本与实际写者。升级前暂停消费并隔离演练备份恢复，恢复后核旧票失效、撤销留痕和原生权限。无法证明连续性则保持暂停。区分隔离正反例、实际只读接入和生产执行证据。

### 样板登记的核验顺序

登记用途由原问题和答复限定，原生账号确认、运维独立比对、主库撤销状态、核验记录与当前许可缺一不可。限定采用只核同版独审及其后负责人的用途、对象、范围和实质异议处置，不能推导正式语速或成品结论。标记与 JSON 可用空格或换行隔开，核摘要须用原字节。评论触发必须用 --parent 本次触发 ID 留注记，顶层身份确认保留实际位置。Guard 核验记录绑定当前变化序号及三份证据。其他新变更出现时停止并核对。回执缺失先查账，登记成功只沿原号读回。
