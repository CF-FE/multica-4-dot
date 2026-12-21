# 受管单集首录

## 状态与边界

[179 清单](first-179.json)记录本集定稿摘要、目标岗位、必用 Base 的角色和额度上限。仓库入口的 `ENROLLED` 为空。清单标为 disabled，源 TSV 的 58 个声线字段均为 UNVERIFIED。C2 允许工程适配，开录仍须原 C/C1 的实际权限。其他单元不自动启用。

Mac 核同版输入和候选包，Win 本机实派岗按原号办理。首录和补录复用 [Cast](role_cast.py)、[Job](managed_voice.py) 与原生 Guard。现役旧入口仍限 CustomVoice。新版验收包按角色选原 CustomVoice 或固定参考 Base，无匹配配方即停该项，不能改用相似声线。沿原卡分开记录资料、工程、实岗可读和采用。旧版角色包、全局配置和服务开关保持原状。

## 先备料，再核执行资格

1. 在受控位置备齐同版台本、口播、映射、逐轮 TSV 和 C2 索引。维护人用 `python3 -IB first_inputs.py INPUT_DIR` 按[固定基线](first-179.json)和登记原帖生成禁用准备表。缺索引即停。核每角轮号及顺序、预置或固定参考、首槽原句摘要和代表槽，优先在先行组内选槽。负责人确认后沿用已覆盖的决定。正式合同须引用有权入口实际签发的批准号，禁用表、登记键和原卡号均不得代填。逐源核证另办。
2. [冻结入口](../../authorization/docs/freeze.md)保留原业务父帖与执行号。冻结动作的版本取台本附件摘要。本集制作输入的 `source_sha256` 取 TSV 摘要，另核口播、映射和冻结清单。Base 原件及本集外层合同分别核摘要。正式组包时 Mac 维护人经[只读查询](first_guard.py)核主库的有效授权、独审、已耗、写者回报与冻结帖所属 Run。仅限原维护身份，不向生产岗分发数据库入口。证据缺失停在组包前。
3. 实派岗在同一 Run 对实际槽位的领用与首录或补录各查一次 `route_check`，两项都可办才进入领用。沿原调度核窗口和累计预算，实际签票、消费与生成仍逐步验权。撤权竞态可能已耗。保留 pending、原执行号和已耗，先对账。没有真实委派和读写权限时，代码中的目标目录只供核对。

**12-01 实施记录**　Mac、Win 已核 `first-standby-f2dd6d0600a453a1` 的 32 件清单，SHA-256 为 `f2dd6d0600a453a1b3115b7cd83571871ed1aa8853df705e8b46f9377d5778ee`，两端各 74 测通过。沿[准备表](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a2987e-9f44-7840-b662-404ea58f71f9)和[负责人回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29880-993a-7224-9ec0-e82a9101ccd8)核 11 角、58 轮和 7 先行。保持禁用。回退时停新，保留原账，仅恢复上轮禁用维护包。旧录音包仍沿原客户端计算摘要。

## 原生项目登记与录音接入

### 逐角签发和备料

复用 [voice_inputs.py](voice_inputs.py) 与原登记。仅有权负责人在委托卡的原生 direct Run 确认全批范围及经办后，运行 `python3 -IB voice_inputs.py issue --register <已核登记摘要>`。客户端分配逐角 UUID，只有唯一的 `VOICE-INPUT-APPROVAL/1` 原帖、初始修订、本人 Run 正常完成及来源核对均成立，编号才可引用。核委托、同集同版、角色登记与话轮。签发只核来源元数据，仍须后续实核附件。重复调用查原批，丢回执查原帖，冲突或源变化停用，不能重发换号。

由批次委派的 Mac 成员依次办理，保持 0700 私有实目录。inspect 仅向授权经办显示内部编号。stage 只取五件定版输入，另写一份带批准号的 `input-batch.json`，目录按卡和版本固定。新进程 verify 重查原卡、13 项来源及实物摘要。有旧目录只核读，缺件或冲突保留现场。不得把媒体或凭据加入此目录。

```bash
python3 -IB voice_inputs.py inspect
python3 -IB voice_inputs.py stage "$PRIVATE_INPUTS"
python3 -IB voice_inputs.py verify "$STAGED_ABSOLUTE_PATH"
```

