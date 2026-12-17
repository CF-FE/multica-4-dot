# 部署、升级与恢复

以下命令以仓库的 `authorization/` 为工作目录。腾讯部署步骤在获准的维护环境执行。

## 验证与部署

在服务根目录运行只使用合成输入的本地测试。默认跳过 PostgreSQL 集成部分。

```bash
env -u GUARD_SYNTHETIC python3 -IB test_guard.py -v
bash -n provision.sh
```

[集成测试](../test_guard.py) 的 `GUARD_SYNTHETIC=1` 分支会修改隔离数据库。先核对目标容器和库名，在可丢弃的独立 PostgreSQL 实例中准备 [fixture.sql](../fixture.sql) 与对应数据库对象。不得对业务库执行测试夹具。

[Compose](../compose.yaml) 运行独立的只读文件系统容器，通过 Multica 网络访问后端与主库。[首次安装脚本](../provision.sh) 面向腾讯自部署宿主，会创建凭据、备份数据库、安装角色及触发器并启动服务。它不是日常重启或升级命令。

Guard、看板与 Run Reader 共用 [multica-runtime:pg17](../../docs/tencent-run-reporter.md#共用运行镜像)。首次安装前确认本机标签与运行中的 Reader 镜像 ID 一致。日常仅切换目标服务，在部署根目录运行 `sudo docker compose -p multica-guard up -d --no-deps --no-build --pull never guard`。切换看板时把末尾的 `guard` 换为 `board`。分别核对服务入口、只读挂载、原端口和未授权拒绝。不要重跑首次安装脚本。

- 部署根目录为 `/opt/multica-guard`，容器将发布目录的 `./code` 挂载到 `/code`。先按挂载布局准备代码、绑定与策略，不能直接把源码目录当成已装配发布包。
- 核对镜像摘要、网络、证书、访问范围及数据库备份。私钥和数据库凭据保留在受控宿主的 `/etc/multica-guard`。客户端只分发经核对的公开证书。
- 将首接模块 business_qualification.py 与同版 p023_representative_policy.py 放在部署根目录。在 /opt/multica-guard 放置清单中的 SQL、compose.yaml、compatibility.py 和部署脚本。code/ 按本次发布清单装配服务端代码、策略、读取配置和 SQL，逐项核对引用及摘要，移除旧版专属模块。看板 board-code/ 还需 coverage.json、readers.json 与页面。首次安装一并执行 board_access.sql 与 read_api.sql。仅分发公有证书 cert.pem 到受管客户端目录和原网关 /opt/multica-backend/guard.pem。私钥及数据库凭据留在腾讯。看板独立执行 provision-board.sh，参见[看板部署](board.md)。
- 独立运维核验记录应在原授权之外独立保管，含经办身份、时间、原始引用与版本、已核变更范围及异议处置。先核实当前原件及启用后留痕。缺失文本无法还原且影响判定、存在未解异议或核验档案不可验证时拒绝出具。仅管理员可根据独审档案录入当前版本的证明。不得根据 challenge 自动生成。数据库信任受控运维岗，没有独立验证档案内容。暂停或恢复后重新核验。
- 安装后核对实际生效的绑定、触发器、数据库权限及授权服务可达性。用获准身份只读验证。隔离试验与真实业务放行分别留证。

通用客户端安装 guard_writer.py、受管实例定位 endpoint.json 和固定服务公有证书 cert.pem。凡人资格登记业务入口另从 deployment/fanren-audio/qualification 安装 qualify.py 和 p023_representative_policy.py，服务端首接模块 business_qualification.py 与同版业务核验文件一并部署。跨端采用还需 dispatch.cer。仅接受原生直接任务环境或 Daemon 活动会话覆盖文件，拒绝失效或不一致的身份。

## 一次性隔离验证

在已安装 Docker、OpenSSL 3 和 Python 3.11+ 的隔离宿主上，从本目录运行。PG_IMAGE 指向已核实的 PostgreSQL 17 镜像。仅在新容器运行，名称占用时退出，不复用或清库。

```bash
(
 set -euo pipefail
 name=clou170-pgcheck-61217
 id=$(docker run --network none --pull never --name "$name" --memory 400m --tmpfs /var/lib/postgresql/data -d -e POSTGRES_USER=multica -e POSTGRES_HOST_AUTH_METHOD=trust "$PG_IMAGE")
 trap 'docker rm -fv "$id" >/dev/null' EXIT
 for i in {1..45}; do docker exec "$id" pg_isready -h 127.0.0.1 -U multica && break; sleep 1; done
 docker exec "$id" createdb -U multica synthetic
 bindings=$(python3 -B -c 'import test_guard,json; print(json.dumps(test_guard.synthetic_rules()))')
 (cat fixture.sql install.sql reference.sql evidence/schema.sql board_access.sql read_api.sql sources.sql effect.sql context.sql; python3 -IB signed_fixture.py) |
    docker exec -i "$id" psql -XqAt -v ON_ERROR_STOP=1 -U multica -v readers='[]' -v bindings="$bindings" -d synthetic
 GUARD_SYNTHETIC=1 python3 -IB test_guard.py -v
)
```

运行 `PG_IMAGE=本地已核镜像 bash check-effects.sh` 另验十一类动作。该脚本独占同一隔离容器名，应与上面的测试串行。它在临时库导入独立测试签名，用本地文件模拟效果，不调用生产模型或发布渠道。检查受管入口无绑定、改版、重复执行及写后断连。验收报告分别记录实际被替换的宿主写者和仅参加隔离测试的动作。

全新安装使用 provision.sh 与 provision-board.sh，code/ 含 delegated.py。已完成实例迁移的服务按[委托升级与恢复](delegation.md#停用与恢复)执行。旧版一次性迁移只保留在历史提交，不回切旧写者。

## 升级与恢复

按 [Multica 升级清单](../../docs/multica-upgrade-checklist.md) 和 [腾讯升级手册](../../docs/tencent-upgrade.md) 办理。兼容检查需要获准读取源码及数据库的维护环境。

```bash
# 比较当前源码和目标提交，并核对现网所需表列
python3 -IB compatibility.py --live /opt/multica --target "$TARGET_COMMIT"

# 已安装环境的只读一致性检查
python3 -IB compatibility.py --live /opt/multica --installed
```

升级或恢复前先停止受保护写入，核在途和执行回执，按 [暂停脚本](../suspend.sql) 使旧票失效。备份并隔离演练原生表、独立 Schema、函数、触发器和权限的恢复。核对恢复点之后的实际执行，避免回退账本导致额度重复使用。

恢复前运行 [历史审计](../audit.sql)，核实变更连续性、权限和已消费回执，再审阅 [恢复脚本](../resume.sql) 的前置条件。恢复后重新检查服务与真实身份。无法证明连续性时保持暂停。凡人绑定采用当前基线加启用后留痕，启用前的历史局限不自动适用于其他项目。

[返回 Authorization Guard](../README.md)

## 292e51d 切换恢复点

腾讯 /var/backups/guard-writers.UjWuolOj 留有主库自定义格式备份、原代码和退役脚本。Vultr /var/backups/multica-backend.i0idGYPv 留有上版指针和状态。语速桥原文件分别保存在 Mac before-guard-b2c4cdf35093475b8f2fdb82b88f3d3b 和 Windows before-guard-fb02c7121e614e80921ac0afbfb40a59。恢复时先停受影响入口，对账最新变更、在途、消耗及回执，在隔离库核快照，合并后续变更并轮换凭据世代。不能证明连续性则保持停用。不得直接覆盖线上主库、重开旧写者或恢复旧票。仅看板异常时单独回退兼容的只读投影。

## 通用实例与委托切换恢复点

ec91e6c 的隔离恢复目录为 /var/backups/guard-shadow.yG1Exzvh，腾讯切换前备份为 /var/backups/guard-rekey.CoZzSpZy。先核最近变更、票据、预占、执行和独审。迁移只改活动关联键并轮换 epoch 和 challenge，批准与历史证据不变。Vultr 只读配置备份 /var/backups/refs.PD8iFYLL，Decision Service 原投影备份 /var/backups/ds-grant.vctpFej0。恢复不能复活旧实例或重置用量。

fed6539 的腾讯备份 /var/backups/guard-delegation.k3hGDagk，Vultr 网关备份 /var/backups/multica-backend.YlaVqebg。遇故障先停受影响动作，保留现行账本、触发器和权限约束。在隔离库重验变更连续性、当前授权键、停用状态、未结执行及旧凭据拒绝后再恢复。看板可单独停用。备份只供恢复核证，不直接启动旧包。

## Win-work 原生身份通路

2026-12-17 仅批准 win-work 10.207.56.2/32 到腾讯 10.207.56.3/32 的 TCP 18443 及对应回包。[两条脱敏规则](../easytier-win-guard.json)对应同一连接，按现有 EasyTier acl_v1 链安装。请求放 Win outbound 与腾讯 inbound，回复放腾讯 outbound 与 Win inbound。保留 stateful、原默认拒绝及其余链。禁止合并到同时含 Mac 或 18741 的现有规则。看板、其他端口、公网及业务权限均未放开。

- 管理源为 Win 用户 EasyTier GUI 的 config.d 当前站点 TOML 与腾讯 /etc/easytier/tencent.toml。完整配置和凭据留在宿主。分别通过独立的局域网管理连接和腾讯管理连接备份。变更前确认无活动 Run，先校验 TOML，依次重新加载腾讯 easytier 和 Win easytier-gui。重启后从解析结果中移去这对新增规则，与备份逐项相同才通过。
- Win 原生任务最初在生产目录遇到读取拒绝。将固定摘要的 check_win_identity.py、guard_writer.py、cert.pem 和 endpoint.json 安装在 D:/fanren-workspace/native-check-172。仅给实际宿主身份该独立目录的读取和执行权限。无生产密钥、任务身份文件或实时桥配置。原生 Run 内执行 `python -IB D:/fanren-workspace/native-check-172/check_win_identity.py --identity-only`。不把令牌传给其他宿主，不从 SSH 代验原生 Run。业务桥的版本、历史写者和许可仍需原岗位单独验证。
- 初测 TCP 超时。切换后 Win 原生地址完成 TLS 1.3 及端点证书校验，Win、Mac、Vultr 使用无效身份均返回 403。以闭环结果核服务与原工作区任务，不从网络通畅推定授权。
- 回退时先核在途，逐端移除本次两项，保留后续无关变更。仅当当前配置相对备份只差这两项时可复用原备份。腾讯为 /var/backups/easytier-pre-clou172.toml，Win 为 %ProgramData%/HerdrNetwork/guard172-backup/pre-clou172.toml。重载后核两端连接、Mac 和 Vultr 既有访问及 Win 拒绝。停用诊断包不影响语音桥。

2026-12-17 晚间腾讯更新 snapshot、bind 和证据规则前已核备份目录 /var/backups/guard-quality.s8QkDHqB 的数据库归档目录与服务代码。Mac 原策略位于私有配置备份 guard-review-V4qfneT8。回退先停受影响执行，保留用途次数阻断、当前用量与撤销记录，核清在途后恢复已验组件并轮换 epoch、challenge，复验连续性和旧票拒绝，禁止直接恢复旧库上线。
