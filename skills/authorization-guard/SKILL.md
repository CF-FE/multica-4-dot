---
name: authorization-guard
description: 核对自部署 Multica 的受管动作、授权复用、撤销与执行回执。适用于授权查询、P023 资格登记、异常对账与升级验收。
metadata:
  version: "1.0.19"
---

# Authorization Guard

选择或反馈不授执行权。原题含 CONTINUE/1 时，当前主责用 decision_loop.reply continuation 核前置并续办既有资格登记。只查账用 --read。撤销先停，stop-receipt 按答复 UUID 核在途。

工作区原生 owner/admin 按实际身份和当前权限判断。同一主体同权同范围下，API Token、浏览器、桌面、CLI、MCP 等效，来源仅审计，缺失记 UNKNOWN。见证、委托审批和执行分开。复杂答复按需走 Decision Service choice、recall=skip，建议与历史决定不授执行权。

挂载本 Skill 不增加权限。按获准项目和原卡调用 list_authorizations，核完分页及目标动作。用匹配项返回的 scope 查 get_authorization，核对 logical_id、source_id 与修订。多项无法区分时核原授权，不默认选第一项。不得拼接项目名或复用历史实例号。旧号拒绝时先核原件、余额和在途，不重新授权或换号重试。先按实际后果定位动作和真实写者，核原生身份、工作区、项目和任务。可信动作表与服务端绑定决定等级，禁止客户端自行降级。

- L0 范围内读取与 L1 常规可逆工作、隔离测试、记录决定通常直接走原生权限。决定记录本身不授执行权。
- L2 受限生产和资源领用、L3 正式发布、提权与外部承诺由实际写者强制重验。L3 加核策略要求的审批或独审。凡人 CLOU-121 的 representative.register 配置为 L2 单次上限，须独审。其他入口沿原管控，样板采用和登记都不授予四槽录音、领用或整集发布权。
- 沿原决定及问题理解简答。核授权人、执行者、对象、动作、用途、版本、期限、额度和撤销条件。已明确覆盖的批次按余额逐次自主执行。每个实际动作一个稳定执行 UUID。换班、换 Run、补录、短票过期先核原授权，换人重新核其范围。技术缺项自行补齐，超界、失效或歧义影响执行时合并询问新增缺项。
- 明确暂停或撤销先停新、沿原号核在途，不先取票，不自动重开。以可核实的当前基线和后续留痕为界，凡人启用前不可追溯的历史仅记局限。现存撤销、未解异议、断链、绑定缺失、策略冲突、权限或版本变化和重验异常均阻止该动作，其他获准工作继续。

## 读者和协调员

腾讯只读看板 http://10.207.56.3:18741/ 仅在 EasyTier 内网使用，在同一浏览器用获准 Multica 账号登录。按项目、任务、等级或执行号核回执。无访问权时不转交 Cookie、任务令牌或短票。

通过原 Multica Backend 连接查询授权范围内的对象，沿原卡和原执行号核实。工具缺失、未采集、超出可见范围或服务异常时保留 UNKNOWN。不要借用执行身份。查到策略、活动基线或剩余额度都不代表持有许可。

- list_authorization_policies 查动作等级与接入范围。list_authorizations 分页查可见绑定。get_authorization 核单项依据与范围。
- check_authorization 只读诊断缺项。get_authorization_receipt 核一次执行。list_authorization_events 查留痕覆盖与时间线。核分页完整性，不从空结果推断从未撤销。

## 执行前

先核在途和原号回执。动态绑定按原卡、动作、用途与候选核唯一 scope。原生问答、登记、短票与消费分开。通用资格与外部动作按[正式写入](references/operations.md#正式写入)执行，外部写者提交时核原件与业务独审。committed 是提交意图，writer_returned 是写者返回，均需核实际效果。授权不明、撤销、换版、冲突或连接不可用即停。

正式冻结核负责人原帖、附件与制作输入摘要。封面交件、内审、制图和正式采用分别核权，最终 PNG 须与装配索引一致。整集接受核 episode.accept 与 acceptance_execution。隔离探针只验当前岗位。原生身份、资源访问、业务许可分开核对，SSH 不转交任务令牌。P023 已登记一次、余量零，只读对账，四槽及 9517ceed 不解禁。

## P023 执行者

仅限历史排查。当前沿原 --execution 使用 --receipt，--inspect 只读。--register 会实际登记，禁止重跑。原 --ab、--review、--adoption、--clearance 及原始摘要见[历史命令与回退](references/operations.md#p023-执行者)。registered 按同号核对象与余量。current_attestation 仅描述当前挑战。

## 管理员

核根策略、业务入口和生效证据。首次启用、回退、断链与迁移读[管理员步骤](references/operations.md#管理员)。停用先停新核在途，保留撤销记录、用量与历史，不复活旧票。
