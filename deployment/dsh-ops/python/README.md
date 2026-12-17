# win-work DSH 的 Python 临时目录

## 适用范围

CLOU-171。Windows 上 [CPython 3.11 的 mkdir](https://docs.python.org/3.11/library/os.html#os.mkdir) 特别处理 0700。实测 3.11.15 的 tempfile.mkdtemp 使用该模式，生成的受保护 DACL 不继承父目录的 DSH 写权限。DSH 0.3.0-rc.2 以[受限令牌](https://learn.microsoft.com/en-us/windows/win32/secauthz/restricted-tokens)运行工具，常见现象是创建目录成功，随后子目录创建或退出清理报 WinError 5。控制台 Write-Progress 和找不到 py 另查。

保留 DSH 原生沙箱、原包、测试断言和标准库随机命名、重试、清理。专用 venv 的 sitecustomize 仅在 DSH 受限令牌下为 tempfile 模块提供目录创建适配。普通进程、只读令牌及其他解释器沿用原行为。对父目录上唯一匹配当前令牌的原生可继承写入项，按 DSH 的 GRANT_MASK 和防删除规则，在创建新目录时一次写入受保护的私有 DACL。限当前用户、系统、管理员和这一个写入标识。不会继承共享父目录的其他读取者，不修改既有目录权限。未知权限布局沿用原生 0700，不放宽访问。直接调用 os.mkdir、指定其他 venv、关闭 site 的 -S 或自带 Python 的工具不在范围内。

## 部署与回退

在受管宿主的 admin 账号、两条 DSH 启动入口均空闲时办理。仅首次安装到全新目录。先核对桌面与 SSH 的 DSH 版本、ACL 包实现和当前两份 cmd 内容。记录审核过的原 SHA-256 为 $multicaHash、$sshHash，勿自动接受现场漂移。把本目录的 dsh_tempfile.py、probe.py、check.cjs、activate.ps1 复制到下述 $dir 并逐件比对仓库 SHA-256。以下步骤中的复制在创建 venv 后进行。

```powershell
$root = "$env:USERPROFILE\.multica\integrations\dsh"
$dir = "$root\python-tempfile-v1"
$base = "$env:APPDATA\uv\python\cpython-3.11.15-windows-x86_64-none\python.exe"
if (Test-Path $dir) { throw 'Use a new reviewed release directory' }
& $base -IB -m venv --without-pip $dir
if ($LASTEXITCODE) { throw 'venv creation failed' }
uv --no-config pip install --python "$dir\Scripts\python.exe" --only-binary :all: --index-url https://pypi.org/simple pywin32==311
if ($LASTEXITCODE) { throw 'dependency installation failed' }
# 此时复制并核对上述四个文件
Copy-Item "$dir\dsh_tempfile.py" "$dir\Lib\site-packages\sitecustomize.py"
& "$dir\activate.ps1" -MulticaHash $multicaHash -SshHash $sshHash
```

激活前用既有 Node、原生 AclSandbox 和独立临时树核 workspace-write、私有临时区、工作区外拒写和 read-only 拒写。检查通过后，逐个备份并原子替换 Multica 和 SSH 的启动器。只对新启动的进程树提供 MULTICA_DSH_PYTHON；未激活 venv 或 Conda 时将专用 Scripts 前置到该进程的 PATH。项目有专用环境时优先遵循项目约定。无需改系统 PATH、Daemon 或业务环境。升级 DSH、Python 或 pywin32 时，重新核对 tempfile._os、ACL 标识和掩码、沙箱反向测试及原岗新会话。

按[原岗探针](../../../skills/multica-backend/references/access.md#win-work-dsh-临时目录)验收新 Run，记录实际解释器、调用模式与结果。已知原包需直接运行未改动驱动，不使用 review171.py。回退前核空闲与当前启动器摘要，若无后续变更，从激活打印的私有备份目录将同名文件分别还原到 $root\dsh-multica-workspace.cmd 和 $env:USERPROFILE\.multica\bin\dsh-ssh.cmd，复核原摘要并在新进程验证。保留旧环境供核查。

## 2026-12-17 部署回执

[14e8687](https://github.com/CF-FE/multica-4-dot/commit/14e8687) 部署在 win-work 的 python-tempfile-v1。两份启动器的原件位于 DSH 集成目录下的 `backups/tempfile-85ad251390504d9e812d21e0e1a10105`。切换后 Multica 启动器 SHA-256 为 `6e47d24eeb221f503703944e20a0416e1e54b8212059bc332f3f034d47f054c6`，SSH 启动器为 `62203ace919328acc053b59b3a2a070de904a4cdd1d78c4f1c1c02cfad15dc1b`。两个入口均读回 DSH 0.3.0-rc.2。SSH 发行的 AclSandbox 直测通过嵌套临时目录、工作区外拒写及只读模式拒写，未另发 SSH 模型任务。宿主普通进程未启用适配。

cloud-work 原 ID 发布 multica-backend 0.16.6（修订 43）和 workspace-coordination 1.28.1（修订 69），所有文件读回一致，19 位 Agent 挂载保持不变。原审核岗实读两份新版条款。

- [普通 DSH](http://10.207.56.3:3000/cloud-work/issues/CLOU-171#comment-01a2829f-1f7b-709f-9632-47b6cd48d344) Run `01a2829e-515f-751b-a886-b7bf358b33c2`、[原审核岗](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282a1-bf98-79c3-83fe-023bba41d57f) Run `01a2829d-fe96-7090-ad5a-2ee46b629d65` 均 completed。两岗 PATH、MULTICA_DSH_PYTHON 和 sys.executable 一致，工作区和默认临时区探针退出 0。
- 原岗直接用未修改的 r2 原驱动运行 17＋10＋23 项，50 项通过，零跳过，输入摘要不变，临时副本已清理。旧的 review171.py 仅作历史证据。[CLOU-171 现场回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-171#comment-01a282a2-375c-7ef8-8004-bd9fbde2eb48)。不改变真实发布授权。