将回执 `input_approval` 原样纳入新清单，逐角合同引用本角编号，期限取交集。固定参考另核真实 Base 快照。组包和实岗 live 均验原签发帖、合同及来源。撤回按 `VOICE-STOP/1` 标明签发记录或相应批准号，保留旧账。整集未齐不启用。Mac 备料不含 Win 生产输入写权。

2026-12-21 [原生批次](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298ad-c0a0-7d33-9999-2e655248ce84)签发 11 角。维护包 `first-standby-c2f8b6f0b4a8edcc` 双端 34 件，Mac 79 测通过，Win 音频环境 78 测通过，跳过仅限 Mac 的落盘测试。六件禁用输入已在 Mac 分进程读回，清单 SHA-256 为 `f2be5ce334874ee2e9e6d6263684f57c2ba70290175f5523d6f7686cdd8a9d77`。正式合同、实岗读权和生产放行另核。回退停新并保留已发编号，旧包仅限禁用检查。

### 登记与复用

模型库由项目负责人管理。现有原件、实际采用和独审决定登记内容，单集表只校验角色与话轮范围。共用预置的角色仍有不同的项目登记键。双主声分别固定模型修订、配方或合同、参考与原样文本摘要，不把私人原件写入登记帖。

1. 负责人在原卡确认业务范围、来源、唯一技术写者、期限和停令。核重复、旧版、撤销、在途及已耗。真实使用条件未齐只登记资料。录音专岗只读，不兼登记写者或审批人。
2. 维护端用 [voice_catalog](voice_catalog.py) 的 `build` 将独立核过的材料与钉住的项目索引逐角对照。对照源摘要、分角范围和正式用途后独立锁定 `catalog_digest`。按 `catalog_mandate` 固定原委派帖和修订 1 的全文摘要，`catalog_writer` 为委派的实际成员用户 ID。首次调用 `publish` 时使用该成员已有 CLI 身份，原卡须由项目负责人持有、候办且无在途。按工作区、项目及原卡复用同一幂等键，向原卡写一条 `/note` 的 `VOICE-REGISTER/1`。回执不明先按原卡读回，已有同版返回原号，冲突停查。正式记录号和修订取自服务器，角色键和材料修订用于查重，不能用作批准号。
3. 独立核对人从实际项目入口读取原记录。核查包启用前，先对受信主机上已核过的包执行 `python3 -IB voice_catalog.py inspect`，输出含脱敏角色定位和证据摘要，仅限授权项目内核对。记录范围固定在本集本版。Win 原生专岗的 [voice_readback](voice_readback.py) 只读指定帖，核实际身份、任务工作树、临时区和包摘要，仅输出短回执。此命令限获准当次执行，不能用管理员身份替代。
4. 录音包以 `voice_register` 固定原帖 UUID 和规范化正文中 JSON 的 SHA-256。实际角色合同引用对应 `registry_id` 和 `revision`。项目登记来源用原帖 ID、修订字符串 `1` 和上述摘要。正式使用仍核真实批准、适用导出、独立核源及两份输入回执。发行组装和实岗 live 均查原委派、单一原件、作者、期限、角色版本和真实输入。贴出登记只证明登记，严禁从中合成授权、启用标记或已耗余额。
5. 同卡只认一份定版登记。停用时由原写者依决定在原帖保留原内容并追加停用说明，修订不再为 1，新用即拒绝。改回旧内容仍拒绝。不得删帖换号重登；换版先停旧入口、核在途与已耗，再审新基线。不能确认时停新、留账、按原执行号对账。回退保留禁用态，不能退到绕过登记校验的生产入口。

**Win 交接。** 派前实测宿主可用的启动壳、文件摘要和原解释器隔离参数。Windows PowerShell 与 `pwsh` 是不同入口，已在前者就直接执行。临时指令变更时，新 Run 和新目录都不能证明已换会话。仅在上次明确未执行、已获准沿用同一触发、线程与岗位均无排队或在途时，才按[原生操作](../../skills/multica-backend/references/access.md)指定 `--fresh`。运行后对照原记录核非空且不同的会话号及工作根、岗位和实际输出。结果未明只对账。停新、恢复原指令与私有调用范围，原卡交还负责人并核读。

## 固定参考缺登记时

