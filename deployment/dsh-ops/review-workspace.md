# Win DSH 原卡审核使用独立工作区

当项目在 Win 以 `local_directory/in_place` 运行，生产目录归管理员组所有时，DSH 的 `workspace-write` 预检可能在第一个文件工具调用前退出。Windows 适配器会核目录 owner 和 `WRITE_OWNER`，并为受限工具进程配置该工作区。给生产根补这些权限会把 ACL 影响带到生产目录。核对原 Run 的 DSH 工具结果和 Daemon 的 `workdir` 日志后，可给具体审核回程使用独立目录。

## 部署

在 Win 宿主管理入口保留现行 DSH 启动器的备份和摘要。使用已部署的 Node，在现行启动器旁放置 `review-workspace.cjs`。在宿主用户的私有区域准备一层审核目录，由实际启动 DSH 的普通 Windows 身份所有，并让该身份满足 DSH 的目录准备权限。审核目录不放生产配置，业务附件由审核岗使用原 Run 的凭据从原卡读取。

脚本从同目录的 `review-workspace.json` 读取路由。原单条 JSON 对象继续有效，也可用 `{"routes":[...]}` 保留旧路由并加入项目路由。保留原启动器内配置的 profile、钩子和模型。仅在匹配的工作区、Agent 和 `--profile multica --stdio` 启动时分支，通过已部署 Node 调用脚本，参数为原固定 DSH `.cmd` 路径。其他模式沿原启动器办理。

- **保留现有指定回程。** 原配置包含 `workspace_id`、`agent_id`、`issue_id`、`trigger_comment_id`、`from`、`review_root` 和 `to`。精确匹配的旧路由优先。
- **凡人音频项目。** 增加一条 `kind: "fanren_audio_review"` 路由，配置 `workspace_id`、`project_id`、具名审核岗 `agent_id`、工作区目录 `from` 和专用审核父目录 `review_root`。首次发布创建用户自有的审核父目录，后续按原 Issue UUID 和登记 UUID 派生各版子目录。连续同版复核使用同一目录，新登记自动隔离。宿主只在项目、审核岗或目录变更时调整这一绑定。

音频路由使用本 Run 注入的身份走原生 CLI。先从该审核岗的 Run 记录找到同一个在途任务，再读原 Issue、所属项目和原触发线程。项目现任负责人须从原执行 Run 发出具名审核请求。该触发与不可变的同版执行回执须在同一源 Run，沿同一线程连到原采用、原准备和该执行的 WAV 摘要。事前准备须指定本岗独审。缺失、冲突、越权或非音频任务沿原启动目录处理。复核端仍须实际下载 WAV 和校验摘要。目录不能指向生产目录或跳出审核根，路由不会调度生产、出具执行票或授予访问权。

以下是现行启动器中 `call` 段的接入形式。用已核实标识和宿主路径替换括号内值，原启动器前面的钩子环境配置也保留。

```bat
if /I "%MULTICA_WORKSPACE_ID%"=="<工作区UUID>" if /I "%MULTICA_AGENT_ID%"=="<审核岗位UUID>" if /I "%~1 %~2 %~3"=="--profile multica --stdio" goto isolated_review
call "<原DSH.cmd绝对路径>" %*
exit /b %errorlevel%
:isolated_review
"<已安装Node.exe绝对路径>" "%~dp0review-workspace.cjs" "<原DSH.cmd绝对路径>"
exit /b %errorlevel%
```

路由只调整新审核会话的工作目录，保留模型和任务身份。原生 Run 查询失败或不匹配时沿原目录启动。Multica 的运行记录仍可能显示它向宿主选择的项目目录，可从该 Run 的真实工具调用确认实际审核目录。宿主路由配置留在原部署处。

原审核未开始或确定没有写入回执时，可以沿同一触发和同一审核员复跑。先核在途、已有回件和待执行队列，避免重复复核。项目路由按原登记选择目录，复跑无需调整配置。旧精确路由仍按既有触发和目录办理。

## 核收与回退

用原审核 Agent 的原触发评论启动一次 fresh Run。核实际工具传参仍为 `workspace-write`，从原卡读实际附件并计算 SHA-256，按原标准留下具名结论及覆盖范围。独立核对原 Run、原产物和回评。验证同项目连续三版、旧路由、错项目、错身份、错原件及目录边界的测试用 `node --test deployment/dsh-ops/review-workspace.test.cjs`。宿主端比对改前改后的生产根 ACL。

确需停用时，先核原审核 Run 已结束，再用改前备份复原路由脚本和原 JSON 并核摘要。启动器若未改动，保持原样。审核目录与已发回执仍由原任务核收。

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
