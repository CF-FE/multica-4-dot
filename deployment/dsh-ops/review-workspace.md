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
