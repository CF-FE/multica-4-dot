# Win 本机音频入口 · 416

制作和监控均在音频岗的 `fanren-audio` 内。宿主提供受保护解释器、身份与原账适配。写者只能操作自己的 work。Windows Job 限制进程数、内存与运行时限，退出核余进程。监控记录是技术证据，不能替代原生账证、独立听验或父级核收。

## 受管发行方一次构建

在 deployment/fanren-audio 执行，所有路径取物理绝对路径。Skill 源必须为 CF-FE/fanren-work 的 skills/fanren-audio 0.6.0 源文件，排除本机缓存和 .DS_Store。用 local_release.skill_pin 核对 local_release.SKILL。取包器 --help 成功不证明能生成，原包 RELEASE=None。本工具保留上游为输入，另建本机候选，在派生包中绑定受保护解释器、桥和客户端摘要，不覆盖 Git、缓存或现役。禁止把派生包冒作原 pin。

输入 SITE 由受权维护方独立交付。site.json 的 SHA-256 从独立回证取。字段如下。

- principals 只含 writer。supervisor 是沿用原工单的监控标识，不是第二个登录账户。看护账户、S4U 任务、跨身份句柄授权及跨机桥均已退役。
- launcher 固定为 C:/ProgramData/FanrenAudioRuntime416/venv/Scripts/python.exe，interpreter、bridge_python 填其实际基础解释器映像，使用 Win 进程读回的规范绝对路径。pins 按 launcher、interpreter、bridge_python、cert.pem、endpoint.json、quant_factory.py 逐项填已核 SHA-256。后三份为 SITE 同名受信原件，不接受业务岗上传替代。无密钥、令牌输入。模型和工具仍按 managed_voice.load_context 的原路径与原 pin 校验。
- 维护端先验源码与 SITE，执行下列命令。OUT 是新目录。输出的 manifest、skill 及 files 必须独立取件复核；实际绑定改变字节，审完后才允许安装。manifest.json 自身摘要为 MANIFEST。现场参数缺失不得用测试值。禁止手改程序常量。

```sh
python -B -I -S local_release.py build "$SKILL" "$SITE" "$OUT" "$SITE_SHA"
python -B -I -S local_release.py verify "$OUT" "$MANIFEST"
```

Win 有权维护人在受保护暂存目录先独立核 maintain.ps1 与 manifest.json，然后按实际授权运行下列命令。保留原包目录供回退，禁止执行未获准脚本或改变执行策略。

```powershell
.\maintain.ps1 -Action Install -Expected $Manifest
```

固定根 `C:\ProgramData\FanrenAudioLocal`。Install 仅用于新装，不覆盖存量目录。存量更新先停新、核原件和账，再按独审清单更新程序，读回每项摘要与原账锚。禁止重建 attempts 表或覆盖已交付版本。原卡指定入口时用受保护解释器直接调用 Skill。

## 416 原号续办记录

[416 原卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-416) 在 0.5.0 下首次预检已通过，原临时看护账户的执行策略拒绝运行脚本。领用 441138bf 已报，生成 59ac1e31 未出票，未见模型启动意图或音频。临时账户和任务已撤。原 Job 07c3dab7 保留。

仅适用于已批准的 QA101 同号续办。维护方确认旧 Run 终结、原生成号无票无扣用、无在途与新停令。原目录仅有唯一未绑定行、0.claim、失败标记和原锁。封存快照及旧标记，保留原库、锚、锁和领用。受保护 inputs/resume.json 固定原号、Job、旧 Run 和摘要。新 Run 验现权，沿原行独占写入续办标记，只接续尚未开始的生成。任一条件不符、已产生意图或结果不明，停新按原号核账。不能重复领用、删标记或换号。

0.6.0 已沿原 Job 续办一次。配音岗本人预检通过，领用未重扣，生成原号已出票，票到期未使用。未见 consume、生成开始记录或 WAV。保留本轮两个 STOP、原行、启动和监控记录。原未绑定行续办条件已不适用。禁止凭本节历史过程重放。

## Win 专用运行副本

固定 qwen-tts 0.1.1 的 `core/tokenizer_25hz/vq/speech_vq.py` 在导入时调用 SoX 帮助命令。双进程 Job 中该调用触发 WinError 1816。12 Hz 预置声线不需要 25 Hz 的 XVectorExtractor。仅在项目专用运行副本把模块顶层的 `import sox` 移到 `XVectorExtractor.__init__` 内第一处 `sox.Transformer()` 之前。保持其余字节与行尾不变，保留原件。两版 SHA-256 分别为 `7c68fcba8c508d8a18e2241b563302d1bf46f8ecb1515c59222263d8524bb298` 和 `437a97e02e991b1d892e76928287abca2f988244b5101cbe86a11477c9efd759`。其他版本需重新评估。

隔离副本在原双进程限制下完成离线导入，确认 Qwen 来自该副本、CUDA 构建 12.8、SoX 未加载、退出码 0。受保护发行未更换。实岗首次异常未回传，不能只凭隔离复现推定实岗首因。验证不读取权重或生成音频。宿主导入成功不证明实际岗位生成通过。保留原程序、模型、权限、进程限制及业务停令。

## 每项准备与本人入口