负责人逐角核来源、用途、现行决定、停令及读权。可用原合同、参考 WAV 或各自已获准的同字节副本，预先以独立记录锁定完整摘要。分源时逐件原位核证，核合同内引、参考文本和提示输入。只有交付权限覆盖且两件已在同一受控目录，才运行下面的检查。工具不跨目录收集，禁止用链接拼接。摘要一致但字段或格式不兼容，记同版已核、适配待证，不改原件凑通过。重建的新合同另审，不补造历史字段。已有回证失效或冲突时保留原号查明，不能去掉回证改走新登记。

使用 [单角核对](first_recovery.py) 前，沿原卡独立核定请求文件摘要和有效期。请求 JSON 复用 [Library 回读](first_registry.py) 的 `scope`（工作区、项目、卡 UUID 及 episode、version）、`purpose=internal_episode`、带时区的 `valid_until` 和 [Base 材料](first_reference.py) 的 `role`、`text_sha`、`frames`、`seed`、`sampling`。另列同目录 `original`、`reference`，每项含 file、sha256。已有获准的同范围导出则附 `library` 文件引用和 `library_reader`。在仓库根执行

```sh
python3 -IB deployment/fanren-audio/first_recovery.py "$REQUEST" "$REVIEWED_SHA256"
```

- 没有可核导出时，`independent_source_review` 输出禁用的 `fanren.base-candidate/v1`，旧登记状态 unknown。只核同版材料。`material_sha256` 用于本项目同角色同用途材料查重，批准与许可须另核 `reviewed_sha256`、scope 及期限。工具只输出 JSON，获权保管人将结果留在受控位置，重读相同摘要才算建档。缺原件可先在隔离索引留待核项，不运行本检查。
- `reuse_review` 表示已有导出字段匹配，先核原决定与现役状态再复用。有回证但漏角、冲突或过期均停该项。结果未知按原号查，不重写。
- 本工具不认证权源或签发凭证，不查库、写库或放行。禁止用输出填造批准号。仍须以下完整输入、真实回读和 Guard 核验。

**新登记如何接入。** 原库可用则复用，补写原库须确证缺失。缺可核导出时，原件与用途获独立核验后，可由唯一写者形成新的项目登记。生效范围内核排他使用、旧版本及缓存隔离、撤销与在途、额度和停用回退。按新原件的真实记录号、修订、源摘要和实际批准读回。本集表不得兼作来源。仅在生效后生成限定快照并核 `first_registry.binding`，严禁直接改候选的 active。单角建档不要求双角或全剧齐套，本次首录发布仍须两角 Base 和全部输入齐备。已有失效、拒绝或冲突不得通过省略旧导出绕过。

## 原件核对

