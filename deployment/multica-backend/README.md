# Multica Backend MCP 部署、配置与升级手册

自 2026-12-23 起，云端 Dot 沿用 Vultr 的 HTTPS 域名、OAuth 回调和 MCP 路径。Vultr 只处理公网入口和转发。网关、信箱及其项目归属查询套接字运行在 jp-vps。网关按 `instance_id` 选择实例，经 EasyTier 调腾讯云 Multica。[组件分工](../../docs/decisions/001-dot-multica-gateway.md)

| 您要做的事 | 从哪里开始 |
|---|---|
| 查看正在运行的发行、入口与服务状态 | [现网速查](#现网速查) |
| 首次在新 VPS 安装服务或接入 Dot | [首次部署](#首次部署)，按第 1–5 屏执行 |
| 换腾讯云地址、轮换 PAT、新增实例或工作区 | [维护现网配置](#维护现网配置) |
| 更新 jp-vps 上的 MCP，或切回上一发行 | [升级与回退](#升级与回退) |
| 跟进一周多次的上游发版，或升级腾讯云 Web、API、数据库迁移 | [跟进上游 Multica](#跟进上游-multica) |
| 定位授权、派发和回程故障 | [故障定位](#故障定位) |
| 部署受管原生唤醒、恢复未知回执 | [腾讯及 jp-vps 发布顺序与验收](../../docs/native-wakeup-cloud.md) |

## 现网速查

写操作以已加载的 `enabled_writes` 为准，工作区权限由 Multica 原生校验。jp-vps 的 `current` 指向实际运行发行，主线构建的 `SOURCE-REVISION` 记录完整提交。[v0.14.2 兼容回执](#2026-12-09-v0142-网关兼容回执) · [Docs 维护工具回执](#2026-12-03-docs-维护工具回执) · [Docs 读取工具回执](#2026-12-03-docs-网关换版回执) · [Decision Service v2 网关换版回执](#2026-12-01-decision-service-v2-网关换版回执) · [单笔接单部署回执](#单笔接单部署回执)

在已配置 SSH 别名的工作机执行。前两条分别核对 Vultr 转发和 JP 生产单元。最后一条只输出 Multica API 地址。仓库内用示例域名，现场地址从配置取。

```sh
ssh vps-herdr 'systemctl show migration-forward@8770.socket multica-backend.service multica-mailbox-project.socket -p Id -p ActiveState -p UnitFileState'
ssh jp-vps 'systemctl show multica-backend.service multica-mailbox-project.socket migration-forward@8770.socket -p Id -p ActiveState -p UnitFileState; readlink -f /opt/multica-backend/current'
ssh jp-vps 'test ! -f /opt/multica-backend/current/SOURCE-REVISION || cat /opt/multica-backend/current/SOURCE-REVISION'
ssh jp-vps 'systemctl show multica-backend-recover.timer -p LoadState -p ActiveState'
ssh jp-vps sudo /opt/multica-backend/enroll-pat --check
ssh jp-vps "sudo python3 -c 'import json; print(json.load(open(\"/etc/multica-backend/config.json\"))[\"instances\"][\"tencent\"][\"origin\"])'"
```

在 jp-vps 读取 `/etc/multica-backend/oauth.env` 的 `MULTICA_MCP_PUBLIC_BASE_URL`，Dot 连接 URL 为该值加 `/mcp`。程序位于 `/opt/multica-backend/releases/`，私有配置与凭据位于 `/etc/multica-backend/`。生产状态目录 `/var/lib/multica-backend/` 包含 `actions.sqlite3`、`delivery.sqlite3` 和 OAuth 状态。

| 位置 | 运行方式与预期 |
| --- | --- |
| Vultr | `headscale-ingress.service` 的 Caddy 指向 `127.0.0.1:8770`。该端口由 `migration-forward@8770.socket` 接收，配套服务经 EasyTier 转到 JP 私网端口。旧网关和项目归属 socket 均应为 `inactive/disabled`。 |
| jp-vps | 同名转发 socket 只接收 Vultr，转到 JP 回环 `127.0.0.1:8770`。网关、项目归属 socket 及两机转发 socket 均应为 `active/enabled`。转发进程按连接激活。恢复定时器不随迁移启用。 |
| 腾讯 | 原生 API、Guard 及唤醒门控留在腾讯。JP 发起[唤醒查询](../../docs/native-wakeup-cloud.md#发布与回退)，腾讯反向从 JP [读取任命](../unblock/appointment-ssh.md)。两条 SSH 通道各用独立身份。 |

### 2026-12-23 跨机切换回执

北京时间 14:02:45，jp-vps 已运行 `0.1.0-check-fd68c2143604`，源码提交 `fd68c21436043c8f1789d026d6b4781b176d72c7`。先用一致性副本和独立回环端口演练，停旧写入后封存生产状态，在 JP 校验归档摘要并恢复。两库完整性通过，动作 198 条 `confirmed`、6 条 `unknown`，派发 1 条 `accepted`、3 条 `confirmed`，均未重放。内外网 OAuth 发现、PKCE 及匿名 401 挑战通过，原云端连接读回实例。信箱身份查原项目返回 200，非项目路径返回 404。未演练真实写入或重新授权。

**跨机回退**需先冻结写入、停相关定时器并核在途，从 JP 取得最新账本与 OAuth 状态。对账后再恢复到目标宿主，协调信箱项目查询、任命读取、唤醒及 [Guard 引用](../../authorization/docs/decision-service.md#部署与回退)。恢复 Vultr 原服务前先释放其回环转发端口，避免同时启用两套写者。旧主机凭据、账本和专用权限仍保留，未执行撤销。不能用切换前快照覆盖后续进展。

## 首次部署

第 1–5 屏适用于新环境。已有服务直接进入现网配置或升级章节。工作机命令从仓库根目录执行。服务安装和切换使用 jp-vps 的 Bash root 终端。第 5 屏的 Caddy 配置在 Vultr 处理。

## 第 1 屏 · 核对公开入口和两种身份

首次安装时的 ngrok 隧道仅供历史追溯。现网在 Vultr 使用 `headscale-ingress.service` 和 `/etc/headscale-ingress/Caddyfile`。新环境先核公网监听、Caddy 启动方式、两端转发单元和实际私网 ACL。只允许 Vultr 到 JP 的服务端口及回包，勿将应用直接监听在公网。

| 由谁操作 | 屏幕上需确认的值 |
| --- | --- |
| Vultr 入口维护者 | 从现有 Caddy 入口回读获准的 HTTPS origin。`PUBLIC_BASE` 为该 origin 加 `/multica-backend`。沿用同一域名和入口时没有新 DNS 记录。若需改域名，域名所有者先核对 DNS、隧道绑定及证书，后续两种回调也按新地址重核。 |
| GitHub OAuth App 所有者 | 核现有 App 是否获准复用。追加 `${PUBLIC_BASE}/auth/callback` 为精确回调并保留原回调。现行 GitHub 支持同 App 最多十条回调，此拓扑无须为多一个回调而新建 App。若现有 App 不获准共享、没有可用回调额度或所有者要求独立密钥与撤销边界，则为 Multica 另建 App。无需扩大通配范围。用实际登录者的 GitHub **数字用户 ID** 做准入，认证请求为 `read:user`。 |
| Multica 实例所有者 | 确认已登记的专属 Multica 账号及其原生 `user_id`。没有专属账号才新建。为该账号签发有效期受控的 `mul_` PAT，按试点实例、工作区和项目配置原生权限，核对工作区与现任协调员 UUID。私有项目需具备实际项目资格。GitHub 登录身份和 Multica 写入主体各自独立核对。 |

GitHub 管理页上的 **Authorization callback URL** 是 GitHub 回向本 MCP 的 `${PUBLIC_BASE}/auth/callback`。ChatGPT 原生连接管理页的 redirect URI 是本 MCP 回向 ChatGPT 的另一个地址，填进 `MULTICA_MCP_ALLOWED_REDIRECT_URIS`。后者以目标连接实际显示的完整值为准，DCR 模式也需精确匹配。[GitHub 回调配置](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/creating-an-oauth-app) · [OpenAI 回调要求](https://developers.openai.com/plugins/build/auth#redirect-url) · [Multica PAT](https://multica.ai/docs/auth-tokens) · [身份 ADR](../../docs/decisions/002-identity-and-workspaces.md)

## 第 2 屏 · 构建并移交无凭据发布目录

本地从仓库根目录用 `uv` 和 Python 3.11+ 构建，路径使用新目录。脚本复制 MCP 源码和测试所需文件到临时目录，执行该快照的用例，生成 wheel、带哈希的运行依赖与 `SHA256SUMS`。已入库的 `mcp/uv.lock` 存在时使用锁定版本，否则本次对独立快照生成锁。采用主会话确认的源快照构建。

```sh
rtk proxy bash deployment/multica-backend/build-release.sh /absolute/path/to/new-release
```

由维护者将整个发布目录复制到 jp-vps 的私有暂存路径。另从同一份已核源码复制 [scripts/enroll_multica_pat.py](../../scripts/enroll_multica_pat.py) 到暂存目录，供第 3 屏安装。它单独交付。保留本次发行包中的 `verify-route.py`、unit 和模板，后续换版与回退会使用。到 jp-vps root 终端执行。以下以 `0.1.0-r1` 为示例，每次发行使用唯一标签。

```bash
cd /absolute/path/to/uploaded-release
RELEASE_ID=0.1.0-r1
install -d -m 0755 /opt/multica-backend/releases
bash install-release.sh "/opt/multica-backend/releases/$RELEASE_ID"
```

准备脚本校验文件哈希，在新目录创建独立 `.venv`，从 PyPI 安装与锁中哈希匹配的 wheel，并验证依赖及服务模块导入。脚本使用独立 pip 配置，不继承个人镜像与凭据。失败时该目录保留供诊断，重试使用新的发行目录。可在隔离机用同一脚本将发行装到 `/tmp` 下的新绝对路径。切换 `current`、安装 unit 和启动由第四屏执行。

## 第 3 屏 · 在 jp-vps 私密终端录入配置

首次配置在上传的发行目录、jp-vps root 终端执行。目录权限为 `0700`，私有文件归 `root:root`、`0600`。以下初始化命令要求配置目录尚不存在。已有安装使用后面的现网维护步骤。GitHub 凭据可复用已获准的 App，签名材料和 OAuth 状态归新服务独立持有。

```bash
(
    set -eu -o noclobber
    set +x
    umask 077
    mkdir -m 0700 /etc/multica-backend
    install -m 0600 config.example.json /etc/multica-backend/config.json
    install -m 0600 oauth.env.example /etc/multica-backend/oauth.env
    install -m 0755 enroll_multica_pat.py /opt/multica-backend/enroll-pat
    for name in github-client-id github-client-secret; do
        IFS= read -r -s -p "Enter $name: " value
        printf '\n' >&2
        test -n "$value"
        printf '%s\n' "$value" > "/etc/multica-backend/$name"
        unset value
    done
    python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > /etc/multica-backend/oauth-signing-key
)
```

| 私有文件 | 必填配置与回读 |
| --- | --- |
| `oauth.env` | `MULTICA_MCP_PUBLIC_BASE_URL` 填实际 HTTPS 基址，末尾为 `/multica-backend`。`MULTICA_MCP_GITHUB_PRINCIPALS` 用 GitHub 数字用户 ID 和已获准的 scopes。生产 G8 配置为 `["read","write"]`。将目标 ChatGPT 连接显示的精确 URI 登记在 `MULTICA_MCP_ALLOWED_REDIRECT_URIS`。保持示例中 systemd 环境文件的引号格式。 |
| `config.json` | `instances` 下为已登记实例，填实际 `origin`、`expected_user_id`、`pat_credential: "multica-pat"`、`principals: ["github:<同一数字 ID>"]` 和工作区 UUID 对应的 `coordinator_id`。模板 `enabled_writes: []` 适合做只读验收。配置业务写入时填该版本工具目录中的准确动作名。EasyTier HTTP 需使用已核实的 RFC 1918 私网 IP，并显式设置 `allow_private_http: true`。 |

若新 ChatGPT 连接的专属 redirect URI 尚未生成，以团队控制的精确 loopback 测试 URI 做启动探测，例如本机测试客户端的 `http://127.0.0.1:18770/callback`。先完成下一屏的无需登录探测，再在 ChatGPT 创建原生连接，抄回该连接显示的精确 URI，用它替换测试 URI 并重启本服务，随后在同一连接做 OAuth。平台若在展示 URI 前阻断注册，保留拒绝回执，由连接管理方从该连接取值再继续。

在 Multica 专属账号的 **设置 → API Token** 生成 PAT。根据上表填好两个配置文件，再在 jp-vps 的私密交互终端运行下列命令。录入工具按指定实例请求 `GET /api/me`，确认原生用户 UUID 匹配后才保存 PAT，校验结果只显示状态。

```bash
sudoedit /etc/multica-backend/config.json /etc/multica-backend/oauth.env
python3 -m json.tool /etc/multica-backend/config.json >/dev/null
/opt/multica-backend/enroll-pat --instance tencent
/opt/multica-backend/enroll-pat --instance tencent --check
```

G8 的写入同时使用 OAuth 的 `write`、实例的 `enabled_writes` 和专属账号的原生权限。建卡派发需工作区的 text 属性 `correlation_property_id`。带原 job 的派发另需不同的 text 属性 `mailbox_property_id`、准确的 `mailbox_recipient` 及获准的信箱读取身份。当前协议也核对历史 Issue 的 `metadata.task_mailbox_job_id`。若旧系统另用文本属性保存原 job，可把它的 UUID 填入 `legacy_mailbox_property_id`。每个请求沿原键对账。[MCP 服务端](../../mcp/README.md) · [集成验收](../../docs/multica-backend-tasks.md#集成任务)

回程查询获准后，在同一 `oauth.env` 加 `MULTICA_BACKEND_MAILBOX_URL` 与 `MULTICA_BACKEND_MAILBOX_SUBJECT`，向主服务与按需启用的恢复 unit 增加 `LoadCredential=mailbox-token:/etc/multica-backend/mailbox-token`，用本服务专用且已核准的信箱读取令牌及后续换证方式。包装器从 unit 凭据读取令牌。其他 Multica 实例需给运行该实例的 unit 配同名 `pat_credential`，每实例使用自己的凭据文件。

jp-vps 的接单身份是 `service:multica-mailbox-reader`。主服务从 `40-task-mailbox-reader.conf` 加载上述凭据，并从 `/etc/multica-backend/mailbox-intake.env` 读取 HTTPS 信箱入口与预期主体。信箱只开放 `whoami` 和按原 `job_id` 调用的 `get_job`。每次读取都核对腾讯实例、`cloud-work`、收件人、回报路由及项目的原生归属，覆盖现有和今后新增的项目。此身份无法读取结果版本或事件列表。结果已读仍沿获准的结果收件方查询。

### 校验信箱原单的项目归属

jp-vps 上的 Task Mailbox 通过 `/run/multica-mailbox-project.sock` 读取项目归属。这个 Unix socket 归 `root:task-mailbox`，权限为 `0660`。Task Mailbox 的受限读取身份先核目标与收件人，再调用 `GET /api/projects/{规范小写 UUID}`。独立进程从 systemd 读取现有腾讯实例配置与网关专属凭据，向 Multica 核对专属账号身份以及项目的真实工作区。查询成功时仅返回 `id` 和 `workspace_id`。新增项目通过下一次原生查询验证，沿用同一工作区。原生账号看不到的项目、工作区不符或暂时无法读回时，信箱保留拒绝状态。

首次安装在 jp-vps root 终端执行。先核对 Task Mailbox 的组名为 `task-mailbox`、网关当前发行可运行，以及腾讯配置下已登记 cloud-work。将下列三个文件从已核源码复制到私有暂存目录，再从暂存目录执行。

```sh
install -m 0644 project-scope.py /opt/multica-backend/project-scope.py
install -m 0644 multica-mailbox-project.socket multica-mailbox-project@.service /etc/systemd/system/
systemd-analyze verify /etc/systemd/system/multica-mailbox-project.socket /etc/systemd/system/multica-mailbox-project@.service
systemctl daemon-reload
systemctl enable --now multica-mailbox-project.socket
```

把 `PROJECT_ID` 设成一个已知属于 cloud-work 的项目 UUID，以信箱的实际 Unix 身份验证。

```sh
runuser -u task-mailbox -- curl --noproxy '*' --fail --silent --show-error \
  --unix-socket /run/multica-mailbox-project.sock \
  "http://localhost/api/projects/$PROJECT_ID"
```

回读项目 UUID 和工作区 `e25be43b-82b6-419d-9085-bb5c5700b1af`，再核对随机未知 UUID 返回 `404`、同 URL 的 `POST` 返回 `501`、普通非信箱账号无法连接。服务按连接启动并限制运行时间。撤回归属校验时先撤销信箱的该服务身份，再运行 `systemctl disable --now multica-mailbox-project.socket` 停用入口。

## 第 4 屏 · 启动回环服务，核验 OAuth 发现

从私有暂存发布目录执行首次安装。确认 JP 回环端口空闲，并核实同端口的私网监听仅为预期转发 socket。`current` 初次用 `ln -s` 建立，已存在时走后文换版操作。独立 unit 用 `LoadCredential` 注入配置和 PAT，应用 OAuth 值由包装器从 unit 凭据读取。journal 和 state 按本服务保管。

```bash
read -r -p 'Verified public base ending /multica-backend: ' PUBLIC_BASE
(
    set -eu
    listeners=$(ss -H -ltn 'sport = :8770 and src 127.0.0.1')
    test -z "$listeners"
    test ! -e /etc/systemd/system/multica-backend.service
    systemd-sysusers "$PWD/multica-backend.sysusers.conf"
    ln -sT "/opt/multica-backend/releases/$RELEASE_ID" /opt/multica-backend/current
    install -m 0644 multica-backend.service /etc/systemd/system/multica-backend.service
    systemd-analyze verify /etc/systemd/system/multica-backend.service
    systemctl daemon-reload
    systemctl start multica-backend.service
    systemctl is-active multica-backend.service
    python3 verify-route.py "$PUBLIC_BASE" --local-only
)
```

探测必须读到 `/health` 200、MCP 无认证 401、准确的 `WWW-Authenticate` 资源元数据位置、预期 issuer 和 DCR / PKCE `S256` 元数据。实际权限、令牌交换、工具发现和业务读取尚需下一屏的实际会话证据。[MCP OAuth 启动契约](../../mcp/AUTH.md) · [systemd 凭据](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html#LoadCredential=ID:PATH)

## 第 5 屏 · 公布精确路由，再授权 Dot

先在 JP 核应用回环，再从 Vultr 核同一回环端口经过两端转发后可用。现网已有路由，无需重复插入。首次公开时，Vultr 入口维护者在获准操作共享 Caddy 后，将 `caddy-route.example` 插入现有 `route` 内、旧 gateway 兜底之前。工作副本和回退副本都放在 root 可控的原配置目录。对比只增加此片段，匹配精确 MCP / OAuth 路径，保留 well-known 路径、Host、查询及 Cookie。当前共享 Caddy 未启用访问日志，若现场开过日志，先屏蔽本服务路由的访问日志以保护 OAuth 查询参数。

```bash
LIVE=/etc/headscale-ingress/Caddyfile
BEFORE=$(mktemp "$LIVE.before-multica.XXXXXXXX")
CANDIDATE=$(mktemp "$LIVE.candidate.XXXXXXXX")
cp "$LIVE" "$BEFORE"
cp -p "$LIVE" "$CANDIDATE"
sudoedit "$CANDIDATE"  # 将 caddy-route.example 的片段放入现有 route 的兜底之前
(
    set -eu
    grep -Fq '@multica_backend_oauth_metadata' "$CANDIDATE"
    cmp -s "$LIVE" "$BEFORE"  # 其他维护者已改动时，重新合并
    /usr/local/lib/headscale-ingress/caddy validate --config "$CANDIDATE" --adapter caddyfile
    mv -T -- "$CANDIDATE" "$LIVE"
    systemctl kill --kill-whom=main --signal=SIGUSR1 headscale-ingress.service
)
# 在 Vultr 的暂存目录准备同版 verify-route.py，并设置与 JP 一致的 PUBLIC_BASE。
# 读回 Caddy 重载完成后执行探测。
python3 verify-route.py "$PUBLIC_BASE"
```

`admin off` 的当前入口用 `SIGUSR1` 读取启动时指定的配置，无须开启管理 API。发信号后读回 Caddy 的加载结果和外部探测，同时用原有只读探测核信箱、Decision 和旧 gateway。若 Caddy 配置或启动方式已有变更，先复核信号适用条件。入口验证失败按下文撤回。[Caddy 信号重载](https://caddyserver.com/docs/command-line#signals) · [Caddy route 顺序](https://caddyserver.com/docs/caddyfile/directives/route)

在目标 Dot 的 ChatGPT 连接管理页添加自定义 MCP，使用探测通过的 `${PUBLIC_BASE}/mcp`、OAuth 和 DCR。已添加的连接直接打开并用获准 GitHub 账号登录。回调匹配见第 3 屏。在目标会话选中该连接，让 Dot “只读列出实例，查每个已登记工作区的标识，并告诉我 `tencent` 下 `cloud-work` 的现任协调员”。验收时查看实际的 `list_instances`、`get_workspace` 和 `get_coordinator` 工具回执，预期协调员为 Mike。再用 `list_projects` 和已知的 Issue/Run 核对业务对象。写入试验使用指定原任务，信箱结果的精确签收由实际收件方完成。[云端插件装配](../../plugin/README.md)

## 第 6 屏 · 按需启用原请求恢复

本节命令在 jp-vps 执行。本次迁移保留历史未决记录，恢复定时器未启用。后续获准自动续办时，从同一发行安装 `multica-backend-recover.service` 和 `.timer`。oneshot 共享同一个 `current` venv、系统账号、实例配置与 SQLite 状态。它按当前授权处理原台账，`accepted` 可能续发，`unknown` 只核原生对象。案件从台账取得关联，未受理的信箱来件由既有流程处理。腾讯云的 Run 补报器有独立单元与职责。

```bash
(
    set -eu
    install -m 0644 multica-backend-recover.service multica-backend-recover.timer /etc/systemd/system/
    systemd-analyze verify /etc/systemd/system/multica-backend-recover.{service,timer} /etc/systemd/system/multica-backend.service
    systemctl daemon-reload
    systemctl start multica-backend-recover.service
)
systemctl show multica-backend-recover.service -p Result -p ExecMainStatus
journalctl -u multica-backend-recover.service -n 10 --no-pager
```

独立核对首轮汇总、预期原请求和实际副作用后，维护者可执行 `systemctl enable --now multica-backend-recover.timer`，用 `systemctl list-timers multica-backend-recover.timer` 查下一次计划，并读回一次自然运行。定时器在上轮完成后约一分钟触发，同一 oneshot 由 systemd 串行运行。暂停自动续办可先停用本 timer，再处理正在运行的 recovery 及在途原单。主服务须处于活动状态才能启动 recovery。

## 维护现网配置

| 变更 | 修改位置 | 生效和验收 |
|---|---|---|
| 同一套 Multica 更换 IP、域名或端口 | `/etc/multica-backend/config.json` → `instances.tencent.origin`。值为协议、主机和可选端口，例如 `https://multica.example.org`，路径留空 | 先从 jp-vps 核实新主机的归属、TLS 或 EasyTier 路径，再按下方步骤验证账号和原项目。公网 MCP 的 issuer/resource 相同时，Dot 沿用现有连接 |
| 新增 VPS 或工作区 | 新的独立 Multica 设新 `instance_id`、专属 `pat_credential` 与 `expected_user_id`。同一实例只新增工作区时，在 `workspaces` 增加其 UUID、现任协调员及该工作区的关联属性 | 新凭据在主 unit 及已使用的恢复 unit 中分别加 `LoadCredential=<凭据名>:/etc/multica-backend/<凭据名>`，执行 `systemctl daemon-reload`。通过 Dot 的 `list_instances`、`get_workspace`、`get_coordinator` 查回正确实例和人员 |
| 更换公网入口或 OAuth 回调 | `/etc/multica-backend/oauth.env`、相应隧道/Caddy 路由、GitHub App 的服务回调和 Dot 连接配置。GitHub 回调为 `${PUBLIC_BASE}/auth/callback`。ChatGPT 客户端回调使用管理页显示值 | 按新公网基址重跑探针，确认 issuer、资源和注册端点，随后在目标 Dot 上完成该资源的 OAuth 登录。复用 GitHub App 时保留其他服务仍在使用的回调 |
| 调整某个写动作或信箱回程 | 改实例的 `enabled_writes` 或工作区的回程身份与关联属性 | 核对 OAuth scope、专属账号的项目及 Agent 访问权。新增授权动作按原 `request_id` 查 Issue 和实际 Run，带信箱的业务另核原 job 结果版本及读确认 |

**更换后端地址。** 在 jp-vps 私密 Bash 终端先把原 `config.json` 复制到 root 专用备份目录并记下路径，再执行下列命令。若格式检查或 `--check` 失败，恢复原配置再重试。主服务只在重启时取得新的 systemd 凭据快照。

```bash
(
    set -eu
    sudoedit /etc/multica-backend/config.json
    sudo python3 -m json.tool /etc/multica-backend/config.json >/dev/null
    sudo /opt/multica-backend/enroll-pat --instance tencent --check
    sudo systemctl restart multica-backend.service
    systemctl is-active multica-backend.service
)
```

**轮换 PAT。** 在同一 Multica 专属账号生成新 PAT。在工作机执行下列命令。第一条通过 SSH 分配交互终端，输入无回显。第二条使服务重新加载 `/etc/multica-backend/multica-pat`。随后用 Dot 读取一个既有项目和指定 Run，验证成功后再按授权处理旧 PAT。该文件还由 Decision Service 及目录同步单元加载，轮换前先盘点全部消费者，协调更新并分别核对加载结果。GitHub OAuth 和 MCP 签名密钥有各自的生命周期。[换证脚本](../../scripts/enroll_multica_pat.py)

```sh
ssh -t jp-vps sudo /opt/multica-backend/enroll-pat --instance tencent --replace
ssh jp-vps 'sudo /opt/multica-backend/enroll-pat --check && sudo systemctl restart multica-backend.service && systemctl is-active multica-backend.service'
```

## 升级与回退

jp-vps 的 `30-oauth-file-io.conf` 为主服务设置 `Environment=CAIO_IMPL=thread`。本机在 systemd 内访问 OAuth 文件时，默认 io_uring 实现曾返回 `Cannot allocate memory`。在独立临时目录里复现故障并验证线程实现后，云端 OAuth 读取恢复。升版时保留该 drop-in，除了探测未登录路由，再从已授权的云端客户端读取一次项目。

**升级 jp-vps MCP。** 从第 2 屏开始，先构建、验证并安装到新的 `/opt/multica-backend/releases/<发行号>`。新发行在自己的 venv 安装和执行 `pip check`，期间旧发行继续服务。保留旧发行及对应的原发布包，比较新旧 unit、代理片段和状态库兼容性。

1. 在维护窗口记录当前 `readlink -f /opt/multica-backend/current`、timer 的 active/enabled 状态及尚待确认的请求。暂停新的业务写入。如果恢复 timer 活跃，临时 `systemctl stop multica-backend-recover.timer`，等待已启动的 oneshot 完成。对已发出的请求按原键查 Multica，再停主服务。
2. 在 jp-vps root 终端做一致性备份。以下命令在两种写进程均停止后执行。备份目录会包含凭据、OAuth 状态和 SQLite 账本，留在受控存储。若备份失败，保持原 `current`，用原发行恢复服务和先前活跃的 timer。

```bash
(
    set -eu
    umask 077
    if systemctl is-active --quiet multica-backend.service ||
       systemctl is-active --quiet multica-backend-recover.service; then
        echo '请先完成停写并停止服务' >&2
        exit 1
    fi
    backup_dir=$(mktemp -d /var/backups/multica-backend.XXXXXXXX)
    readlink -e /opt/multica-backend/current > "$backup_dir/previous-release"
    tar -C / -cpf "$backup_dir/config-and-state.tar" etc/multica-backend var/lib/multica-backend
    tar -tf "$backup_dir/config-and-state.tar" >/dev/null
    printf '本次备份目录 %s\n' "$backup_dir"
)
```

3. 将新 unit 或 drop-in 的变更与现状逐项合并，备份改动前的文件，验证后执行 `systemctl daemon-reload`。仅程序更新时直接切换。下面命令在**新发布包的暂存目录**执行，输入已安装的发行目录名和真实公网基址。临时链接与 `current` 在同一文件系统内原子切换。

```bash
(
    set -eu
    read -r -p '新发行目录名：' release_id
    read -r -p '公网 HTTPS 基址（末尾 /multica-backend）：' public_base
    root_dir=/opt/multica-backend
    [[ "$release_id" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]]
    test -x "$root_dir/releases/$release_id/.venv/bin/multica-backend-mcp"
    ln -sT "$root_dir/releases/$release_id" "$root_dir/current.next"
    mv -T "$root_dir/current.next" "$root_dir/current"
    systemctl start multica-backend.service
    systemctl is-active multica-backend.service
    python3 verify-route.py "$public_base"
)
```

4. 在原 Dot 会话查 `list_instances`、`get_coordinator` 和一个已知 Issue/Run。写契约有变时，使用指定的验收任务和稳定请求 ID 核对真实副作用。恢复先前活跃的 timer 并观察一次自然执行，保存新旧发行号与验证结果。首次上线通过验收时用 `systemctl enable multica-backend.service` 开启主服务的开机启动。

**回退。** 若新版本无法启动、探针失败或原任务归属/派发语义变化，暂停写入和恢复 timer，记录已受理的请求及新版本产生的状态。在备份目录的 `previous-release` 核实旧发行路径。旧程序与现有账本兼容时，停主服务，以同样的 `ln -sT`、`mv -T` 切回旧目录。恢复配套的 unit 或配置变动后，重跑上面的服务、路由及 Dot 读取检查。若账本格式不兼容或换版期间已有新写，先保留新状态，在独立目录恢复备份并逐件对账，再决定恢复点和切换时机。入口有改动时只撤回本次 Caddy 路由，校验后按第 5 屏重载，同时核对原信箱与 Decision 路径。

### Decision Service v2 原卡试点

原线程读取只需已有 OAuth read、实例主体与工作区授权、连接原生账号可读的项目和所属卡片，以及有效评论链。新项目自动沿用这些条件。原生账号可能由多个客户端共用，按该连接账号核可见范围。读取异常时按原号检查归属及分页，不增补回复名单。回退旧程序会恢复旧的读取名单限制。

普通定向回复的项目清单缺省为空。启用回复前核对原 Dot 的实例主体、原生发送账号、获准项目与具名接收人。把获准项目 UUID 加入对应 `workspaces.<工作区 UUID>.audit_thread_projects`。写入另需把 `reply_issue_thread` 加入该实例的 `enabled_writes`，并核对 Dot 的现有 OAuth 写权。按上文备份实际配置，重启加载并读回范围。项目回退时移除该项目的登记；若需暂停售写并继续查原件，移除写动作，保留两端状态库，原生读权单独核对。已有交接沿原号查原件。[投递和签收验收](../../docs/v2-handoff-contract.md)

### 2026-12-17 原线程读写解耦回执

Vultr 从 `0.1.0-wake-074fc5835666` 切换至 `0.1.0-thread-232b90daa34d`。发行目录 SOURCE-REVISION 为 `788af4efb9aaa010f35cfa6d9b65eaeefbf86305`，安装后 gateway.py 摘要与源文件一致。配置和状态备份在主机 `/var/backups/multica-backend.fQH16qb6`，配置逐字节未变。恢复 timer 原未安装。派发账本切换前后均为 accepted 1、confirmed 3，未重派。服务启动后本地和公网探测通过。

云端以同一连接和根评论 `01a27e55-589a-7da0-91b6-b0ff3598983e` 查 [CLOU-170](http://10.207.56.3:3000/cloud-work/issues/CLOU-170)，从 `scope_unavailable` 恢复为 `complete=true`，共 7 条，Mike 与负责人回件父链吻合。凡人未加入回复名单。越界、未登记回复及 T5 写者限制在隔离测试核对，生产未试写。[G8 新会话独立验收](../../plugin/README.md#2026-12-17--原线程读写解耦)已通过，直接调用云端工具，无 CLI 补证。

## 跟进上游 Multica

上游 Web/API/Daemon 有独立版本。更新腾讯云后要核 MCP 契约。日常按以下顺序处理。

1. **发现候选。** 在仓库根目录执行 `python3 scripts/check_multica_release.py`。报告列出上游正式版、部署比较基线和各候选的官方变更链接。[发行检查工作流](../../.github/workflows/check-multica-release.yml)在默认分支且 Actions 启用时，计划每天北京时间 09:23 检查，也支持手动运行。
2. **验证影响。** 对比 [兼容清单](../../compatibility/candidate_versions.json) 和发布说明。在具备隔离 Docker 环境的工作机运行 `python3 scripts/check_multica_candidate.py --isolated`，或手动运行 [GitHub 候选版检查](../../.github/workflows/check-multica-candidate.yml)。看 JSON 的逐项结果及退出码，`2` 表示证据或前置条件不足。账号归属、跨工作区拒绝、静默评论与触发 Run 是关键回归项。源码比对、原生测试路由和实际发行镜像要分别留证。[候选版验证](../../docs/archive/插件与升级/multica-backend-candidate.md)
3. **升级腾讯云。** 按[腾讯云升级手册](../../docs/tencent-upgrade.md)核镜像及 Compose，停写后备份 **Multica PG17 和上传卷**，验证可恢复后再执行目标版迁移。回切前核实数据库迁移兼容性。镜像切回无法撤销已执行的数据库迁移。Task Mailbox 使用的 win-work PostgreSQL 18.7 独立维护。
4. **从调用方复验。** 从 jp-vps 核专属 PAT、项目、Issue 与 Run。从 Dot 验工具和目标对象，再按影响范围核写动作、腾讯云补报和原信箱回程。将镜像版本、适配器发行号、时间及实际通过的能力记入对应回执。2026-11-20 的记录里，腾讯云镜像为 `v0.11.0`，`v0.11.1` 为已发现的候选。[已记录的版本差距](../../docs/multica-backend-tasks.md#当前发行差距)

## 故障定位

| 现象 | 先查哪一层 | 恢复后的证据 |
|---|---|---|
| 公网 404/502 或 OAuth 发现失败 | 先在 jp-vps 从原发布包运行 `python3 verify-route.py "$PUBLIC_BASE" --local-only`。JP 通过后在 Vultr 核回环健康和两端转发，最后查 Caddy 精确路径、Host 和 HTTPS，再去掉 `--local-only` 重跑 | 回环 health 200，公网未认证 MCP 401，两个发现文档均 200，issuer 和资源与基址一致 |
| Dot 提示登录或回调不匹配 | 分别核 GitHub App 回向 MCP 的 `/auth/callback` 和 MCP 回向 ChatGPT 的精确 redirect URI。变更 issuer、域名或签名密钥后在目标连接重新授权 | Dot 实际发现工具，并读回 `tencent` 与工作区协调员 |
| 工具返回上游 401、403 或目标不可见 | 运行 `enroll-pat --check` 核 Multica 用户 UUID，随后核注册的工作区、私有项目资格、Agent 访问范围及允许动作 | 用同一主体成功核到原对象。其他工作区对象依旧按原生权限处理 |
| 写入超时、已建卡却缺结果 | 按原 `request_id`、原 Issue 和 Run 查派发账本，再查原 job 的结果版本及 ACK。`unknown` 保留作只读对账。恢复 timer 只处理本服务已受理的请求 | 原件、实际 Run 和结果关联可追溯。信箱不可用时原生内部任务仍可独立查询 |

## 部署前隔离验证

首轮本机隔离快照的 72 项 MCP 测试通过。发布目录校验、独立 venv 按哈希安装、包依赖检查、合成凭据启动、回环 401 与两类 OAuth 元数据、同一配置和台账的恢复入口均通过。Caddy 片段与 systemd 设定完成静态核对。

## 单笔接单部署回执

2026-11-20 北京时间，Vultr 网关发行 `0.1.0-0732e9516828`、Task Mailbox 发行 `55217ff34402-reader-69c79848b2da` 和项目归属 socket 均已运行并启用开机启动。切换前已在 VPS 受限目录保存上一发行指针及配置、状态库的一致性备份。回环健康检查、未认证的公网 MCP 挑战和两类 OAuth 发现通过；云端已授权连接实际读回了 Mike 和 `fanren-work`。

- 新身份在生产 HTTPS 只看到 `whoami` 和 `get_job`。以网关的 systemd 身份核对原单摘要、实例、项目、收件人和回程成功。当前可见的两个项目均通过原生归属核对。隔离用例另验了新增项目、伪标外部项目、越界收件人以及归属查询中断。
- 网关包的 87 项测试、含归属检查的 37 项仓库测试通过。在 Vultr 独立网络命名空间用已安装的发行包演练正常接单和丢包后重启，两组各有一张 Issue、一次指派、一个合成 Run、一条接手回执。
- Mike 的原 Skill 读回为 `workspace-coordination` 1.4.0。真实凡人委托只读，验收时为 `PERSISTED`、结果版本 0，网关中该 job 的绑定数为 0。真实接手、目标 G8 会话调用新增查询和业务验收各自待取证。

## 2026-11-20 首次生产上线回执

北京时间 `16:02:15` 读回。Vultr 的 `multica-backend.service` 为 `active`、`enabled`，监听 `127.0.0.1:8770`。当前发行 `0.1.0-ce2f26d619e8` 使用主线冻结快照，包含 `list_issues`、原派发标记读回及 Gateway 的最新变更。该快照通过 82 项 MCP 测试。Vultr 校验发布文件哈希、独立 venv 安装、依赖和 unit 通过。

- 回环 `/health` 为 `200`，公网 `/multica-backend/mcp` 对无凭据请求为 `401`。受保护资源和签发方发现各返回 `200`，挑战、资源受众、issuer、DCR 入口及 PKCE `S256` 匹配。
- Caddy 候选配置验证通过，以 `SIGUSR1` 装入新增精确路由。Task Mailbox、Decision Service 和旧 MCP 在回环及公网的上线前后探测状态一致，三个既有进程 PID 未变。原配置保存在 Vultr 上的 `/etc/headscale-ingress/Caddyfile.before-multica.x8l_e_zw`，由 root 持有，权限 `0600`。
- 新进程启动时使用主线提供的私有配置。自动恢复 timer 未安装。目标 Dot 的 OAuth 登录、工具发现与实际业务调用另行取证。

同日后续，公子确认云端 MCP 已添加。目标 Dot 会话的首笔只读回执按第 5 屏核对。

## 2026-12-01 Decision Service v2 网关换版回执

| 北京时间 | Vultr 发行 | 已校验的备份 | 发布探测记录 |
| --- | --- | --- | --- |
| 15:22 | `0.1.0-0732e9516828` → `0.1.0-17a9aab3273b` | `/var/backups/multica-backend.lXaoLAHF` | `journalctl -u multica-backend-switch-17a9aab` |
| 15:33 | `0.1.0-17a9aab3273b` → `0.1.0-45253939224d` | `/var/backups/multica-backend.14TwlsAV` | `journalctl -u multica-backend-switch-4525393` |

两次换版均在停止主服务后归档配置与状态，抽取两套 SQLite 副本执行 `quick_check`，再原子切换 `current`。备份的 `previous-release` 保存各自回退发行，原发行目录仍可用。原基线 `0.1.0-0732e9516828` 已用独立目录的备份账本和受管配置读取实例与历史 Issue。派发账保留演练建卡预检拒绝的一笔 `accepted` 记录，该路径在原生创建前返回，演练卡随后由操作者 CLI 建立一次。

现网源码提交为 `45253939224dbbe4184aa0623be88b18e90388f5`，发布清单 SHA-256 为 `07a3756713f84e5fb5b3b7f34a4c3203bfd7aea064c529ebb44f4407e0049624`。安装由 Vultr Python 3.14.4 按哈希校验，运行进程的工作目录已读回到该发行。回环健康检查、公开 OAuth 发现及未认证挑战、原云端连接读取 Mike 与同一历史终态 Run 均通过。腾讯 Multica 前后端镜像均为 `v0.13.0`。Decision Service 切至 `0.1.0-v2-d7ad36a0e680` 后，复跑网关探测通过，Decision Service 公网健康接口与审阅页均可达。

首次换版后的原生只读检查发现评论正文时间戳精确到秒，原生分页游标保留微秒。修正候选通过 93 项网关测试及跨仓隔离贯穿。换版前后从 Vultr 用发布包和隔离账本对历史样本读回完整线程，3 页共 126 条评论。该样本仅供读取契约验证。生产项目清单为空，两项工具均拒绝未登记项目。[历史只读样本](http://10.207.56.3:3000/cloud-work/issues/01a22d1a-ac44-7d2d-987e-076d0970b401#comment-01a22f87-6978-79d6-a653-bf4f47b40f4b) · [隔离贯穿入口](../../docs/v2-handoff-contract.md)

### CLOU-129 现场演练

演练使用「协作路由隔离验证」项目的一张 `exercise` 卡。Decision Service 登记 `d489c4f6-b862-56f8-bfa0-d8709ec08db1`、审计 `3684ab1e-b324-4ee8-aefe-69187c03ac60`、冻结交接 `f695c649-a1b4-565e-a91d-54870df63fd0`。从 Vultr 手动执行已部署原生适配器，测试进程收到原生成功响应后丢弃回执。按同号恢复确认唯一评论，恢复阶段发送零次 POST。具名 win-work DSH 接收人从实际 Run 写回签收。[投递](http://10.207.56.3:3000/cloud-work/issues/01a23082-1557-7057-9e59-a701fcb5b93a#comment-01a2308b-f8e2-74bc-bdf5-0a2143c856a8) · [签收](http://10.207.56.3:3000/cloud-work/issues/01a23082-1557-7057-9e59-a701fcb5b93a#comment-01a2308c-c511-72b6-9275-e8a1b42add8f)

具名接收人经该卡的一次性原生唤醒提交 `exercise-v1`、证据修订 `1`，原发送成员以静默回复核对并引用该提交。两份回件均直接隶属签收评论，原生修订均为 `1`。全卡共两条终态 Run，原归属、Mike 指派和 `backlog` 状态经读回确认。该样本用于演练；真实云端 Dot 定时身份和自然新问题仍待现场验收。[具名送审](http://10.207.56.3:3000/cloud-work/issues/01a23082-1557-7057-9e59-a701fcb5b93a#comment-01a23090-de17-7d83-ae77-f1ebfdbce108) · [原发送成员留档](http://10.207.56.3:3000/cloud-work/issues/01a23082-1557-7057-9e59-a701fcb5b93a#comment-01a23092-032a-7022-9e4c-d5277e818334)

服务侧从公网 Web 读回 `completed / archive`。临时权限撤回后，再从生产 SQLite 读回登记修订 `5`、审计修订 `11`、一轮正式送审通过及同一原生留档评论。项目统计底表仅有一条 `exercise` 记录，活动配置的临时演练身份与网关生产线程授权均为零。

## 2026-12-03 Docs 网关换版回执

Vultr 从 `0.1.0-45253939224d` 切至 `0.1.0-docs-816d9073ecf3`。wheel SHA-256 为 `816d9073ecf3cd23c10f540aef33804799b54874e79de4fa18bbc66479c9292e`。100 项网关测试通过，独立环境安装及依赖检查通过。备份位于 `/var/backups/multica-backend.ZlQlcB0P`，包含上一发行指针、配置及状态，备份归档可读。

候选发行用腾讯 `v0.14.0` 的专属账号读通 `list_docs_workspaces`、`search_docs` 和 `get_doc`。Docs 工作区来自原生成员资格，实读一个工作区；在非成员工作区查询返回 HTTP 404。原 Issue 访问和定向回件沿既有授权，线程项目清单为空。切换后，回环健康检查、回环和公网 MCP OAuth 发现均通过，原云端连接读回了同一历史终态 Run。

Multica Backend Cloud 插件已发布 `1.0.2`，读回了随包 Skill、两份清单和原 App 绑定。Vultr 注册 26 个工具。公子确认云端刷新后新增工具已生效。本 Codex 会话复核时仍发现 21 个，目标 G8 新会话的工具发现与调用留待独立读回。

## 2026-12-03 Docs 维护工具回执

Vultr 从 `0.1.0-docs-816d9073ecf3` 切至 `0.1.0-docs-write-d94d00a1d93c`。wheel SHA-256 为 `d94d00a1d93c61f6f6dc90872e739d1bd5981ccd21006301394554e8739353be`，回退配置和状态归档在 `/var/backups/multica-backend.ohwmi6iZ`。103 项网关测试通过，候选独立安装和依赖检查通过。

网关目录共 41 项，新增 6 个 Docs 读取工具和 9 个 Docs 写工具。腾讯实例的写工具通过实例授权，文档和工作区权限按 Multica 原生账号校验。隔离的 `v0.14.0` 后端和空白数据库实测了目录、文件夹维护、正文新建和编辑、冲突拒绝、移动和版本恢复、讨论回复与关联 Run 查询。同一创建请求重放后目录只出现一份文档，非成员工作区返回 `404`。现网回环健康检查、公网和回环 OAuth 发现、腾讯原生目录读取和历史 Run 回读均通过。

[Multica Backend Cloud](https://chatgpt.com/plugins/plugin_asdk_app_6b00009bf9b881919b8c25ca01e1b45d) 私有插件发布 `1.0.3`，发行 ID 为 `pluginrel_6b112281b55c8191b0d849d1a989d64b`，读回随包 Skill、两份发行清单与原 App 绑定。现有云端连接读回历史 Run。云端 Dot 刷新后的工具发现和生产写入验收单独记录。

独立复核后发布修正版 `0.1.0-docs-write-dbad5c33b6fe`，wheel SHA-256 为 `dbad5c33b6feca6fb7b97bfdfc76dfcd348a1538a0c9830d64844429e4c6614a`，源码基线为 `97bba674bc6407862818179bb7d5b61637864513` 加本次工作区改动。回退备份在 `/var/backups/multica-backend.bxTJrO5B`。子评论回复保留原生路由的被回复 ID，并用讨论根校验回执。隔离端同号重放得到同一条回复，原生队列中只有一个关联 Run，状态为 `queued`。将账号降为访客后重放回执返回 `403`。版本和 Run 列表的原生查询上限已写入工具说明。103 项网关测试和部署后的健康、OAuth、目录与历史 Run 读回均通过。

[独立复检](thread://01a233e9-152b-7840-9817-a3fc671acb94?hostId=local)读回修正版并复跑 103 项网关测试，确认子评论回执与历史查询范围两项关闭。复检会话仍发现 26 项工具。目标云端 Dot 待刷新后核对 41 项工具，并在首次获准的文档写入后读回同一页面的目录、修订号和正文。

从 `main` 合入后重新构建时，将完整提交保存在发行目录的 `SOURCE-REVISION`，并将其纳入发行校验清单。按[现网速查](#现网速查)核对 jp-vps 当前目录和实际提交。

## 2026-12-09 v0.14.2 网关兼容回执

北京时间 09:53:10，Vultr 从 `0.1.0-main-df1be3e7745c` 切至 `0.1.0-multica0142-49228c7e0386`。候选由本轮 v0.14.2 兼容源码快照生成，wheel SHA-256 为 `49228c7e038609bd5ee1e8add8b31ea34bc3d17ec6a245b582c4bfe014aada15`。安装路径下两份变更模块摘要均与该源码快照一致。

- Multica Docs 超限 HTTP 413 返回 `rejected/content_too_large`，同号重放只读回拒绝，传输未知仍沿原号对账。工具及输入参数兼容旧调用。新发行构建中 MCP 109 项全过，Vultr 用候选 wheel 与回环 HTTP、独立 SQLite 再跑原生操作 25 项全过。
- 备份目录 `/var/backups/multica-backend.C5QHCP6f` 保存切换前发行指针、配置及状态。两份备份 SQLite 独立解包后 `quick_check` 通过，与切换后的操作账 76 行和派发账 4 行逐项相同。回环健康、公网和回环 OAuth 元数据、未认证 401 挑战通过。原恢复 timer 维持停用。
- 腾讯服务端切到 `v0.14.2` 后，现有云端 App 读回 3 个可见项目、CLOU-154 的 `done` 状态、指定 Run 的 `completed` 状态及 Docs 根目录。Mac CLI 实查全工作区默认 153 张卡，`--include-closed` 为 156 张，`--status cancelled` 恰好找到默认省去的 3 张。超限回执通过安装包的隔离用例验证。
- `cloud-work` 同名 `multica-backend` Skill 沿原 ID 从 revision 23 更新至 27，正文版本 `0.14.2` 及六个参考文件逐字读回，7 个启用挂载保持一致。[v0.14.2 CLI 与服务端差异](../../skills/multica-backend/references/cli-v0.14.2.md)

### Authorization Guard 只读接入

腾讯先部署授权服务，代码目录含 `read_api.py` 和 `board.sql`。执行 `board_access.sql` 后执行 `read_api.sql`。将腾讯 `/etc/multica-guard/cert.pem` 的**公开证书**经已验证 SSH 通道安装到 jp-vps `/opt/multica-backend/guard.pem`，属主 root、模式 0644，核两端 SHA-256 一致。切勿复制私钥。私网 10.207.56.3:18443 必须可达。换证时重新核对，证书不符时暂停查询。

按原发行流程部署，原 OAuth 单主体、实例 PAT 和 enabled_writes 不变。六项只读工具均需 instance_id=tencent、workspace_id 和 project_id。仅启用凡人 CLOU-121，网关每次重读原生卡和身份，腾讯再次验证连接身份及原生可见性后以只读角色取同一看板投影。证书也用于 [Guard 引用同步](../../authorization/docs/decision-service.md#部署与回退)。仅停网关读取时保留共享证书，按批准范围调整读取角色，保留审计与执行数据。

- list_authorizations、list_authorization_events、list_authorization_policies 可选 issue_id、level、action、status、since、until（带时区，左闭右开）、limit、after。按最新活动排序，complete 仅表示本次投影分页已读完。换筛选或记录变化后从第一页重新核对。
- get_authorization、check_authorization、get_authorization_receipt 另需 issue_id 与 从列表读回的当前 scope。check 再传 action=representative.register，仅诊断基线、期限、余额、当前独立核验是否缺失及是否存在待核范围的撤销信号。receipt 再传原 execution_id，未知先对账。
- 新云端会话核六项可发现，按原卡逐项读回。跨项目、身份撤销、过期证书应拒绝。无真实执行时用随机 UUID 查 UNKNOWN，不制造业务样本。核前后签发、消费、登记数量不变。
- 当前仅列绑定、基线、票据状态与登记。active 表示留痕基线在运行。撤销语义、独审、业务证据和执行权限仍须原入口重验。未采集拒绝事件、逐条评论历史及 L0/L1。上限 500 行，超限返回不可用，不截短冒充完整。

### 动态授权实例查询

2026-12-17 北京时间 18:09 复验。原服务端说明已无固定实例，但连接目录仍有旧示例。[41e3985](https://github.com/CF-FE/multica-4-dot/commit/41e3985) 明确要求从同项目、原卡及动作的 `list_authorizations` 结果取得当前 scope，再调 `get_authorization`。未改变输入契约、写入权限或账本格式。MCP 173 项、Skill 契约 2 项通过。

Vultr 从 `0.1.0-guard-fed653960bab` 切到 `0.1.0-guard-41e398570a47`。独立环境依赖检查通过，停写备份 `/var/backups/multica-backend.05xLr4sc`。切换前后动作 185 条、空结果 0，派发 accepted 1、confirmed 3，未重派。恢复 timer 原未启用。服务 active，内外网 401 挑战、资源与签发方发现、PKCE S256 通过。

原云端连接读回腾讯实例、协调员、CLOU-121、Run `01a2833d-64d8-7ed3-ade0-b3002d08b636`。按代表轮登记筛选得唯一匹配项，已到末页，沿原 scope 查询详情一致，余 1，授权状态 UNKNOWN。公子刷新 App 后，独立 Codex 目录查到该连接 55 项工具，详情描述已指向列表，无固定实例示例。未试写、未放行。

### 委托状态读取与回退

2026-12-17 部署 138004c。腾讯先备份 code/read_api.py 至 /var/backups/guard-read.fhlvMpWj，应用 authorization/delegation_read.sql，更新读取代码后只重启 Guard。Vultr 从 0.1.0-guard-41e398570a47 切换到 0.1.0-guard-138004c22a40。备份 /var/backups/multica-backend.21rSq4OQ。174 项测试和本机、公网认证发现通过。没有增加工具或修改入参。

沿原连接查询 CLOU-121 获得 delegation.state=none，错项目 scope_unavailable。必要时先回退 MCP 指针，核原服务与认证，再恢复腾讯只读模块。旧版无 delegation 时记未采集，不清空授权事实、票据或执行记录。契约见[委托读取](../../authorization/docs/delegation.md#原连接读回)。

2026-12-17 晚间 e21f188。177 项测试通过。Vultr 发布 0.1.0-guard-e21f188a3199，核安装包和实际模块，内外认证发现通过。原连接读回策略。输入或范围拒绝沿工具错误，运行故障读 ok=false、read_status=unavailable、authorization=UNKNOWN 和 diagnostic 的 code、stage、trace_id、retryable，按追踪号核对超时、上游不可用、响应格式、配置及内部异常。禁止记录凭据或将未知当成空集。回退按本手册恢复 0.1.0-guard-138004c22a40，备份 /var/backups/multica-backend.X7v4R3p6。

## 普通单的项目核收

旧链路只持久化信箱回报，T5 sweep 跳过普通事件。P023 原线程没有后续交接评论，无法由该评论触发负责人。无证据表明 T5 摘要滞后使原生触发失败。

沿现有两班巡查，明确要求核收的原始请求首行 G8-REVIEW/1，信箱按[单件契约](https://github.com/CF-FE/task-mailbox-mcp/blob/f7b1657/SPEC.md)登记。不新增服务或巡查。发布读回或恢复未结时，G8 在原回复授权内原样传 get_job.project_receipt 到 reply_issue_thread。服务端按原实例、项目与启用的回复范围、原生权限、原请求、版本、摘要、在途及现任负责人再核。只读服务身份获两字段校验值，不能读取普通信箱正文。对账按原 request_id 和原参数，禁止另发。依赖失联或回件缺失时仅留该项未结，最多一次同号对账，交原主责。已覆盖不重新投递。

回报预检、投递、Run 和核收按阶段留证。没有跨服务事务，核权到发帖之间若发生取消、换人或版本变化，停后续动作并核在途。仅转递固定结论类别及摘要，不授予审批或执行权。回退先暂停新增交接，保留原日志与已投递记录，回退 Multica Backend 再回退信箱。旧版本缺少服务端核验，不能继续发送该格式。

2026-12-17 运行版本为 sqlite-receipt-1797515754（f7b1657）与 0.1.0-return-a1545d9d2d8f。回退使用 0.1.0-guard-e21f188a3199 与 sqlite-check-1797506928，备份 /var/backups/multica-backend.gjcB11Rl，信箱仅撤 zzzzzzzzz-project-receipt.conf。VPS 四组回环、16 项 T5、Backend 178 项通过。合成结果经真实参数生成和本地 HTTP 适配器，并发两次及重放只有一次 POST。原 P023 查回 v1 未生成新交接。Todo 新格式的首次天然回报与原生负责人核收。
