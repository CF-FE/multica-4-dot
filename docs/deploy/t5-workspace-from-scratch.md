# T5.6 从零部署与工作区首单验收

本手册面向一套新的 Multica 实例、一个工作区、一台 Linux 协作主机和云端 Dot。先按 [ADR-009 主手册](adr-009-from-scratch.md) 第 1–3 步部署 Multica、CLI、Agent 和协作 Skill。只要原卡接续时，完成主手册即可。需要跨端请示、自动跟踪签收和原信箱回报时，继续本分册。

**先让两端能读，再启动空策略 Worker，最后才交写权。** 首次上线成功要能从新项目的原卡追到审批、唯一投递、负责人 Run、静默签收、信箱 v1 和下一轮零重复。空轮正常只能证明进程和读取通路。已有工作区升级请先读[迁移与回退](#8-迁移与回退)，切勿运行空库初始化。

**现网维护。** 2026-12-23 起协作主机为 jp-vps。Vultr 保留公网入口和转发。先读 [T5 切换与回退](../../deployment/t5-handoff/README.md#2026-12-23-宿主切换)及[异机恢复](../../deployment/jp-backup/README.md)。旧授权仅盘点，不以试点配置重建现网身份。

## 1. 准备环境和版本

| 位置 | 安装内容及数据 |
|---|---|
| Multica 与执行宿主 | Multica v0.14.2 基线、原生工作区、项目、现任负责人 Agent、在线 Daemon。原卡和 Run 是执行依据 |
| 协作主机 | Decision Service、Multica Backend、Task Mailbox、T5 Worker 同机。前三者分别监听回环 8768、8770、8766。Worker 通过原服务身份读本地账，双方共享同一个路由锁。不可只把 Worker 拷到另一台 VPS |
| 云端 Dot | G8 专用审批连接、原信箱和 Backend 连接、工作与休息两条巡查。G8 逐笔亲见核证、协调例外。Worker 登录与云端连接分别管理 |
| 数据 | Multica 自己的 PostgreSQL 保留。信箱核心 jobs、events、results 使用本机持久 SQLite。平台观测 PostgreSQL 可选。审批、网关、Worker 各持独立账本 |

在有三仓读取权限的构建机准备 Git、Bash、uv、Python 3.11+。目标主机用支持 systemd-creds、LoadCredential 和 BindReadOnlyPaths 的 systemd，安装 Python 与 venv、jq、ACL 工具、GNU coreutils、curl、反向代理及有效 TLS。现有信箱依赖锁在 Linux x86_64、Python 3.14.4 生成，跨平台先在同型隔离机验证。校时并核主机到原生 API、两条 HTTPS MCP 和 GitHub OAuth 的连通性。不要复制原环境的数据库、令牌、UID、回执或切换游标。

以下从新目录检出一组三仓源码快照，保留本手册与 [t5 模板目录](t5/) 在另一位置。提交用于复现，不是启动白名单。已取得对应版本可直接复用。示例后续主机命令在受控 root Bash 中执行，构建和经办命令用各自普通身份。

```bash
set -euo pipefail
git clone https://github.com/CF-FE/multica-4-dot.git
git clone https://github.com/CF-FE/decision-service.git
git clone https://github.com/CF-FE/task-mailbox-mcp.git
git -C multica-4-dot checkout --detach 83aab7523b3db089486befad56d179f4c43b3f9b
git -C decision-service checkout --detach 0072d291efc54c7b83d0d22590cdda7f9b0845ec
git -C task-mailbox-mcp checkout --detach ccc1407e7c02d2d515092d97ff2227c28b719b4b
mkdir build
bash multica-4-dot/deployment/multica-backend/build-release.sh "$PWD/build/backend"
sh decision-service/deploy/build-release.sh "$PWD/build/decision"
# Backend 首装手册第 3 屏需要此工具，当前构建脚本没有将其装入发行包。
cp multica-4-dot/scripts/enroll_multica_pat.py build/backend/
cmp multica-4-dot/scripts/enroll_multica_pat.py build/backend/enroll_multica_pat.py
```

将构建产物、复核过的三仓源码及本手册模板安全传到目标主机。示例目录为 `/srv/t5-src/{build,multica-4-dot,decision-service,task-mailbox-mcp,templates}`，templates 内放三份 example.json。校验来源、提交、传输前后摘要和构建清单，部署主机使用 root 控制的只读源码副本。Git 忽略的 docs/v2 演练资料不参与安装。

## 2. 安装三个基础服务

统一 HTTPS 根域示例为 `https://mcp.example.org`。各服务分别配置 GitHub OAuth App、独立长期签名材料和回调 `<服务基址>/auth/callback`。按三个仓库的 Caddy 示例将路径前缀及对应的 well-known 元数据置于兜底代理之前，保留 OAuth、MCP 和流式响应。用实际域名替换示例，勿在命令行或日志放明文密钥。

### 2.1 Backend 与 Task Mailbox

1. 按 [Backend 首次部署](../../deployment/multica-backend/README.md#首次部署) 第 2–5 屏，用 build/backend 安装到 `/opt/multica-backend/current`，并开启该服务开机启动。核对随包补入的 PAT 工具与同提交源码一致，它不在原 SHA256SUMS 中。仅按需启用该手册的可选信箱项目归属 socket，T5 专用 OAuth 无需此 socket。设置 `/multica-backend`、实际回调及独立 PAT。在 `MULTICA_MCP_ALLOWED_REDIRECT_URIS` 中同时登记云端应用回调与 Worker 的精确回调 `http://127.0.0.1:18472/callback`。Worker 使用的授权主体需有 read、write，实例 enabled_writes 需包含 reply_issue_thread。原生 PAT 的用户 UUID 要与 expected_user_id 和下文 Readers.author 一致。新工作区不为 T5 批量填 audit_thread_projects。
2. 本版多处固定使用逻辑实例键 `tencent`，它可以指向本地自建 Multica 的真实 origin。该 OAuth 主体的 list_instances 必须恰好返回该键和一个目标工作区。多实例或多工作区需要先适配并复验身份约束。不要通过关闭校验迁移。
3. 按 [信箱安装手册](https://github.com/CF-FE/task-mailbox-mcp/blob/ccc1407e7c02d2d515092d97ff2227c28b719b4b/docs/deployment.md) 准备 `/mailbox`。该快照的 prepare-host.sh 未复制 server.py 还会导入的两个模块，纯 SQLite 安装也要补齐。以下只用于新主机。

```bash
set -euo pipefail
SRC=/srv/t5-src
cd "$SRC/task-mailbox-mcp"
bash deployment/prepare-host.sh
install -D -m 0644 service_reader.py /opt/task-mailbox/service_reader.py
install -D -m 0644 platform_service/__init__.py /opt/task-mailbox/platform_service/__init__.py
cd /opt/task-mailbox
.venv/bin/python -B -c 'import server, service_reader, platform_service, t5_routing'
.venv/bin/python -B configure-private.py
```

在 /etc/task-mailbox/service.env 核对允许的 GitHub **登录名**、FASTMCP_HOME、独立签名密钥和 `TASK_MAILBOX_DATA_DIR=/var/lib/task-mailbox`，设置 `TASK_MAILBOX_STORAGE_ENGINE=sqlite`。新库不要设置旧库的 TASK_MAILBOX_SQLITE_MIN_CURSOR，也不注入平台数据库参数。数据库落在 DATA_DIR/mailbox.sqlite3。不要把 OAuth 状态放到临时盘。启动 `systemctl enable --now task-mailbox.service`，核原连接 whoami 与 list_events。后续路由变量等第 5 步再加。

### 2.2 Decision Service 与原生读取身份

从 [Decision Service 部署资料](https://github.com/CF-FE/decision-service/blob/0072d291efc54c7b83d0d22590cdda7f9b0845ec/docs/v2/deployment-runbook.md) 复用服务结构。这里给出仅接 T5 的新机流程。既有模型、Hindsight 或其他审批配置不要覆盖。

```bash
set -euo pipefail
umask 022
SRC=/srv/t5-src
id decision-service >/dev/null 2>&1 || useradd --system --user-group --home-dir /var/lib/decision-service --shell /usr/sbin/nologin decision-service
D=/opt/decision-service/releases/0072d29
test ! -e /opt/decision-service/current && test ! -L /opt/decision-service/current || exit 1
test ! -e "$D"
install -d -m 0755 "$D"
python3 -m venv "$D/.venv"
"$D/.venv/bin/python" -m pip install --require-hashes -r "$SRC/build/decision/requirements.lock.txt"
"$D/.venv/bin/python" -m pip install --no-deps "$SRC"/build/decision/*.whl
"$D/.venv/bin/python" -m pip check
ln -s "$D" /opt/decision-service/current
install -d -m 0700 /etc/decision-service
test ! -e /etc/decision-service/config.json
test ! -e /etc/systemd/system/decision-service.service
install -d -o root -g decision-service -m 0750 /var/lib/t5-relay-policy
test ! -e /var/lib/t5-relay-policy/policy.json
( set -C; printf '%s\n' '{"projects":{},"workspaces":{},"workspace_relays":{}}' > /var/lib/t5-relay-policy/policy.json )
chown root:decision-service /var/lib/t5-relay-policy/policy.json
chmod 0640 /var/lib/t5-relay-policy/policy.json
install -m 0600 "$SRC/templates/decision.example.json" /etc/decision-service/config.json
install -m 0644 "$SRC/build/decision/decision-service.service" /etc/systemd/system/
```

在私密终端填 [decision.example.json](t5/decision.example.json)。所有 REPLACE 值和示例域名都要替换。服务启动时从 systemd 凭据补入 GitHub App 的 ID、secret 和签名密钥。下表中的私密文件均置于 /etc/decision-service，root 持有、0600，勿把填好的文件放入仓库。

| 项目 | 准备与核验 |
|---|---|
| 服务登录 | 按 unit 准备 github-client-id.key、github-client-secret.key、oauth-signing.key。签名值用独立随机材料，至少 43 个字符。Decision 的 principals 键用小写 `github:登录名`，Backend 用 `github:数字ID`。普通客户端回调和 G8 专用 HTTPS 回调分别填完整 URI |
| 普通调用与经办 | 为两项 caller 分别生成不同的 `mds_` 加 32 字节随机十六进制串。普通 OAuth 只映射 dot-basic。项目现任 Agent 单独使用 `multica-agent-<Agent UUID>`，同一 scope 只注册一份程序身份。新增项目复用现任身份，换到新 Agent 时须先有该岗位的独立身份 |
| G8 亲见核证 | 新建私有客户端 ID 为 `decision-private-` 加 32–100 位 URL 安全随机后缀。g8-secret 用独立 43–200 位 URL 安全随机串。启用 t5_workspace_only，不混填静态项目授权。密钥只交该受管连接，核证 scope 与普通 OAuth 和程序身份分离 |
| 原生 PAT | approval-multica-project-read 为专用 Multica 读取凭据，按 /api/me 核用户。需能读项目及成员、现任 Agent、原卡、完整线程和 Run。使用实际工作区授权范围。不要把 Backend、Worker 和 G8 的令牌当作经办令牌 |

在新安装的 unit 的 `[Service]` 下加入下列两行。纯 T5 安装若不启用模型和记忆，同时从该 unit 移除 openai-api-key、hindsight-api-key 两个 LoadCredential 和对应的两个 Environment 文件引用，避免 systemd 因缺文件拒绝启动。若启用则按原 unit 配齐。

```ini
LoadCredential=approval-multica-project-read:/etc/decision-service/approval-multica-project-read
LoadCredential=g8-secret:/etc/decision-service/g8-secret
```

执行 `systemctl daemon-reload` 和 `systemctl enable --now decision-service.service`。验证 `curl -fsS http://127.0.0.1:8768/health`，再从外部检查三条 HTTPS 基址的 /mcp、OAuth 元数据与登录。只把实际读回身份、工作区、服务名和只读工具结果记作连通成功。云端 Dot 分别接入三种服务，Decision 使用 G8 专用连接。此时策略为空，尚无工作区写权。

## 3. 空机初始化及 Worker 制品

**仅空白主机。** 先检查服务、旧数据和挂载点。下列命令遇已有状态即停止，禁止清目录后重跑。两端必须能读同一 routing.lock、bindings 和短时授权文件，只有 root 能写。目录 ACL 要允许读取目录清单。原锁文件不可替换。

原宿主仍保存 v2 切换资料时，沿[历史迁移步骤](../../deployment/t5-handoff/README.md#t55-切换与回退)复核并转换，保留原私账和游标。

```bash
set -euo pipefail
umask 077
for dir in /var/lib/t5-{handoff,oauth,routing} /opt/t5-handoff/current; do
  if [[ -e "$dir" || -L "$dir" ]]; then echo "已有状态，停止初始化 $dir"; exit 1; fi
done
install -d -o root -g root -m 0700 /var/lib/t5-{handoff,oauth,routing} /var/lib/t5-routing/bindings
setfacl -m u:multica-backend:rx,u:task-mailbox:rx /var/lib/t5-routing{,/bindings}
install -o root -g root -m 0644 /dev/null /var/lib/t5-routing/routing.lock
printf '%s\n' '{"schema_version":3,"projects":{},"history":{},"pilots":{},"workspaces":{},"delegations":{}}' > /var/lib/t5-handoff/cutovers.json
install -d -m 0755 /opt/t5-handoff /opt/t5-handoff/releases
```

以下只修改新发行目录。先在本机设置并导出下表变量，值从目标环境读回。不要把生产值写进通用模板。

| 变量 | 取值 |
|---|---|
| WS_ID、APPROVER_ID、AUTHOR_ID | 依次为 Multica 工作区、实际批准人、Backend PAT 对应的原生用户 UUID |
| GH_ID | Worker OAuth 所用 GitHub 数字用户 ID，应等于信箱 whoami.subject。由此构造 Backend principal |
| MCP_ORIGIN | 两服务相同的 HTTPS 根域，例如 https://mcp.example.org，不含末尾斜线或路径。独立域名需先改 oauth.origin 的服务映射并重新验证 |

```bash
set -euo pipefail
umask 022
cd /srv/t5-src/multica-4-dot
export STAGE
STAGE=$(mktemp -d /opt/t5-handoff/releases/.build.XXXXXXXX)
chmod 0755 "$STAGE"
install -d -m 0755 "$STAGE/t5_handoff"
install -m 0644 deployment/t5-handoff/{run,oauth,transport,cutover,drain}.py deployment/t5-handoff/t5-handoff-observe.{service,timer} "$STAGE/"
install -m 0644 t5_handoff/{approval_read,enrollment,gateway_read,intake,mail_read,managed,observe,projects,routing,sweep,workspace}.py "$STAGE/t5_handoff/"
DS_PY=/opt/decision-service/current/.venv/bin/python
BE_PY=/opt/multica-backend/current/.venv/bin/python
install -m 0644 "$("$DS_PY" -IB -c 'import decision_service.t5_policy as p; print(p.__file__)')" "$STAGE/t5_policy.py"
export BE_SITE
BE_SITE=$("$BE_PY" -IB -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
/usr/bin/python3 -B - <<'PY'
import os, re, uuid, pathlib
env = os.environ
stage = pathlib.Path(env["STAGE"])
run = (stage/"run.py").read_text()
for name, key in [("workspace","WS_ID"),("approver","APPROVER_ID"),("author","AUTHOR_ID")]:
    value = str(uuid.UUID(env[key]))
    run, n = re.subn(r'^    '+name+r' = "[^"]+"$', '    '+name+' = "'+value+'"', run, flags=re.M)
    assert n == 1
gh = env["GH_ID"]
assert re.fullmatch("[1-9][0-9]{0,29}", gh) and run.count("363129") == 2
site = env["BE_SITE"]
assert re.fullmatch(r"/[A-Za-z0-9_./-]+", site) and pathlib.Path(site,"multica_backend").is_dir()
run = run.replace("363129", gh).replace("/opt/multica-backend/current/.venv/lib/python3.14/site-packages", site)
(stage/"run.py").write_text(run)
url = env["MCP_ORIGIN"]
assert re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", url) and not url.endswith(".example.org")
path = stage/"oauth.py"
source = path.read_text()
assert source.count("https://mcp.aojiang.online") == 1
path.write_text(source.replace("https://mcp.aojiang.online",url))
PY
cd "$STAGE"
/usr/bin/python3 -IB cutover.py --help >/dev/null
runuser -u decision-service -- env PYTHONPATH="$STAGE:$BE_SITE" "$DS_PY" -BP -c 'import t5_handoff.approval_read, decision_service.t5_workspace'
runuser -u multica-backend -- env PYTHONPATH="$STAGE" "$BE_PY" -BP -c 'import t5_handoff.gateway_read'
sha256sum *.py t5_handoff/*.py t5-handoff-observe.{service,timer} > SHA256SUMS
sha256sum -c SHA256SUMS
REL=$(sha256sum SHA256SUMS | cut -c1-16)
cd /opt/t5-handoff/releases
test ! -e "$REL"
mv -T "$STAGE" "$REL"
ln -sT "$PWD/$REL" /opt/t5-handoff/current
```

切换前逐项复核实际 run.py 和 oauth.py 的本地值。启动器会降权并清空附加组。若导入失败，检查两个 venv 的 Python 小版本、Backend 包所在目录及各级遍历权限。用同一解释器小版本建两套 venv 更容易核验。不要给低权限服务开放对方的数据库或私钥。

## 4. 分别登录 Worker 的两个 MCP

在操作机终端建立 SSH 回环转发。把 T5_HOST 设为自己的 SSH 别名。先确认两个服务已允许回调，且本机 18472 未被占用。操作机打开 `http://127.0.0.1:18472/start`，按顺序授权 Backend、信箱。两次均需使用已批准的上游身份。不要公开回调端口或复制浏览器授权 URL。

```bash
ssh -o ExitOnForwardFailure=yes -L 127.0.0.1:18472:127.0.0.1:18472 "$T5_HOST" \
  'sudo /usr/bin/python3 -IB /opt/t5-handoff/current/oauth.py'
```

脚本跳过已有密文，最多等待 30 分钟。应见两次 grant stored。凭据由本机 systemd-creds 加密持久化。机器迁移时重新授权并核客户端绑定，不把原机密文当作可移植备份。此时不要启动 timer。

## 5. 配置专用写入身份并启动空轮

在协作主机 root 终端执行。Backend 当前解析器仍要求完整的旧单笔围栏。**新环境没有旧试点**时，下例给旧路由保留不对应任何真实对象的全零 UUID，仅用于满足该版静态结构。它不代表一张授权卡。实际写入需从动态绑定通过。不得填写真实卡作为占位。旧环境原围栏保持不变。信箱原单字段允许 null。

```bash
set -euo pipefail
umask 077
cd /opt/t5-handoff/current
test ! -e /etc/multica-backend/t5-reply-fence.json
test ! -e /etc/task-mailbox/t5-writer.json
chgrp task-mailbox /etc/task-mailbox
chmod 0710 /etc/task-mailbox
/usr/bin/python3 -B - <<'PY'
import json, os, grp, uuid
from oauth import crypt, VAULT
from run import Readers
def client(name):
    return json.loads(crypt("decrypt", name, (VAULT/name).read_bytes()))["client"]
empty = str(uuid.UUID(int=0))
route = dict.fromkeys(("project_id","issue_id","thread_id","parent_id","target_id","request_id"),empty)
route.update(principal=Readers.principal, oauth_client_id=client("multica-backend"),
             instance_id="tencent", workspace_id=Readers.workspace, target_type="agent")
with open("/etc/multica-backend/t5-reply-fence.json","x") as out:
    json.dump(route,out)
with open("/etc/task-mailbox/t5-writer.json","x") as out:
    json.dump(dict(schema_version=1,job_id=None,client_id=client("mailbox")),out)
    os.fchown(out.fileno(),0,grp.getgrnam("task-mailbox").gr_gid)
    os.fchmod(out.fileno(),0o640)
PY
install -d -m 0755 /etc/systemd/system/{multica-backend,task-mailbox}.service.d
cat > /etc/systemd/system/multica-backend.service.d/70-t5-writer.conf <<'UNIT'
[Service]
LoadCredential=t5-reply-fence.json:/etc/multica-backend/t5-reply-fence.json
Environment=MULTICA_MCP_T5_REPLY_FENCE=%d/t5-reply-fence.json
Environment=MULTICA_MCP_T5_ROUTING_DIR=/var/lib/t5-routing
Environment=MULTICA_MCP_T5_DYNAMIC_AUTHORITY=true
UNIT
cat > /etc/systemd/system/task-mailbox.service.d/70-t5-writer.conf <<'UNIT'
[Service]
Environment=TASK_MAILBOX_T5_ROUTING_DIR=/var/lib/t5-routing
Environment=TASK_MAILBOX_T5_RECONCILIATION_FILE=/run/t5-reconciliation/summary.json
UNIT
install -m 0644 t5-handoff-observe.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl restart multica-backend.service task-mailbox.service
systemctl is-active decision-service.service multica-backend.service task-mailbox.service
/usr/bin/python3 -B - <<'PY'
from run import Readers
from transport import Transport
with Transport(Readers()) as t:
    lane = t._lane(("preflight",))
    assert lane.identity("mailbox").get("t5_routing") is True
    assert lane.identity("multica-backend").get("t5_writer") is True
    print("两端专用身份与路由已核对")
PY
systemctl start t5-handoff-observe.service
systemctl show t5-handoff-observe.service -p Result -p ExecMainStatus
jq '{release,invocation,cursor,stages,attention,exceptions}' /run/t5-reconciliation/summary.json
```

必须看到 Result=success、ExecMainStatus=0 与本次发行。一次性服务执行后显示 inactive 正常。首次运行生成 state.db 和空授权投影。用云端原身份读取 `list_events(recipient="cloud-dot", cursor=0)` 直到完整末页，核同一轮次。新空信箱预期游标 0，无待核项。非空信箱先按原号清查，切换脚本只接受末页完整且无未决。交互式 shell 成功不代表 systemd 能读凭据，确认 unit 中两项 BindReadOnlyPaths、T5_LOADED_CONFIG 和审批 SQLite 主文件路径实际有效。

## 6. 工作区授权和切写

1. 由有权的 owner 或 admin 明确委托本工作区的新增标准请示。确认哪些项目排除、谁能批准、谁亲见核证、谁协调未知。现任项目负责人需为有独立程序身份的 Agent，项目状态 planned 或 in_progress，未归档。委托人、读取人、核证人、批准人和 Agent 所属人均须在工作区内可核。私有项目还要核读取人、核证人、批准人及负责人所属人的项目成员身份。测试、临时、验证、未分类与正式项目按同一条件办理。
2. 按[云端巡查正文](../g8-project-patrol-prompt.md)配置目标工作和休息两条计划，替换环境专属信息。两条都须读回实际生效的计划 ID、版本、带时区的停写时间。受管范围只核证、读回、处理例外，不抢先下发或回报。其他职责沿原安排。没有两份回执时保持空策略，不能用模板或单项目停写证明代替。
3. 在主机 root 专用目录复制 [新工作区候选策略](t5/policy.example.json) 与[未确认的回执](t5/receipt.example.json)。用真实工作区 UUID 替换键名和字段，委托号须唯一且两文件一致。eligible_after 是已批准生效下界。web_origin 和 api_origin 仅填源站，不能含 /api、工作区路径或查询参数。workspace_slug 来自原卡链接。使用 HTTPS。远端内网 HTTP 另按 Decision Service 的 ApprovalPrivateHTTP 及 Backend 私网约束配置，不能只改协议名。
4. 在两计划均停写、原写者无在途、审批无处理中、Worker 和网关无未决、信箱末页完整后，逐项确认 stopped 与 cleared。原父评论、审批登记、入箱时间都要严格晚于有效边界，入箱游标也要越界。切换前和临界请求按原号协调，勿移动边界或重发。新项目首次发现时使用已保存的工作区切换点和该项目资格下界中更晚者，避免吞掉首单。

```bash
set -euo pipefail
umask 077
install -d -m 0700 /root/t5-init
cd /root/t5-init
test ! -e candidate.json
test ! -e receipt.json
install -m 0600 /srv/t5-src/templates/policy.example.json candidate.json
install -m 0600 /srv/t5-src/templates/receipt.example.json receipt.json
```

在主机上填写上述两个副本，保留原始授权与停写证据。全部时间用带时区的 ISO 8601 格式。下列只适用于首次切写，已有策略必须从生效文件完整复制并保留其他条目。先读回差异再执行。若系统限制 root shell 访问其他 unit 凭据，使用同等受限的 systemd 维护单元挂载已加载的 config.json 并指定 T5_LOADED_CONFIG，不能用磁盘配置冒充运行副本。

```bash
set -euo pipefail
cd /opt/t5-handoff/current
CANDIDATE=/root/t5-init/candidate.json
RECEIPT=/root/t5-init/receipt.json
if grep -Eq 'REPLACE_|example\.(org|invalid)' "$CANDIDATE" "$RECEIPT"; then exit 1; fi
jq -e '.cleared == true and .plans.work.stopped == true and .plans.rest.stopped == true' "$RECEIPT" >/dev/null
CURRENT_HASH=$(/usr/bin/python3 -B - <<'PY'
from run import live_config
from t5_handoff.observe import digest
import json, pathlib
p = pathlib.Path(live_config()["t5_relay_policy_file"])
policy = json.loads(p.read_bytes())
assert policy == {"projects":{}, "workspaces":{}, "workspace_relays":{}}
print(digest(policy))
PY
)
/usr/bin/python3 -IB cutover.py "$CANDIDATE" --previous-sha256 "$CURRENT_HASH" --receipt "$RECEIPT"
jq '.delegations[] | {mode,generation,delegation_id,standard}' /var/lib/t5-handoff/cutovers.json
systemctl enable --now t5-handoff-observe.timer
systemctl list-timers t5-handoff-observe.timer --no-pager
```

期望新代 managed，保存实际 after_utc 与 after_cursor。启动约 15 秒后首轮，后续每轮结束约 5 分钟再跑。一轮最多并发两件，已受管待签收或待核回报才在预算内追加 30、60 秒两次复查。无需提高 Dot 巡查频率。active_jobs 只在该单核权时短时出现，轮后撤下。空轮的 coverage 和 mode 反映已收事项，不能据此判断工作区是否开通。

## 7. 从第一笔标准请示验收

**经办端**使用目标工作区的 Multica CLI 身份和已安装同版 Decision Service Python 包的解释器。在 multica-4-dot 根目录执行。标准模块调用 PATH 中的 multica，不继承主手册的 mc 函数。先用 `multica auth status` 与 `multica workspace list --output json` 确认当前默认身份，专用 profile 可用独立操作环境或 PATH 包装器传入。不要误用另一个工作区。通过原机密渠道注入 DECISION_SERVICE_URL 和该经办身份的 DECISION_SERVICE_TOKEN。不要使用核证或 Worker 凭据。

先在获准的全新项目建立一张未结原卡，记录评论、Run 和信箱基线。以下为受控签收用例，填目标工作区和原卡后运行。每个新请示使用业务系统的稳定原项键，恢复时复用该键。模板仅验证转达，禁止借此执行实际业务。

```bash
set -euo pipefail
umask 077
: "${CARD:?指定原卡号}" "${WS_ID:?指定工作区}" "${DECISION_SERVICE_URL:?}" "${DECISION_SERVICE_TOKEN:?}"
CASE_DIR=$(mktemp -d)
cat > "$CASE_DIR/request.json" <<'JSON'
{"request_key":"first-relay-v1","version":"v1","subject":"首笔受控签收","business_action":"是否允许在本卡转达决定并由现任负责人签收一次","boundary":"只核验交接，不制作、不发布、不付费、不另派业务"}
JSON
python3 -B -m t5_handoff.standard "$CARD" --workspace-id "$WS_ID" < "$CASE_DIR/request.json" > "$CASE_DIR/draft.json"
jq -r '.parent_line' "$CASE_DIR/draft.json" > "$CASE_DIR/marker.txt"
jq '{request_id,job_id,routing}' "$CASE_DIR/draft.json"
```

1. 核 `routing.source=workspace` 及委托号。若返回 worker_cutover_unconfirmed，表示只完成资格查询，另查第 6 步切换回执。由现任负责人 Agent 或批准人目录中的原生成员，把说明和 marker.txt **完整单行**保存为唯一原父评论。只留档时说明以 `/note ` 开头，JSON 独立占下一行。记录原评论 UUID 为 PARENT。已有原件直接按原父恢复，不重复留言。
2. 再执行下方命令。两个 CLI 命令只生成参数。用原经办已授权的 MCP 调用 open_approval_request，并用 get_approval_request 按 project_id、request_id 核原登记人、原父链接、冻结范围和 pending。沿原信箱提交 submit_job，get_job 读回相同 job_id、payload_hash 和初始 v0。已有程序可复用 [register_standard](../../t5_handoff/host.py)。没有入箱权限交原持权入口。响应不明先查原号。

```bash
python3 -B -m t5_handoff.standard "$CARD" --workspace-id "$WS_ID" --parent "${PARENT:?指定原父评论 UUID}" > "$CASE_DIR/params.json"
jq -e --slurpfile draft "$CASE_DIR/draft.json" '
  .open_approval_request.scope == $draft[0].parent_line and
  .open_approval_request.request_id == $draft[0].request_id and
  .submit_job.job_id == $draft[0].job_id' "$CASE_DIR/params.json"
```

3. G8 经专用连接调用 get_approval_connection，带原 workspace_id 和 project_id。亲见有权人对该范围的明确答复后核证，按原号读回决定。批准后等待原定时轮，拒绝只核处置。不要手动启动 Worker 替代自然触发。
4. Worker 经 Backend 在原父下普通回复并原生 @ 负责人。负责人直接回复该投递，按下发模板单行 `/note audit-handoff-accepted …`，填写实际下一步。签收只留证，负责人按原业务权限续办，确需换手且无在途才另用普通回复点名。参见[交接契约](../v2-handoff-contract.md#t5-的签收兼容)。
5. 目标宿主检查原轮和后一轮，云端用原游标读取所有页。以下第一组在协作主机执行，第二组在经办端执行。

```bash
cd /opt/t5-handoff/current
sha256sum -c SHA256SUMS
systemctl show t5-handoff-observe.service -p FragmentPath -p Result -p ExecMainStatus
journalctl -u t5-handoff-observe.service -n 40 --no-pager
jq '{release,invocation,cursor,events,stages,attention,exceptions,truncated,latest}' /run/t5-reconciliation/summary.json
```

```bash
multica --workspace-id "$WS_ID" issue comment list "$CARD" --thread "$PARENT" --full --output json
multica --workspace-id "$WS_ID" issue runs "$CARD" --output json
```

| 核查层 | 通过条件 |
|---|---|
| 授权与路由 | 新项目未预填项目名单、未重启服务或修改巡查。以实际 job 核 Backend get_t5_binding 和信箱 get_job 的绑定摘要、代次及归属，核网关未决。无工作区委托时不产生受管写入 |
| 原卡与 Run | 一次有效投递、一次负责人直接签收，原投递触发的唯一负责人 Run 已完成，签收时间位于该 Run 内。签收评论未触发其他 Run 或作为补充投递。额外业务交接另查实际接手 |
| 信箱与云端 | get_result 的 REPORTED_COMPLETED v1 与原请求、交接、原生评论、Run 一致。对 result 对象按 [digest](../../t5_handoff/observe.py) 复算。末页 t5_reconciliation 为 current，未截断，无本单例外，轮次与宿主一致。latest 仅代表最近一单，其他单按 job 核对。下一轮无重复 |
| 证据边界 | 分开记录隔离、受控实卡、全新项目自然首单、业务验收。记录批准到投递、签收到回报时长及人工介入。2026-12-09 的 CLOU-163 是已有验证项目受控件，验证了签收零派生 Run，不能替代新环境首单 |

### 隔离回归

在三仓同级检出、Decision Service 已用 `uv sync --locked` 安装开发依赖的构建机，从 multica-4-dot 根目录运行。root 属主相关信箱用例另在隔离 Linux 环境补跑。检验首单边界、重启后空增量恢复、回报 ACK 丢失、撤权与正常业务换手。禁止对生产进程注入故障。

```bash
set -euo pipefail
py="$PWD/../decision-service/.venv/bin/python"
PYTHONPATH=mcp:../decision-service/src "$py" -B -m unittest discover -s tests -p 'test_t5*.py'
PYTHONPATH=mcp "$py" -B -m unittest discover -s mcp/tests -p 'test_t5*.py'
(cd ../decision-service && PYTHONPATH=src "$py" -B -m pytest -q tests/test_t5_policy.py tests/test_v2_approvals.py tests/test_t5_workspace.py)
(cd ../task-mailbox-mcp && "$py" -B -m unittest discover -s tests -p 'test_t5*.py')
```

## 8. 迁移与回退

| 场景 | 操作 |
|---|---|
| 旧实例升级 | 先保存可恢复的 SQLite 一致性备份、原策略、密钥恢复方案、发行清单、原在途、游标和绑定代次。保留原持久目录、锁和已加载配置。按[旧登记迁移与切换](../../deployment/t5-handoff/README.md#t55-切换与回退)导入既有边界，不能初始化为空。旧 formal 规则、单项目停写和历史试点均不等价于全工作区委托 |
| 信箱仍在跨机 PostgreSQL | 按[迁移手册](https://github.com/CF-FE/task-mailbox-mcp/blob/ccc1407e7c02d2d515092d97ff2227c28b719b4b/docs/deployment.md#核心信箱切换)预复制并停写排空，核 jobs、events、results 的表摘要、游标与完整性后切换独立 SQLite，设置已核最低游标。出现新提交后不可直接指回旧库 |
| 已投递、签收或回报不明 | 查同号网关动作、原线程、两端绑定及 get_result。已投递只补缺失回报，回报 ACK 不明只读同一事件。intent 本身不能证明未发送。摘要 behind、unknown、缺页或过期时只查受影响原号，云端不补发 |
| 空轮正常但不下发 | 查委托与停写凭据、现任及成员时间、原件三时间和游标、服务加载配置、两端专用身份、审批及原生在途。以项目报错为准，禁止清账、扩大普通权限或改游标绕过 |
| 需要停新或撤权 | 从当前完整策略生成候选，按原策略解析后 digest 取哈希，沿 cutover.py 更新。停新将 relay_enabled 置 false，仍有回报权限时保留 report_enabled。全撤权关闭 enabled 或移除该工作区。收窄时不传启用回执，不能直接编辑生效策略。停 timer 仅用于维护，不代替撤权 |
| 交还或退版 | 先撤新范围，核未决、双方确认、原结果和临界窗口。按[交还协议](../../deployment/t5-handoff/README.md#停写和恢复)用同代回执交还。未交还前巡查保持只读。再启用须新委托号和新停写凭据。退到可读现行账本且不恢复旧写权的兼容发行，重核两轮。无法保证则停新并前向修复 |

交付时保存三仓提交、目标主机发行摘要、操作者、有效委托与停写引用、代次及边界、原卡与 Run、job 和结果哈希、下一轮核验、未覆盖项与回退位置。不要附 PAT、密钥、授权链接、完整私聊或含凭据的配置。