从仓库根运行以下只读检查。目录内须有清单所列的原稿、纯口播、逐轮 TSV 与字节映射四件。加上[项目负责人 C2 索引](http://10.207.56.3:3000/cloud-work/issues/CLOU-179#comment-01a2923b-b87b-7ed5-82ef-990926ee1e7d)后核第五件。缺索引时仅可核四件，reference_index_checked 为 false，启用候选必须读到已钉住的同版索引。检查不会运行模型、收集私有音源、领用或写入。

```sh
../decision-service/.venv/bin/python -IB deployment/fanren-audio/first_episode.py inspect deployment/fanren-audio/first-179.json "$INPUTS"
(cd deployment/fanren-audio && python3 -B -m unittest discover)
```

逐行对照序号、角色、文本、来源、去换行后的字节范围及 SHA-256。disabled 的检查结果仅证文字输入。内部登记与正式冻结分开。要进入真实候选，先由原材料保管人向获准岗位提供同版只读入口。以下内容只在受控目录准备。

1. 在新文件补全实际本集参数。使用 `issue_number`、`writer`、`lead`、`reviewer`、`grant_id`、`valid_from`、`valid_until`、`detector`、`freeze_execution` 和原生冻结证据字段。时间按原批复使用 UTC，限制不得放宽。输入目录取自指定项目的单集目录 `clou<号>-<集号去连字符>/inputs`，不能借用旧卡目录。
2. [输入编译](first_episode.py)按 `{file, sha256}` 读同目录文件。freeze 精确绑定原生冻结执行号与本集三份制作输入。原稿与原冻结帖按 [freeze_script](freeze_script.py) 对照，先由负责人沿原号核到 Guard 真实冻结回执。保留原 TSV，不把 UNVERIFIED 当作通过。每个角色（包括旁白）的 `contracts[角色名]` 给出经核证的声线合同引用及首件和代表槽。合同沿同版批准的模型参数原件，另绑定角色身份、集号和版本、注册号、批准 ID、合同版本。registry 的 references 按注册号逐项核声线、批准、修订及合同摘要。默认仍核参考 WAV 和摘要。仅对本次明确采用内置预置的普通角色，在清单 `builtin_presets` 按说话人明示固定版小写预置名，必须与合同 preset、登记项 builtin_preset 一致。该分支无 reference、original 或 reference_sha256，合同 spoken_text 使用本角色首槽冻结原句。模型实际支持仍由运行时核对。既有参考合同不因缺件转此分支，韩立、旁白保持 Base。文件校验不替代授权、实听或同版原生记录。
3. 按 [attest](first_cast.py) 的规范化 JSON 摘要，由负责人及未参与制作的质量岗核实冻结、逐角批准、登记和实岗读取证据。只有核实完毕才各自以本人同卡 Run 留 FIRST-INPUTS/1 原件。引用原作者、未编辑的原生评论，等待正常终态。首次核全后才将新候选的 enabled 设为 true 并用对应的已核摘要，旧清单不动。摘要含 enabled，须先按目标状态计算再送核。
4. 先按 `pilot_turns` 核整集试录集合。本集为 P001、P052 至 P057，旁白和接话共七轮。所有试录均经同版独审通过且负责人采用，才开放集合外任一角色的首次、代表、余槽或补录。选角时，有一轮试录的角色把该轮作为首件，至少两轮的把首件与代表都选在试录内；编译时拒绝循环依赖、缺号或重复号。试录与分组重叠的槽只核一次，不重复生成或计费。
5. 首件通过独审并由负责人明确采用后才开代表槽，二者均通过后开余槽。单轮角色只计首件一次。依据为原件 ID、逐槽注册号、WAV、终态摘要及同卡质量岗 pass、负责人 adopt 原件。补录另核指定质量岗 defect 与前一尝试，沿 `decisions[槽号][尝试号]`、`selected[槽号]` 办。首录为 0，补录依次为 1、2。只更改决策引用时保留输入摘要、既有授权和原账，新候选另存，不能叠开两版。

## 固定参考和模型登记

**按实际参考绑定核对。** 本次禁用候选由项目负责人管理项目模型库，兼任 Library 核读经办。原 Win 管理员的历史回件留档，不转签。负责人从获准入口核真实登记或有权方提供的可核导出，仅引用本集角色与用途。管理委托不自动取得旧库、受限原件或底层写权。技术写入仍经原有权入口，不能以本集表反写。负责人、录音岗与独审岗三者分离。发布及实岗领用、执行前按原卡核工作区、项目与现任负责人，必须匹配受审绑定。换任先停新、查在途，继任人核新委托并更新受审基线和本次回证，原有效业务决定沿原范围复用。

1. [固定参考适配](first_reference.py)按原合同核 `canonical_id`、`selected_voice`、参考 WAV 和两处原样文本、`replay_evidence.seed_setting.question`、六个有效采样值。另支持[显式新配方](#缺历史配方时)，两路都要求标准 44 字节头单声道 24 kHz PCM16。旁白独立核自身结构和种子，不从角色合同推测。合同中的 `original` 和 `reference` 均为固定文件引用。Base 的 `preset` 为 `base_fixed_reference`，方言和指令为空，使用固定 prompt，保留场景要求供听审。表演指令不传模型。
2. 每个 Base 角色以 `base_approvals[角色ID]` 引用本集批准快照，完整字段见 `compile_base`。本集 registry 增列 `base_approval_sha256`。独立的 `library` 引用只读导出，格式见 [binding](first_registry.py) 和[合成夹具](test_first_access.py)。导出含原登记摘要、修订、期限、核对人、项目与集版、用途及每角 Library ID、批准号、模型和原件摘要，不含原音或路径。不可凭目录中自填的 UUID 或 approved 布尔值放行。
3. 经办人先沿获准入口复算正式登记的摘要、逐项核实际参考和用途、查撤销，再在隔离目录执行 `python -IB first_registry.py SPEC INPUTS`。输出只证输入相符。实际核对通过，才由被指定经办人本人在同卡原生 Run 记 `/note`、空行、`FIRST-LIBRARY/1 <binding_digest>`。将评论 UUID 填入 `evidence.library`。同一有效绑定沿原号复用。构建和执行都核同卡作者、初始修订、当次 Run 和全文。技术回证不会替代原许可或两份 FIRST-INPUTS/1。变更或撤销先停相应使用、查在途并收回关联配置。
4. 专岗身份由 [first_identity](first_identity.py) 验证，只读探针独立于候选包。复用同一身份和期限检查，发布固定工作区、卡、岗位、运行时与期限。仅在确有该卡工作时由负责人交接实际承办。点名、未受派、候办和 `plan` 均不能证明 Guard 身份。受派后独立核验专岗仍为私有且单并发。生产另验 Guard 绑定、窗口、恢复基线及每次执行号。临时岗位交完、撤销或到期停新，管理员查在途、撤绑定、归档临时岗并读回。不得重放验证旧回件。

**来源和历史。** 负责人兼核读时，质量岗沿获准的独立入口核真实登记记录、修订、用途、撤销及原件绑定。将独立取得的非敏感记录号、修订、源摘要写为清单 `library_origin` 的 `record_id`、`revision`、`sha256`。来源要能反查，禁止从本集表或导出自身计算替代源摘要。双方的 FIRST-INPUTS/1 绑定包含该对象的清单；质量岗在同一回执另起一行写 `LIBRARY-SOURCE/1 <digest(canonical(library_origin))>`。没有独立核源条件不出回执。FIRST-LIBRARY/1 仍由负责人按原流程出具。程序只核可追溯字段、绑定和原生回执，不证明外部系统实时状态。

**任命变化。** 179 审定清单保留 `resource_mandate`，构建和实际执行时按原工作区、项目、委托卡、作者、评论号、初始修订与正文摘要核任命依据，并核现任。原帖完整不能排除另行撤权或离任再任，写前还要核有效授权、撤销、在途和 Guard。当前代码仍用本次负责人核历史 SCRIPT-FREEZE 和采用帖。作者变动后旧件保留，不强制重冻。先停新，分别核当时任职与当前交接，适配并重新验证后再启用。Guard 已耗即保留 pending 与原账，按原执行号对账，不重试扣费或承诺退款。

## 2026-12-21 双端验收

### 12-01 内部台本冻结

[原题](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29874-82b1-7b2a-8804-49c930acbe68)下的[直接答复](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298a3-4795-73dd-9455-ea88eabb5c2b)仅限一次内部输入。[逐条核证](../../authorization/docs/operations.md#单次内部台本冻结的逐条核证)和资格独审分别成立后，[负责人冻结帖](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298ba-a6bd-71fe-9799-f7503e4a2e68)与主库执行号 `9075a47b-e8cb-5e2b-9fbb-814edc1d72c2`、Run `01a298b9-3116-7db4-99c6-056d7720b2a0` 相符。北京时间 21:11:34 核到账面消费 1/1、写者回报一次、实帖一件。原号只读对账，禁止重做。179 当时无签票或消费。

### 179 原生登记与实岗回读

- **跨线程停令补验。** [修订包](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a2983c-7c73-715d-8e8c-85c610fde6b2) `first-standby-236545e805455c9f`（29 件，清单 `236545e805455c9fb16c6c1deefce93c3d6eb79472f4710ee3bf25cbcf7c8ab2`）替代下列旧维护包。每卡按可见根帖和回复总数核父链。69 只内存核全卡短摘要内的受管停令前缀，原文限指定线程。缺权或覆盖不完整时拒绝。Mac 实查 13 项通过。组包与 live 合成对照均拒绝跨线程停令、缺回复和前缀不足。两端各 69 项通过。检查范围限原生可见记录，平台之外或不可见的撤销另核，未实测生产消费。
- **工程复审修订。** [初审](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29825-b439-7251-a219-e22c0fd1610f)发现旧包只核登记来源的字段格式。已在两端另存 `first-standby-495de6c639af2aae`（29 件，清单 SHA-256 `495de6c639af2aae7cbf7189b3b1a2ae3ae1e9a31ddfd50a1a539fd20d5713cf`）。组包、安装读取与实岗 live 按[独立基线](voice_sources.py)核指定原卡，不能在候选中去掉登记字段。组包及每次 live 重读[7 条评论、6 个附件](first-179.sources.json)及其父帖、来源 Run，缺项、改版、撤销或冲突即停。源帖与交付卡可不同，跨卡只认明确钉住的父卡 Run。
- **停用与复核。** 先停相关新用并沿原号对在途。原登记修订变化、来源失效或原卡明确的结构化停用均阻断。明确发出停用时在 179 原卡写 `/note`、空行、`VOICE-STOP/1 <登记帖或来源 UUID>`，不删除原记录。自然语言撤销及外部授权仍由经办和 Guard 核实。仅获授权的岗位可运行 `python3 -IB voice_catalog.py audit`，实取指定项目原件，仅输出登记定位、覆盖数和禁用位。Mac 实测 13 项匹配，双端各 68 项隔离测试通过。[修订交回](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29830-374b-7a64-8968-24acb0a32c1b)。Win 首次 8 件入口只验证登记读回，未实测完整来源消费。生产前须核独审、实岗源读权、受管授权、真实在途和窗口耗时。
- [委派](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29812-292c-7e1b-8841-bf301810c420)后原成员在 [179 登记](http://10.207.56.3:3000/cloud-work/issues/CLOU-179#comment-01a29814-ce3c-7581-ae91-b4dc81f15de6)一次，重复办理只读回。负责人[独立核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a2981b-29e3-71e8-8efd-7bb745cdc9ad)修订 1 的 6,256 字节规范 JSON、13 项来源、11 个角色键及 58 轮，7 轮先行。正式登记仍不授生产使用权。
- Mac 和 Win 原维护目录 `first-standby-88a906ed35883860` 各 26 件，清单 SHA-256 `88a906ed3588386097f3abf6bfdb3ce726dd516c3c529a921a3ba56f97c2a650`，两端音频环境各通过 65 项。Win 通用环境跳过的 3 项已在音频环境补验。工作树完整测试另含安装器和其他组件。
- 三次前置失败分别为缺少 pwsh、沿用旧会话指令、管理目录限制专岗读取。均未执行登记脚本。Windows 私有目录模式 0700 不继承原程序读取权限。管理包仍私有。只读程序由[安装器](install_voice_reader.py)按 8 文件清单分发。在受控 Windows 维护入口以隔离 Python `-IBS install_voice_reader.py <管理包完整摘要>` 核父目录与既有只读程序的权限、校验源、继承落盘及逐文件读回。不得更改源、放宽 ACL 或混入业务原件。实测包 `first-readback-c46a876925c1e7b3`，摘要 `c46a876925c1e7b39dc455b776582ef6054353eb9a897a570223b1514a2d9512`。安装后再以实派身份核可读。
- [限定调度](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29821-0918-7d74-b77d-05af3b608741)仅本例。新评论第一轮仅文本接收，无工具。原生 fresh Run `01a29822-072b-7cd1-afdf-53bf73300ade` 实核非续会话、独立工作树和一次工具调用。[原岗回证](http://10.207.56.3:3000/cloud-work/issues/CLOU-179#comment-01a29822-9267-730b-899c-d986200a5218)版本和计数均符，执行禁用。已恢复专岗原指令、私有停新和原卡指派。该次不读声线私有输入，不验证模型加载、额度、生产冻结或真实 Guard 许可。

### 较早的隔离验证

**自主重建候选。** Mac 与 Win 原受控集成目录新增禁用包 `first-standby-2219c8e3aa1e8e2d`。22 文件逐件读回，两端各 47 项隔离测试通过，含同料跨集区分、本集批准不继承、改候选 active 不能作为正式导出。未核真实材料与服务。回退可直接停止使用该包，保留旧版和原账，禁止重置消耗。

**项目负责人核读候选。** [委托原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a296b7-f250-7d77-86a8-37759ae8c60f)随候选钉住。Mac 与 Win 原集成目录新增 `first-standby-41545d2755dbb3ec`，各 22 个文件读回相符，分别通过 46 项隔离测试。只读对照 179 归属、177 原帖与实际 lead 一致。Base 核读分支只在合成输入验证，未取真实库或开启领录。回退时停用此候选，保留旧版及历史记录，旧版的核读人不自动复权。

- [原卡正例](http://10.207.56.3:3000/cloud-work/issues/CLOU-179#comment-01a29668-b667-7da6-aff2-361ebf813705)对应新专岗 `5e95d31e-f625-4197-be12-71920608e4ed`。Win 独立探针 `first-check-9b966f0d89754441`，首次候办点名时 Guard 拒绝。实际受派后 Run `01a29667-bdc0-7e25-9925-28413d3af056` 的身份、工作树及临时区通过。错卡、错岗及到期为内存反例。真实绑定 0。另两次仅回报、未执行脚本的 Run 不计通过。专岗调用范围一度变成全工作区，已恢复私有，变更来源未证。原卡已交还负责人，专岗停新。
- 两端 `~/.multica/integrations/first-standby-98b8756243c5ca2e` 各 20 文件，未配置正式写者入口，无真实模型输入或钥匙。Mac 和 Win 原音频环境分别通过 40 项合成测试。Win 默认解释器缺 NumPy 时跳过两项。清单内 Base 12 件、CustomVoice 13 件核文件大小及配置摘要，未读权重内容。实际加载、真实库绑定、监督器与生产回退尚未通过。未触碰事故旧根，不得从禁用包直接启用。回退时停止引用该目录，保留原发行及账本。

**2026-12-21 增量。** Mac 和 Win 在原集成目录新增禁用包 `first-standby-84d0e7a08a8f6732`，22 个文件逐个读回，含只读恢复核验和显式预置分支。Mac 与 Win 的 Qwen 解释器各通过 44 项合成测试。Win 通用解释器缺 NumPy 跳过两项，已在 Qwen 环境补验。无登记、领录或生产切换。停用该候选即可回到原验收包，原账与原件保留。

### 缺历史配方时

真实参考 WAV、原样逐字稿及有效参数有独立依据时，直接建立新版本，结束旧合同查找。历史摘要用于核对来源。仅在主张恢复历史原件时才要求其具备 `replay_evidence`，不得补造。用上方同一检查命令，按[合成实例](test_first_recovery.py)准备两份相互约束的输入。

1. 另建 `fanren.base-recipe/v1`，只含 schema、canonical_id、selected_voice、seed、reconstruction。后者固定新修订 revision 与独立原据的 basis_sha256。selected_voice 明列 model、revision、mode、reference（text、sha256）、clone_prompt_creation（ref_text）、generation_call。保留原九项（六项采样、两项采样开关及 max_new_tokens）。扩展版另固定正有限数 repetition_penalty 和布尔 non_streaming_mode=true，两项必须同时保留。无依据不增删、不填默认。历史原件含扩展项时，原件请求在 sampling 之外也须提供完整 generation。
2. 审定请求沿用 scope、purpose、valid_until、role、text_sha、frames、seed、reference。用 recipe 引用新配方，generation 明列完整参数，reconstruction 与新版本相同。不得同时传历史 original、sampling 或 library。输出 `fanren.rebuilt-base-candidate/v1` 仅可送独审核源。核验工具无法自行证明依据真实。
3. 获准登记后仍按原生回证与实岗流程核对。正式输入的 original 指向新配方完整摘要，合同和新批准快照都必须绑定 reconstruction，批准类型为 `fanren.rebuilt-base-approval/v1`。旧批准不兼容。实际使用前复核同版字节和参数，未核不得开录。

有可信历史预检时，可在获准隔离区按[测试示例](test_first_recovery.py)调用 `first_recovery.recipe_from_preflight`。先独立核角色与原声线标识的映射、历史合同摘要、预检原字节摘要，另用同版记录核 `sha256(canonical({"seed": seed, "generation": generation}))`。传入该预检、真 WAV 和逐字稿原串，返回含私有文本的新配方字节，原样交上面的 compare 核验。只回传范围、原据号、差异和摘要。复核包只作线索。原合同内引、提示创建历史及后处理未证的部分分列，严禁用重建结果自证历史。逐句计划只可收紧 max_new_tokens，其他设置与批准逐项、逐类型相符。

2026-12-21，Mac 和 Win 的 `first-standby-1eec4b74760149fa` 各 22 文件同版，Mac 与 Win 音频环境各通过 58 项。Win 通用环境缺 NumPy 的三项已由音频环境覆盖。真实参考与历史预检只在 Mac 离线比对，模型调用用替身验证。原生产入口未切换，回退时停用此禁用包，原发行、登记与已耗保留。

2026-12-21，Mac、Win 新增独立禁用验收包 `first-standby-b89f702a4c68408e`，各 22 文件核符。两端各通过 52 项测试，Win 通用环境缺 NumPy 的两项已在原音频环境补验。含 321,644 字节合成静音与 31 字符合成文本，未读真实旁白。无登记、激活或领录。回退时停用该验收包，原发行和已耗不变。

## 发布、预检与退出

构建器对照仓内固定的禁用基线逐项核项目、原卡、版本、原料摘要、先行集合与索引，另制清单不能自行换卡或漏掉索引。每次现场检查在本次调用内共用同卡评论和 Run 列表。下一次检查重新读取。启用前必须在 Win 受监督子进程的实际身份下核 CLI 和只读权限、最远前序原件的可见性、完整读取和最慢路径耗时，验证仍有足够的 180 秒窗口。核不到时不得领用。

[构建器](first_release.py)只在授权的 Mac 维护端写新的 0700 私有候选目录。须在维护端离线核清输入并能只读访问原卡，沿 [role_package](role_package.py) 取同版依赖。未齐备时不得以测试数据或临时放行替代。

```sh
../decision-service/.venv/bin/python -IB deployment/fanren-audio/first_release.py "$SPEC" "$REVIEWED_SHA256" "$INPUTS" "$NEW_PRIVATE_DIR"
```

Win 仅接收和核验。由受权维护人沿原入口放入全新受控目录，核访问控制。用另行取得的 Mac 构建回执摘要运行 `python -IB first_release.py verify <目录> <SHA256.json的SHA256>`。使用受信维护端的核验脚本，不执行待验包代码。核对文件集合及每个字节摘要，权限拒绝就保留现场，不改 ACL。两端隔离测试都核合成包的生成和接收，Mac 另验真实私有目录模式，Win 另验本机构建被拒。合成测试不证明现场私有包已交付。

核对输出 SHA256.json 及每个文件，双端维护人核实际使用的 Python、依赖版本、受控权限和目录不可篡改。发布前按[受管发行步骤](role-scopes.md)停新、核在途、窗口、票据、锁及余额，保存现役读回和可恢复基线。原发布人按原入口只增本卡独立内容寻址包，不替换既有角色包、受管桥、全局选择器或旧目录。切换后读回新包摘要及实际身份。未核同卡准入、错卡、错岗、过期拒绝、无消费预演和恢复能力时不接生产。

Win 在受限本机原生 Run，以现役受管解释器 `-IB first_cast.py plan ISSUE SLOT ATTEMPT` 获取同一槽的两份 Guard 操作清单及预扣预测。只读 plan 不证明实际权利。使用原资格登记机制分别核 recording.claim 与 recording.produce 或 recording.rework。原账号在原 GPU 排程中必须已有匹配本卡、槽、注册号、原生 Run 的单槽授权窗口，无其他持有人未归窗。入口不会替人创建窗口。需先核实该账号具备合法预约与归窗条件，否则保持停录。按原调度写同 Run 的 FANREN-ROLE-DISPATCH/1，具体字段见 [live](first_cast.py)。有权执行时的参数为 `record ISSUE SLOT ATTEMPT RUN WINDOW DISPATCH`，对账为 `observe ISSUE SLOT ATTEMPT`。Mac 不转交令牌。

本集按完整话轮每槽一次，不自拆超长槽。首录至多 100、补录至多 20 且每轮至多 2 次，领用和调用各至多 120。每次保守预扣监督器 180 秒，4 小时最多 80 次，失败不退款。一次实际授权再取各限制最严者。首次进入 Guard 前保留 first-claim.pending.json。失败、失联或本地账不完整时不得清标记或改号，按原执行号核 Guard、SQLite、Job、进程退出、原件和窗口。停新或到期后由原管理人核在途，恢复已验证的入口并读回；保留原件、待核记录和 first-quota.sqlite3，不回滚额度。
