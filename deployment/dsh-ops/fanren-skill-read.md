# Win DSH 从 GitHub 读取凡人 Skill

适用 cloud-work 的音频制作、产物处理、Win 质量审查员与隔离质量审核员。工作区 MCP `fanren-repo`（`69d1f366-dcb7-4c67-86c3-2f7ec333e542`）仅分配这四岗，使用 stdio，按 Run 启动。保留 DSH 的仓库 MCP 规则，不要求岗位使用 Git、SSH、HTTP 或共享 Skill。

凡人项目的音频工具和 `fanren-audio` 长期配给 Win 音频制作岗。原卡指定受管安装版时，直接使用[本机已核版本](../fanren-audio/host416.md)，制作入口仅本岗本人调用。质量岗使用同版验收入口。按件核定原料、版本、交付与专项授权，停用临时考核身份不删除岗位工具。以下取包流程仅用于原卡指定仓库取包的情况。

## 岗位调用

1. 用 `read_fanren_skill`，唯一参数 `skill` 取 `fanren-script`、`fanren-audio`、`fanren-visual`、`fanren-subtitle` 或 `fanren-assembly`。核返回的 `commit` 与原卡定版一致。读本次 `directory` 下的 `SKILL.md`，按本岗取用。
2. 以返回的 `python_executable` 运行本包脚本。PowerShell 当前进程先设 `[Console]::OutputEncoding=[System.Text.Encoding]::UTF8` 和 `$env:PYTHONUTF8='1'`，让测试派生的 Python 同样使用 UTF-8。用 `-X utf8 -B` 启动。只测入口时用 `--help`，实作复验要另核同版模拟原件、回执和退出码。工作区不同 Run 的副本不通用。人在原卡核实际产物与授权，工具不调用生产。
3. 所有岗位统一使用当前 Run 根下的 `fanren-skills/<包名>-<提交前12位>/`，以返回的 directory 为准。Multica 0.17.1 的[队长任务跳过本地资源](https://github.com/multica-ai/multica/blob/bfdc2dcd86e9fbc7831f6d7e42c570aa1a876f5b/server/internal/daemon/local_directory.go#L122)，宿主根为 workdir，制作岗的项目工作树为 worktree。保留平台根和原有隔离边界，专用 MulticaReview 仍只接受 worktree。遇到目录冲突、原件校验失败，先核版本、缓存和本次路径，不改名、不覆盖、不借用旧 Run。存量副本交平台回收。

队长续办同一张卡时，平台可复用首次创建的 workdir。目录后缀不等于本次 Run ID 时，只对已绑定的质量组长核验原目录所有者、工作区、受管环境和当前任务上下文的同卡同岗标记。标记缺失、重定向或冲突即拒绝。只复验原提交 Skill 字节，业务交件另按本次原卡取证。原生 worktree 不走该例外。

## 宿主维护

源码见 [fanren_skill_read.py](fanren_skill_read.py)。安装目录为 win-work 的 `%USERPROFILE%\.multica\integrations\fanren-skill-read`。MCP 命令采用本机 Python 3.11.15 绝对路径，参数 `-I -B -S` 和安装目录中的脚本绝对路径。不要固定 cwd，使用 Daemon 传入的任务工作树。业务脚本使用同目录下的独立 venv，Pillow 13.0.0、fontTools 4.69.1。未修改系统、DSH 或录音解释器。

2026-12-26，Win 配音岗仅在读取 `fanren-audio` 时固定 [0.3.0，7d5f6673](https://github.com/CF-FE/fanren-work/commit/7d5f6673d634e8d82daa81ae99241e018f2d3805)，取包器按原生 `MULTICA_AGENT_ID` 选择 `AUDIO_REV` 和 `AUDIO_PIN`。新缓存缺失或摘要不符时拒绝交件。实际 Run 必须核返回的 commit，身份未传入时不能拿默认版替代。该版的正式和 QA 调用端均未启用。Win 维护侧核五件摘要、帮助入口及 25 项合成测试通过。回退用同目录 `previous-fe2da1de-into-7d5f6673.py`（SHA-256 前缀 `aa844c1c`）及原缓存，保留在途和历史。

其他包和其他岗位仍固定 [fe2da1d](https://github.com/CF-FE/fanren-work/commit/fe2da1de9a5ab4b22db0bfa9ddd0cedd8d154eea)。换版时从可信定版提交的每个包按相对路径排序，用 `verified` 的原字节算法复算并复核五个摘要，更新 REV 与 PINS。保留旧版本和绑定供回退。仅由宿主维护人在获准换版后运行脚本的 `--prepare`，通过 GitHub SSH 只读稀疏检出并校验。缓存命中仍验摘要；缺失或已变更时岗位调用直接报错，不自动更新。GitHub 账户密钥只供宿主维护，MCP 工具无密钥、地址、分支或命令参数。

新发行先运行 `python3 -B -m unittest discover -s deployment/dsh-ops -p test_fanren_skill_read.py`，核目标机脚本与包摘要，再用新 Run 验证。回退时按原 MCP ID 恢复已核发行，或只对受影响岗位用 `multica agent mcp disable <agent-id> <server-id>` 并读回，不动其他服务、工作区资源及全局 SSH 配置。

项目字幕 0.2.2，台本、视觉、装配 0.2.3，音频 0.2.4（配音岗 0.3.0）在 Win 使用上述解释器及当前工作树继承权限的专属新目录。音频独占新目录，回执最后写入。装配用包内 pack 和 restore 核双包。不得在其他 Run 目录清理或重用残件。Mac 视觉和装配复验使用 `~/.venvs/fanren-skills/bin/python -B`，核对 Pillow 13.0.0、fontTools 4.69.1 及本机 FFmpeg、FFprobe。仅用于已获准的操作。