1. 沿原受管输入核 profiles/416.json 和同版脚本、验收清单、逐项内容。QA101 Vivian 与 QA102 Ryan 分别 recording.produce 一次，仅 QA102 v2 recording.rework 一次，原词同声线同种子仅延长指定停连。必须有前版原音与核收依据。三次合计上限，不借正片额度，不克隆、发布或入库。最晚北京时间 2027-01-02 22:10 或更早现权截止。
2. 仅实际写者 416 本人在获准 Run 用原生工具。固定 subject 的 operation_id 为 QA-AUDIO-01/轮号/版本/generate_custom_voice；版本按 qa416.material 与 managed_voice.Job.subject 的完整 unit、冻结及领用版本重建。合同、参数、授权和先前 WAV 必须确证。原生 question、同卡有权答复、bind、独审及必要 claim 分别核实。仅使用原生算出的执行号。安装包带未修改的 native_qualification.py、policy.py、reply_client.py、guard_writer.py；含糊答复拒绝，不自动采纳建议，不调用第三方语义服务。

```powershell
$R='C:\ProgramData\FanrenAudioLocal'
$P='C:\ProgramData\FanrenAudioRuntime416\venv\Scripts\python.exe'
& $P -B -I "$R\program\runtime_local.py"
& $P -B -I "$R\program\native_qualification.py" question auto QA-AUDIO-01 --action $Action --subjects $Subjects --terms $Reviewer 1 $From $Until
& $P -B -I "$R\program\native_qualification.py" bind auto QA-AUDIO-01 --action $Action --subjects $Subjects
```

3. 派工前父级冻结原料。受保护交接执行 `maintain.ps1 -Action Prepare -InputPath $Inputs -Expected $IndexSha`。索引含 issue、slot、operation 和七件摘要，另核脚本、计划与内容。正常备料用新 Job，禁止预填 Run 或覆盖旧件。原号续办不再 Prepare。就绪目录按原生成号唯一。未领用且已核旧 Run 结束、双号有效未用、无异常，才可由本人新 Run 临用同一份备料。
4. 配音岗在受派 work 使用同一入口。可先查 status，produce 自动核本人身份、工作区、原账、模型和双号，按已定槽位完成一次领用及制作或返修。出现错误、已有领用、未知或失联立即停新，凭原号对账。禁止拆步重放或替换身份。

```powershell
$Station="$R\skill\scripts\station.py"
& $P -I -B $Station produce
```

三槽均核收后由配音岗执行 `deliver`。质量岗用 `verify --mp3-sha256 $Digest` 独立核验，摘要从交件取得。技术核验通过仍需独听和父级核收。

### 只读否决复现

test_inspect416.py 用真实 authority.authorize、协议、适配器和判定，替换 native.allowed 与 native.query。三种录音动作均实测如下。inspect 返回 blocked、ticket=null，所有有结果的行都含 diagnostic_only。下表列除此之外的完整原因。空集不授权。

| 隔离输入 | 附加原因或分支 |
|---|---|
| eligible 或 pending | 无，remaining=1。依 route_check 和本次 prepare 记录区分 |
| 授权锚点撤销信号 | revoked_or_ambiguous |
| 独审帖定向信号 | 无，但 signals=1，拒绝 |
| 缺 proof 或失权 | authority_invalid |
| 缺登记或快照 | authorize 返回 None，HTTP 层拒绝 |
| 到期、锚点变更、连续性断裂 | 分别为 outside_period、anchor_changed、continuity_gap |
| 适配器前提失效 | invalid_evidence_or_clearance |
| 成员代际变化 | 无，但 inspect.version 改变，拒绝。consume 版本冲突单独返回 blocked 与 version_changed |
| committed 或 writer_returned | quota_exhausted，remaining=0。只核本次已消费原号，领用另核同 Run 回执与独审引用 |
| 已耗且撤权 | authority_invalid、quota_exhausted |

每个在办进程独立固定快照版本，inspect 版本不与 prepare 版本混用。新操作不从已耗状态恢复。任何额外原因、信号、失联、跨版本或阶段矛盾均停。真实 SQL、网络、出票与消费未运行。

### 监督与回退

内置线程通过原始句柄核对挂起进程、命令、受限 Job、退出及实际 WAV，证据在 work/monitor。0.claim 与监控记录均不授予新执行权。质量岗独听后由父级核收，受保护交接沿 `maintain.ps1 -Action Accept` 导入原卡三项回证。异常先 Status 核账，已撤销的任务用 Rollback 封停并保留原件。旧版本仅用于追溯。

## 独审离线复验

从 fanren-work 导出与 local_release.SKILL 一致的目录作为 SKILL。DATA 仅含 416 三份 JSON 数据，TMP 为私有空目录。Mac 执行以下命令。

```sh
for suite in test_host416.py test_qa416.py test_local_release.py test_inspect416.py; do
  sandbox-exec -p '(version 1)(allow default)(deny network*)' /usr/bin/env -i TMPDIR="$TMP" /Users/ghy/.venvs/fanren-skills/bin/python -B -I -S "$suite" "$SKILL/scripts/qa_client.py" "$DATA/416-inputs.json" || exit 1
done
```

Guard 测试使用真实判定及合成原生数据，其余测试以临时 SQLite、模拟调度与句柄及合成站点元数据验证程序分支。离线套件不验证真实 Windows 任务、ACL、清退、登记、权重、模型导入、音频或独听。现场参数和派生包摘要仅在实际受信输入到件后核定。
