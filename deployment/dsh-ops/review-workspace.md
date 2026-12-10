# Win DSH 原卡审核使用独立工作区

当项目在 Win 以 `local_directory/in_place` 运行，生产目录归管理员组所有时，DSH 的 `workspace-write` 预检可能在第一个文件工具调用前退出。Windows 适配器会核目录 owner 和 `WRITE_OWNER`，并为受限工具进程配置该工作区。给生产根补这些权限会把 ACL 影响带到生产目录。核对原 Run 的 DSH 工具结果和 Daemon 的 `workdir` 日志后，可给具体审核回程使用独立目录。

## 部署

在 Win 宿主管理入口保留现行 DSH 启动器的备份和摘要。使用已部署的 Node，在现行启动器旁放置 `review-workspace.cjs`。在宿主用户的私有区域准备一层审核目录，由实际启动 DSH 的普通 Windows 身份所有，并让该身份满足 DSH 的目录准备权限。审核目录不放生产配置，业务附件由审核岗使用原 Run 的凭据从原卡读取。

在脚本旁写入 `review-workspace.json`，填入已核实的 `workspace_id`、`agent_id`、`issue_id`、`trigger_comment_id`，原项目运行目录 `from`、独立审核父目录 `review_root` 和其下具体目录 `to`。入口校验实际活动 Run 及原触发评论，按真实路径拒绝指回生产目录或跨出审核根的路径。保留原启动器内配置的 profile、钩子和模型。仅在匹配的工作区、Agent 和 `--profile multica --stdio` 启动时分支，通过已部署 Node 调用脚本，参数为原固定 DSH `.cmd` 路径。其他模式沿原启动器办理。使用原发布方式更新启动器并复验 `--version`。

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

同一审核回程只要沿用原触发评论，新的合法 Run 会读同一绑定。切换同岗位的下一项审核时，先对账旧附件和回件并确认没有在途 Run，再更新 `review-workspace.json` 的原卡、触发评论及目的路径，然后沿新回程验本人取件。原卡对同版原件补作一项检查时，可以核过摘要后继续使用其独立目录。另一个案例或候选版本使用新目录。已结束的旧目录留作证据。当前一个配置文件登记一个回程，其他任务沿现行项目目录办理。

## 核收与回退

用原审核 Agent 的原触发评论启动一次 fresh Run。核实际工具传参仍为 `workspace-write`，从原卡读实际附件并计算 SHA-256，按原标准留下具名结论及覆盖范围。独立核对原 Run、原产物和回评。验证目录边界的正反例用 `node --test deployment/dsh-ops/review-workspace.test.cjs`。宿主端比对改前改后的生产根 ACL，随后按卡上原业务许可接续。

确需停用时，先核原审核 Run 已结束，再用改前备份复原启动器及摘要，验证原命令能启动。审核目录与已发回执留给原任务核收。
