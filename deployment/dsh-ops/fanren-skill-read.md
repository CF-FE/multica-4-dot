# Win DSH 从 GitHub 读取凡人 Skill

适用 cloud-work 的音频制作、产物处理、Win 质量审查员与隔离质量审核员。工作区 MCP `fanren-repo`（`69d1f366-dcb7-4c67-86c3-2f7ec333e542`）仅分配这四岗，使用 stdio，按 Run 启动。保留 DSH 的仓库 MCP 规则，不要求岗位使用 Git、SSH、HTTP 或共享 Skill。

## 岗位调用

1. 用 `read_fanren_skill`，唯一参数 `skill` 取 `fanren-script`、`fanren-audio`、`fanren-visual`、`fanren-subtitle` 或 `fanren-assembly`。核返回的 `commit` 与原卡定版一致。读本次 `directory` 下的 `SKILL.md`，按本岗取用。
2. 以返回的 `python_executable` 运行本包脚本。PowerShell 中先设 `[Console]::OutputEncoding=[System.Text.Encoding]::UTF8`，仅验证时用 `-X utf8 -B <脚本> --help`，不传生产输入。工作区不同 Run 的副本不通用。人在原卡核实际产物与授权，工具不调用生产。
3. 原件校验失败先核版本、缓存与本次临时目录，禁止改摘要、转换换行、覆盖旧副本或把旧目录当新件。临时副本位于工作树的 `fanren-input-<Run 后缀>`，Git 忽略整个临时目录。

## 宿主维护

源码见 [fanren_skill_read.py](fanren_skill_read.py)。安装目录为 win-work 的 `%USERPROFILE%\.multica\integrations\fanren-skill-read`。MCP 命令采用本机 Python 3.11.15 绝对路径，参数 `-I -B -S` 和安装目录中的脚本绝对路径。不要固定 cwd，使用 Daemon 传入的任务工作树。业务脚本使用同目录下的独立 venv，Pillow 13.0.0、fontTools 4.69.1。未修改系统、DSH 或录音解释器。

目前固定 [d83d4c4](https://github.com/CF-FE/fanren-work/commit/d83d4c4606c562048fefd67328432fa61dd332a1)。换版时从可信定版提交的每个包按相对路径排序，用 `verified` 的原字节算法复算并复核五个摘要，更新 REV 与 PINS。保留旧版本和绑定供回退。仅由宿主维护人在获准换版后运行脚本的 `--prepare`，通过 GitHub SSH 只读稀疏检出并校验。缓存命中仍验摘要；缺失或已变更时岗位调用直接报错，不自动更新。GitHub 账户密钥只供宿主维护，MCP 工具无密钥、地址、分支或命令参数。

新发行先运行 `python3 -B -m unittest discover -s deployment/dsh-ops -p test_fanren_skill_read.py`，核目标机脚本与包摘要，再用新 Run 验证。回退时按原 MCP ID 恢复已核发行，或只对受影响岗位用 `multica agent mcp disable <agent-id> <server-id>` 并读回，不动其他服务、工作区资源及全局 SSH 配置。

项目台本、字幕、装配 0.2.1 与视觉、音频 0.2.2 在 Win 使用上述解释器及当前工作树继承权限的专属新目录。音频独占新目录，回执最后写入。装配用包内 pack 和 restore 核双包。不得在其他 Run 目录清理或重用残件。Mac 视觉和装配复验使用 `~/.venvs/fanren-skills/bin/python -B`，核对 Pillow 13.0.0、fontTools 4.69.1 及本机 FFmpeg、FFprobe。仅用于已获准的操作。
