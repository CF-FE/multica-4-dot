# Windows DSH 独立工作区

## 现行工作方式

原生 worktree 的结构化附件用[受管附件入口](../../docs/v3/workspace-safety.md#win-dsh-工作树附件隔离)。下方仅 in_place 条件命中的旧目录重定向不覆盖 worktree。两个入口均不授予业务许可。

隔离委派沿本次 Run 默认根。pwsh 省略 workdir，先用 Get-Location 核实。禁止猜路径或复用前一次目录。工具要求必填时 workdir 可传空字符串，justification 填实际用途。标准库测试用 DSH 专用 Python。遇 ENOENT 先查工具实际传入的目录和程序，不以此认定 ACL 被拒或解释器缺失。

宿主只按 Multica 原生在途身份、委派和项目执行方式选目录，无项目、岗位、卡号、路径或评论措辞配置。启动器不读取 review-workspace.json。普通生产与工程沿原生目录执行。以下条件全部满足时才分离工作区。

1. Agent 最近 50 项与原 Issue 在途列表都唯一命中当前 running Run，工作区、任务、岗位、运行时、实际 cwd、触发评论与委派源一致。须为 precise 的 comment delegation，evidence.ref_id 与原触发相同。人工 fresh 重跑须在最近任务中精确核回原委派、同一岗位、运行时及触发。启动时 work_dir 可尚未上报，已有值必须匹配。
2. Issue 在 in_review，受托岗位与主责不同，项目未归档。原生委派来源与未删除、未编辑的触发记录一致，不解析正文。主责、委派人均无需是项目负责人。普通 in_progress 委派保留原目录。进行中的工程验收允许本卡主责接受另一岗位的明确隔离委派，仍须核完整委派链。只选工作目录，不授审核资格或生产许可。需要在进行中卡片隔离审核时，由委派 Run 在原生定向评论首行写紧凑 JSON `{"mode":"isolated_review","issue":"卡UUID","agent":"受托岗位UUID","source":"本次委派Run UUID"}`，按此键序代入实际 ID。只选目录，不授予权限。审核中卡片的非主责原生委派无需声明。
3. runtime list 的当前 daemon 对应 project resource list 唯一 local_directory，execution_mode 为 in_place，目录等于实际 cwd。原生 worktree 保留。原生读回缺失、身份不符或资源不明均不切换。需原地写的工作应由实际执行者作为原生 assignee 承接或走原地工程路径，不能从自由文本判断非主责受托人的写入需求。

**附件处理。** 在 `in_progress` 卡，现任项目负责人可沿同样的原生定向委派链，首行用 `{"mode":"isolated_task","issue":"卡UUID","agent":"受托岗位UUID","source":"本次委派Run UUID"}`。只用于在独立目录处理获准附件、取证或生成可回传的文件。核当前目录与 `MULTICA_DSH_TASK_WORKSPACE` 一致后才处理。没有该标志时回报未选中。审核仍用原声明和 `MULTICA_DSH_REVIEW_WORKSPACE`。两者不混用。

从运行账号的 LOCALAPPDATA 派生 MulticaReview 或 MulticaTask 独立根，按工作区、项目、Issue、岗位和 Run 五项标识的 JSON 数组计算 SHA-256 子目录。只重写该任务的 execute.cwd，移除旧会话复用，限制子进程 TEMP、TMP、TMPDIR 到与工作根同级的 <摘要>-tmp，避免 DSH 拒绝嵌套的临时根。实际路径重定向、与生产目录重叠或创建受限时拒绝启动。退出仅清理仍在原位置的空 tmp，非空证据保留。重启重新核在途，同号复用，不同 Run 隔离。原生守护进程的项目锁、账号 ACL、岗位和模型均不改变。目录选择不认证听辨能力，也不授予生产权限。

**原地实派。** 普通 direct Run 保留项目原目录。当前 Windows DSH 准备可写根需要调用者拥有该目录并具备 WRITE_OWNER。共享根不满足时，派发前改选能在原地执行的获权运行时，不能把附件模式用于索引写入。先验本机身份、原件和只读操作清单，再核实际执行权。遇环境失败按[终态接回](../../skills/workspace-coordination/references/continuation-triggers.md#交回件时触发下一步)处置，不递归修复 ACL 或切到完全权限。

### 2026-12-20 部署回执

win-work 空闲时仅替换 `~/.multica/integrations/dsh/review-workspace.cjs`，从 `89b6e65e2157` 至 `1ddcf27a5a15`（SHA-256 前缀）。启动器 `b328e2039f92` 与脚本权限未变。两端 Node 12 项通过。宿主用模拟原生委派、已装路由与真实 AclSandbox 验证新独立目录和同级临时区读写、清理。另核越界拒写及只读拒写。新模式自然委派待验。回退先核原脚本无后续修改、DSH 空闲，验证同目录 `review-workspace.cjs.router-20261220-1411.bak` 原摘要，原子恢复并对比权限和启动器。停用新声明，保留旧审核路径和既有工作成果。

## 部署与验收

在宿主空闲时核原启动器、脚本及历史配置摘要并备份，归档旧 JSON。运行 `node --test deployment/dsh-ops/review-workspace.test.cjs`。将脚本放在当前启动器旁，保留原 profile 与钩子配置，仅以固定参数分流，替换下列宿主路径。

```bat
if /I "%~1 %~2 %~3"=="--profile multica --stdio" if "%~4"=="" goto review_workspace
call "<原DSH.cmd绝对路径>" %*
exit /b %errorlevel%
:review_workspace
"<已安装Node.exe绝对路径>" "%~dp0review-workspace.cjs" "<原DSH.cmd绝对路径>"
exit /b %errorlevel%
```

隔离覆盖跨项目、岗位、并发身份、重建上下文、错误证据、worktree、重定向和清理。生产另核原生委派及实际工具 cwd、临时目录清理、写者原地操作、原件读取和回件。受限 Python 临时文件另核 [tempfile 适配](python/README.md)。回退前核对空闲及备份后变更，恢复原生直启并保留既有证据，避免重开旧特殊路由。

## 历史记录

以下仅保留旧验收证据和专用工具说明。原有单卡、负责人和音频专属路由已退役，不作为现行工作区部署依据。

## 凡人独立审核运行环境与断流恢复（2026-12-11）

Win 0.14.2 在启动 DSH 前对 in_place 的真实路径持锁。17:12:30 的 daemon.log 记录 CLOU-122 等待的锁由 CLOU-125 持有，17:17:44 才获得。调整 DSH 子进程的 cwd 只能隔离工具，不解除这把锁。保留原生产资源和执行端锁。

1. 专用 profile 为 fanren-review，登录使用同一工作区原账号。Mac 执行 `python3 -I -B deployment/dsh-ops/login-review.py` 后在本机打开 http://127.0.0.1:18479/ 。页面仅在点击后沿原内网 SSH 发起原生登录并转发回调。登录成功后关闭转发。不要转发回调链接、复制原配置或把凭据放进仓库。
2. 核设备身份、工作区和目标审核岗，再启用用户交互会话下的 MulticaFanrenReview（Limited）。启动脚本为 start-review.ps1。显式指定独立 daemon ID，避免普通 profile 与生产合并。原目录和原 daemon 均不重启。只允许 DSH，核服务端实际发现的运行时与 owner。使用空白本地 Git 仓库作为审核 worktree 来源，不把 D 盘生产目录初始化为仓库。
3. 在原项目为该 daemon 单独挂 local_directory/worktree。先核新资源的 project_id、daemon_id、execution_mode、目录，再核原生产资源仍为 in_place。切换前按 agent tasks 核 running、queued、dispatched、waiting_local_directory 均为空，并核在途回执。只改原审核员 runtime_id，读回岗位、模型、权限、挂载。未通过时保留原运行时。排空后可切回原 runtime 35748483-688b-4376-9cf9-6e1aa0f18d72，核绑定后停专用任务。保留已生成的 worktree 和业务证据。禁止单独用无显式 daemon ID 的 daemon start 启动这个 profile。
4. 并发验收要有两个不同 Issue 的 Running 区间实际重叠、目录不同、来自同一原审核员及各自的原卡回执。单个任务成功不足以证明并发。

### 中断时沿原证据恢复

每次先查精确触发、审核员、未完成 Run、已交件、原附件和原项目登记。已有回件只补回账，已经排队或执行时不再派发。网络错误不代表业务退件。连续断流后暂停重复请求，检查运行环境和原调度人的恢复安排，仅由原负责人沿原触发做一次有依据的恢复。

Win 可在本次审核目录保存原执行帖 FANREN-ADR005 的单一 JSON 为 execution.json。对来自原卡、同一登记的单槽 WAV 可执行以下命令，最后一项为可选的新文件，直接保存 UTF-8，已有同名文件时不覆盖。避免通过 Windows PowerShell 5 的重定向把附件转成 UTF-16。只有原冻结口径为单声道 PCM16、24 kHz、10 ms RMS、−40 dBFS 时使用。工具绑定原摘要和槽，保留句中静音，只计算测速字段。回执由本人核对原稿、听感及实际覆盖后填写。

```powershell
node "$HOME\.multica\integrations\dsh\review-wav.cjs" .\original.wav .\execution.json .\measurement.json
```

[125 原审查帖](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a26437-555d-78ba-8dbd-679cd5aa4b9f) 的三个流请求在约 15 分钟后中断。代理记录有上游 HTTP 200、HTTP/2 INTERNAL_ERROR、最终 408，未见 response.completed。Win 原审核目录与 Mac 原卡附件分别算得 162960 帧，实际比率 75.4865%，写入字段按冻结规则向下取整为 7548 基点。仅用于复核测量，不代替独审。测试命令为 `node --test deployment/dsh-ops/*.test.cjs`。

### 上线证据与切回

12 月 11 日现场，原 Win daemon 继续在原 PID 29352 运行。新 daemon `4d2635f9-d2c7-425e-97de-960fd2c7464d` 使用独立配置、原账号和 0.14.2。登录任务采用 Interactive / Limited，未提升生产根权限。首次发现的额外 OMP 已在专用进程排除，删除了该进程产生的无绑定离线注册；常规 OMP 不受影响。新 daemon 只提供私有 DSH，沿原账号可见工作区发现，新增项目目录绑定只在 fanren-work。原启动器精确路由的临时兼容项只覆盖 r13 原触发；配置备份为 review-workspace.json.before-122r13。

- 新资源 `f5e1b259-1fa3-4bc9-ba2b-6f5226bbc0df` 对应用户自有的空白本地种子 `%LOCALAPPDATA%\MulticaReview\review-input`，无 remote。原资源 `bab408e6-2d47-4b42-bb10-1c226a145536` 仍是 `D:\fanren-workspace`。
- 原审核岗 `57fee1c5-429c-4f28-86a6-1194def8b3bd` 读回 idle、无在途后仅更新 runtime_id 为 `0a8c9a53-f0ba-4d4e-b872-89ba55d8a1ec`。对比除 runtime_id 及更新时间外没有其他字段变化。切换针对整个岗位，在其他项目同样使用新运行时，其他岗位未变。
- 北京时间 17:34:55 [125 复核](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a26474-9d01-7c68-92aa-4d7f08c332b4) 启动 `01a26474-9d16-7668-843f-4fd5255cb3dc`，17:34:57 [122 补核](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26474-a5c7-7ac7-8fa7-2039eca4ec5f) 启动 `01a26474-a5da-7f09-88e2-2bb35469458d`。两者重叠，宿主 git worktree list、原生 Run 和工具输出均确认不同工作区。125 的工具取回原 T028 WAV，122 的工具能从用户所有的目录读原线程。运行与业务结论分开验收。

若需退回原岗，在原生 agent tasks 和两卡 runs --active 核清后，执行 `multica agent update 57fee1c5-429c-4f28-86a6-1194def8b3bd --runtime-id 35748483-688b-4376-9cf9-6e1aa0f18d72`，读回同一岗位。核专用 daemon 无其他在途再在 Win 停用任务 MulticaFanrenReview 并执行 `multica --profile fanren-review daemon stop`。保留工作区、配置和回件。切回会恢复共享目录排队，不能假定所有新触发都具备原目录权限。

两条审核 Run 均已完成，同时运行约 149 秒。[122 无损工具核查](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26476-b3ab-795a-bb1e-a0f541dd0a39) 已能正常执行命令，但因无法核证输入无损仍为 pending，未重复首读。[125 正式独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a26478-3942-71b0-abb3-eebf06754846) 使用原 WAV 复算，结论为未达标。原 measurement.json 带 FF FE，按 UTF-16LE 解码后与正文实测一致。现场工具已增加直接保存 UTF-8 的可选参数，Win 用相同 WAV 验得 162960 帧与 7548 基点，原证据未修改。此次恢复不证明供应端不会再次断流。

主机文件为专用 profile 下的 start-review.ps1（SHA-256 前缀 3fa02b20ffe5）及原 integrations/dsh 目录下的 review-wav.cjs（f410e4ea1d73）。审核岗的 DSH 仍使用原 multica profile 与模型。回程若要求读取 measurement.json，用 JSON 解析器按 BOM 识别原字节，不覆盖原附件。

[工程验收原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-166#comment-01a2647e-147f-7cf3-9c42-7823365b9c93) 已附双 Run 与部署依据。125 的 [r6 结果报告](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a2647c-fe65-700f-ac56-0ef92d138602) 对应原 observe r1 已确认，回执指向独审本人评论。通用引擎生成一次原生 renew 唤醒 01a2647d-8c25-738c-a20f-d46764287525，绑定源 Run 01a26478-3969-71a3-8476-d73b5c8c1910。唤醒本身不作为领用与新 Job 的证据。

## Win 本地音频听核

仅在原卡已指明同版候选、前后对白和审核范围时，使用普通 win-work-review 身份。先沿原登记、WAV SHA-256 和原帖排查已听、在途及未确认的结果。只补缺项。原音和直连已经分别核过时，不得为了刷新状态重跑。原先的 review-wav.cjs 负责测量，不能出具听辨结论。

review_listen.py 使用 Win 已有 Qwen2.5-Omni 7B Q4_K_M、配套投影和 llama.cpp b12098 的多模态 CLI。离线、CPU、无常驻端口。运行前检查原资源控制模块和固定模型文件、会话、共享资源互斥和可用内存。每次推理在受限 Job 内运行，保留本次进程和监测回执。模型只读取单段或顺序直连的匿名 WAV 以及固定提示，不给台词、角色、发音答案。模型输出属于待独审的材料，不能作为自动验收决定。

下载已核摘要的原卡附件到本 Run 工作目录，按前段、目标、后段提供三对文件名和 SHA-256。使用同一台机器的 CPU 语音质检环境，脚本装在既有 DSH 集成目录。命令示例中的变量须由原卡原件填写。

```powershell
$py = 'D:\fanren-work\_preparation\asr-qa-sensevoice-cpu-20261031-1\venv\Scripts\python.exe'
& $py -I -B -X utf8 "$HOME\.multica\integrations\dsh\review_listen.py" --clip $previous $previousSha --clip $target $targetSha --clip $following $followingSha
```

输入须为同工作目录的 24 kHz、单声道 PCM16 WAV，合计不超过 30 秒。保留目标原文件全部字节。连听用三份源文件的全部采样，不加停顿，不裁切，不改速，不改音量。超限时报告需要合适的已授权上下文，不自动截短。监听结果按三份输入摘要的顺序确定工作目录 listen-*。同目录遇既有记录即停，跨 Run 先核原帖，切勿换目录重试。

已核过单段或三段超限时，可在原审核范围内分别补齐缺失的接话。给前句与目标、目标与后句两对完整原件，每对仍受 30 秒限制。每次只评价一处接话，保留原采样和顺序。连续三段的整体听感仍留待核。若只缺同角对照，先确认参考和角色，再用独立的比较模式。

```powershell
$tool = "$HOME\.multica\integrations\dsh\review_listen.py"
& $py -I -B -X utf8 $tool --join-only --clip $previous $previousSha --clip $target $targetSha
& $py -I -B -X utf8 $tool --join-only --clip $target $targetSha --clip $following $followingSha
& $py -I -B -X utf8 $tool --compare-only --clip $reference $referenceSha --clip $target $targetSha
```

每对结果各有 join-* 或 compare-* 目录，按输入摘要顺序确定。核接话时用 inputs.json 首段帧数定位接点。核对应 begin、Job 和 return，报告实际听到的范围。目标片段可能在多次输入中重复出现，同一素材时长只计一次。

审核者需核对 inputs.json，以及实际运行的每个步骤的 begin、return、Job 退出与零残留、音频编码日志、原始输出及摘要。未编码音频、失败或未知时只报已证范围。区分实际模型输入时长、真人听核时长、逐字疑点和技术测量。原词同音歧义保留。声纹身份不能仅靠模型自述确认。直连只作接话参考，正式接缝须核同版装配片或准确时序。沿原帖补普通回件，不重发原 verification，负责人另行核收。停用时先核进程及原件，停用该单独脚本即可，既有测速入口保持可用。

### 125 实卡证据与补项

首版工具 c9d250ba 经 [原审核岗 Run 01a264ce-9ae5-71dc-9b94-c887f3b4b097](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a264d4-2be6-7354-8939-9da3068e6085) 在普通会话输入 P028 r6 原音 7.12 秒及三段直连 27.5497 秒各一次。两次编码完成、退出 0、残留子进程 0。原卡返回的两组 stdout 和 stderr 摘要已核，Mac 用三份原附件重建直连，165120 + 170880 + 325192 帧，SHA-256 为 82507e9b58463ad8ae904497654cb73eda750c49661d6b84b34d1b6354943437，与 Win 返回一致。P028 单段回答的 22 个汉字与冻结文本一致，直连回答出现地名分歧。保留原始分歧，不据此自动验收。

版本 7ad7a321fec66c850c097717c4e66154639740dc6d7a478defb5ff231ad75c74 增加独立的 `--voice-only --clip $target $targetSha`。用于已获准、原单听未给出声音表现的补项，每次只对原始目标 WAV 作一轮声音描述。禁止将模型音色评价解释为声纹鉴定。仍须核实际模型回包和音频编码完成日志。该模式结果在 voice-*。回退前核空闲、原始摘要和未决回件，按摘要复原 integrations/dsh/backups/review_listen.c9d250ba.py；旧版不接受声音补项参数，应同步撤回 Skill 中对应说明。

声音补项 [委托](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a264d4-b747-7712-8c10-5c84b19eaa9b) 对应 DSH Run 01a264d4-b75f-7adb-8859-8f3990db7a0b，模型只接收同一 7.12 秒原音和不含台词、人物或预期答案的声音问题。Win PID 42160 退出 0、残留进程 0，输入、标准输出、错误日志摘要以及实际编码记录均核对。模型描述为年轻男声、问感不明显、首尾无明显生硬截断或异常噪声。感知年龄仅为模型主观听感，不能据此推翻原声线绑定。两版工具均为本地推理。单听、直连和声音补项重复覆盖目标，不能将三次时长相加作为独立素材覆盖度。原始音频和回复归原卡，是否采用由负责人另行核收。

## 单段补听与回程恢复（2026-12-12）

从仓库根运行 `python3 -IB deployment/workspace-prompts/review-prompt-source.py check`，分别核两岗共用指令、主岗附加听核段、各自模型与描述及三个工作流。该工具的 `render` 仅接受工作流 ID。维护岗位时从各岗原文核差异，保留各自职责。

DSH 原岗在 [岗位指令](audio-review-instructions.md) 直接取得只读入口，无需挂载制作权限。将该段附在原有指令后，核已有指令、运行时和挂载未变。脚本位于原 Win 集成目录，版本 db115b613ac0e68a817558e4f757326a21b2bc7f76c775655df69f87a5d50d54。缺邻句时用 `--single-only --clip 目标文件名 摘要`。已做单听后不得为补接话而重复单听。回退先核无在途，移除新增指令并恢复 backups/review_listen.7ad7a321.py，不动历史附件。

原生具名回复自动触发负责人。审核岗当轮核触发与回件，遗漏时只补引用。Run 已退出的情形，由统筹在原卡核版、核原授权与跨线程在途后执行下列只读检查。只在 missing 且无后续采用、替代审查或其他交接时用同一参数加 `--recover` 补一次定向核收。命令只发送核收请求，稳定键按 Issue 和审核回件生成。返回未知时查原帖，不换键重发。read_back 核实际结果，reconcile 查后续来源，hold 不投递。这里没有后台轮询。

    python3 -IB deployment/dsh-ops/review_return.py 原卡UUID 审核回件UUID 现任负责人AgentUUID

[122 审核回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a267f3-761d-7056-af78-e9e5ede39c0f) 的 8.88 秒单段盲听转写覆盖 20 字，模型未回声音判断。[负责人原生核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a267f6-e29d-79d4-8849-98d719149120) 为 pending。旧回件检查为 reconcile，新回件为 read_back，均不补发。真人覆盖、邻句、声线对照、采用分别核证。

### 原指定 OMP 回件与补交

[123 的 P005 fresh1 执行](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26823-8638-79c5-883f-237b6b4d4b29) 只领用一次，原窗已归还。按 10 ms RMS 184 复算 341280 有效帧，按冻结稿 39 字估算为参考速度的 63.8971%。[原指定 OMP 独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a2682f-65b6-79b0-be59-ae5a03c0f403) 提交了六件模型回包和 not_met。技术项通过，速度未达标，转写、声线和接话仍待证。

OMP 在原审核 Run 中没有具名交还。此次由统筹核原件并用检查所得稳定 UUID 经 Backend 定向[补一次核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26830-9391-75b9-9482-557195f817c8)。原生回复与 CLI 补办不能并发使用。补办后检查应识别补帖触发的负责人 Run。read_back 仅表明能查到 Run，仍需核负责人实际结果。新增 [OMP 回程说明](audio-return-instructions.md) 仅用于凡人音频，生效前的补办不计作新指令自动回程。

review_return.py 核 OMP 时要求项目主责原生点名、审核 Run 的触发帖、同一制作 Run 的 execution 与同父交接、执行评论引用、登记号、版本、单元和音频范围一致。执行帖可使用执行前修订，审核帖须沿登记器读取的执行后修订核收。缺原件时停下核账。跨线程和历史新旧回件先看全卡，不按单个 missing 直接认定无人办理。

### 2026-12-12 按完整片段补接话和同角比较

Win 旧版 db115b61 与仓库基线逐字节相符，原岗空闲时用 File.Replace 切入 420c3bb3a448bb1021d87e1c5cd6c18e7c4c86bfccc55cab975afdf075ec62e6，保留 backups/review_listen.db115b61.py。已从现役路径核 Python 3.11.15、两种命令、岗位指令及原运行时。回退先对账正在听核的原号、进程与已交证据，空闲后还原备份及原岗位指令的对应段，保留输出目录。

[122 补件](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a268cd-30f9-7adc-8326-cbde00de8425) 的三件直连 31.409667 秒仍被拒绝。用原件独立预演，仅生成模型输入并复核字节。P034→P035 B、P035 B→P036 首槽分别为 19.809667、18.209667 秒，输入 WAV 摘要前缀 886d44b0、f18527d2。同角 P021 B、P023 各与目标直连为 11.789417、13.729667 秒，前缀 0ca8a9a3、f47acc51。重复素材不能累计为新增覆盖。实审沿[唯一补听交接](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a2693a-ec45-7acc-b818-c2aac3bc23ff)核查，预演不计作听核。

## 2026-12-17 凡人质量队长原卡复验

质量队长的 [原触发](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a28392-000a-7d2c-bf30-ccd1c7b51d69)首次运行时，生产根目录属管理员组，DSH 无法准备工具目录。使用已有 review-workspace.cjs（29339854），按 workspace、agent、issue、trigger_comment 和原目录精确匹配，在用户私有的 MulticaReview 下建立独立空目录。原配置保留，仅在质量队长对应的 stdio 启动条件调用同一匹配器。未变更生产根目录所有权、ACL、模型或全盘权限。

原触发 fresh Run 01a28399-0d6c-76eb-a6d9-2c653f35ca65 已能查原卡和岗位，实际写入独立目录并[具名回程](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a2839a-a36f-7da7-9fbc-df43121dd516)。此项只验工作目录，质量队长未直接听辨。回退前先核空闲及后续版本，原启动器和配置备份在宿主 integrations/dsh/backups/clou121-lead-01a28392。若另有变更，只移除本次单条路由和启动条件。

## 2026-12-17 通用切换验收

脚本 deee7d52、启动器 b328e203。旧精确路由与音频专用路由已退出，宿主私有备份 native-20261217190843。运行初期 work_dir 尚未回填，核当前 daemon 所属资源、实际 cwd 与 execute.cwd。原先嵌套临时根会被 Windows 沙箱拒绝，改用各 Run 独立的同级根。生产根仍属 Administrators，未改 ACL。九组隔离用例通过，包括非项目负责人、错绑、原地制作、跨项目、并发及重启。

[CLOU-173 审核中](http://10.207.56.3:3000/cloud-work/issues/CLOU-173#comment-01a283bc-9dca-7458-a8ce-9adedd16103e) Run 01a283bb-1c3b-713a-aacb-4fe91f3589a4 与[进行中](http://10.207.56.3:3000/cloud-work/issues/CLOU-173#comment-01a283be-63ef-747e-bbd7-59df92200ce4) Run 01a283bd-af69-7a6f-b7c3-e7fadd08367d 均核实不同工作根、独立 TEMP/TMP、两处随机文件写读与清理、原卡回程。后者读回原卡，向 /tmp 重定向被拒。仅测试文件已清理，不保证 DSH 的非空缓存被删除。不同项目及普通生产写入未做实机操作。
