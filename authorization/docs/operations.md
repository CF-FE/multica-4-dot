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
- 独立运维核验记录应在原授权之外独立保管，含经办身份、时间、原始引用与版本、已核变更范围及异议处置。先核实当前原件及启用后留痕。缺失文本无法还原且影响判定、存在未解异议或核验档案不可验证时拒绝出具。管理员维护可信来源及适用范围。仅凭 challenge 不能授权。独立岗形成判断后，运行时按已核验的绑定自动衔接，不逐笔人工插表。暂停或恢复后重新核验。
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
 (cat fixture.sql install.sql reference.sql evidence/schema.sql board_access.sql read_api.sql sources.sql effect.sql context.sql native_answer.sql native_sources.sql reply_stop.sql; python3 -IB signed_fixture.py) |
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

## 原生资格登记

**Windows 原文交付。** 先核当前触发方式能否发独立根帖。评论触发的 Run 不能发根帖，沿原实派人和原号对账后再用有根帖能力的入口。使用 Python 的 `subprocess.check_output` 取 question 的原始字节，或 `subprocess.run(..., stdout=二进制文件, check=True)` 写入本次工作区，用 Multica CLI 的 `--content-file` 交付。原题为 UTF-8、无 BOM，标题和 `AUTHZ-REQUEST/1` 之间只有 LF，无 CR 或尾部换行。避免 PowerShell 文本管道二次编码。发后核原文与候选、签发人、修订、同卡唯一性和直接答复。若原件不符，先查实际解析与答复，有歧义或结果未知只对账，不改原件或重发。

2026-12-20 修正 Win 原题输出。win-work 的 `D:/fanren-workspace/cover-guard` 和 `~/.config/authorization-guard` 两处 native_qualification.py 由 `44da46fccd0e` 更新为 `ff4ce7b24d21`（SHA-256 前缀）。两处实装文件均通过隔离字节和原 JSON 返回检查。未改绑定、判定和消费。回退时停发新题，确认相应进程空闲、版本无后续变更后，用同目录 `.cover-20261220-1411.bak` 或 `.cli-20261220-1411.bak` 后缀备份核原摘要，原子还原并复核 ACL。旧版输出可能回到 CRLF，恢复前仍需验证原始字节。

工作区原生授权按实际成员身份与当前 owner/admin 权限判断。同一主体、权限与范围下，API Token、浏览器、桌面端、CLI 和 MCP 等效，渠道仅供审计，缺失记 UNKNOWN。限定问题的唯一直接简答只覆盖原范围。原生自动绑定不追加签名、逐笔运维见证或重复确认。保留原权限限制、业务独审、撤销重验和额度。普通成员与 Agent 须另有有效委托。

本期覆盖工作区可见项目的 L2 `qualification.register` 及策略表中的 external_effect 动作。前者只登记资格，后者必须由对应写者消费，media.publish 按 L3 执行。首次启用时已有专用绑定的卡仍走原入口。P023 的 `representative.register` 已完成，禁止迁入或重发。原生问答走已有服务的 `/v2/authorization`，无新增公网入口。只有实际在办卡的当前受派 Agent 使用原生 Run。普通连接与 G8 无此写入能力。

Guard 服务 code 目录需 guard_writer.py 核执行号。客户端同一目录部署 native_qualification.py、policy.py、reply_client.py、semantic.py、semantic.json、guard_writer.py、endpoint.json 与经核验的 cert.pem，另带 decision_loop 的 __init__、checkpoint、decision 模块。在有效 Run 内使用以下命令，变量来自原任务。question 仅输出待提问原文，须先核范围，按原任务发送一次。FROM 和 UNTIL 是 UTC 整秒，例如 2026-12-17T12:00:00Z，明确无截止才填 null。USES 是明确的正整数次数。PURPOSE 为可读用途码，限字母数字、点、短横线和下划线。不可借用途码变体重发许可。

```bash
python3 -IB native_qualification.py question "$SHA" "$PURPOSE" --terms "$REVIEWER" "$USES" "$FROM" "$UNTIL"
# 原卡 owner/admin 对唯一原问题直接明确同意后才绑定，允许自然简答
python3 -IB native_qualification.py bind "$SHA" "$PURPOSE"
# 指定独审在同卡独立完成业务核实后，执行者使用原业务请求 ID
python3 -IB native_qualification.py register "$SHA" "$PURPOSE" --intent "$REQUEST" --review "$COMMENT" "$RAW_SHA"
python3 -IB native_qualification.py receipt "$SHA" "$PURPOSE" --intent "$REQUEST"
```

外部写者用 `question auto "$PURPOSE" --action "$ACTION" --subjects "$FILE" --terms "$REVIEWER" "$USES" "$FROM" "$UNTIL"` 生成问题。FILE 是实际受管写者的非敏感 subject 数组，含 operation_id、resource、version 及该写者实际使用的其他字段。仅可使用已核准在原卡呈现的资料，禁止放入密钥或私密正文。操作列表必须与写者生成内容一致，最多 64 个。只有明确单一候选 B 的样板或封面采用可在生成时加 `--option-b`。沿原题直接回「采用 B」只覆盖该采用动作。登记、领用、后续生产及发布均不继承。沿相同参数去掉 terms 和 option-b 调 bind。真实写者按原执行号验权。凭同一清单和执行号用 receipt 的 --intent 对账，writer_returned 只表示写者返回。

bind 按原卡、动作、对象和用途取唯一 AUTHZ-REQUEST/1 及直接答复，从主库取原生作者与成员角色。原生工作区成员记录须早于答复，首次绑定及执行前核当前权限。没有历史角色时间线时不推断过去角色。回复来源 actor_source 可缺。原件须未删除、未改版。歧义和附加条件交经办核原件，禁止截取肯定词。bound 和 unchanged 均未签票。指定独审核准时，在其本人 Run 发原生注记，内容为 `/note`、两个换行及 `QUALIFICATION-REVIEW/1 ` 加服务返回的 review_digest，保留原始字节摘要。Run 必须已完成。独审异议先停，禁止用格式正确代替实际独审。

登记先读回执，按原请求、范围和候选生成稳定执行号。同号 unknown、未消费、在途先对账，不另选号。签票和消费重验原件、角色、独审、留痕及限额。明确停用可由原批准人、执行者或审核人在原卡发 AUTHZ-STOP/1 或 AUTHZ-PAUSE/1。变更、撤销、触发器断链或成员移除须核在途及旧票，禁止改原答复重置次数。

**部署和恢复**　用已核本地镜像执行 `PG_IMAGE=镜像ID bash check-native-sources.sh`，只用隔离容器。升级前核实无在途，备份两个 Schema、函数定义、权限、触发器、运行目录及授权和用量快照。停 Guard 后用 `python3 -IB upgrade_sources.py` 生成 SQL，管理员以 psql -X -v ON_ERROR_STOP=1 事务执行。首次经批准启用工作区时在提交前以管理员身份 RESET ROLE 后执行 `SELECT guard_evidence.enable_native('工作区UUID');`。不逐笔建触发器。首次绑定建基线时短暂锁评论表，遇写入冲突返回 busy，沿原请求稍后复核。正常消费复用增量留痕并复查本卡同目标问题。升级后核 compatibility.py、触发器指纹、历史额度、实际拒绝和回执。回退先停受影响入口，冻结新绑定、轮换 epoch 并核在途，再恢复备份代码和对应函数。保留原件、留痕与已用额度，不能覆盖业务库或重新启用旧票。

### 旧作答提醒触发误报

仅适用于 L2 原生自动绑定的 external_effect。原批准成员在本次根问题之前发出的通知，若仅要求中止作答提醒，可在核清原文和当时处置后按本次 scope 澄清。原通知须保留在原始基线且未编辑，独立提醒短句须符合 [notice_clarified](../install.sql) 的约束。实际停办、混合指令、对授权题的答复、含糊通知或其他未决信号仍阻断。不得改帖凑格式。

1. 原成员确认本人原意后，在原通知下直接回复第一份注记。摘要取原评论完整 UTF-8 字节的 SHA-256 小写十六进制。以下两份原件均用 LF，无 BOM、CR 和末尾换行。

```text
/note

AUTHZ-NOTICE-ONLY/1 <scope> <原通知UUID> <摘要>
原指令仅针对作答提醒，不涉及业务执行或授权变更。
```

2. 原指定独审人在注记之后启动新的同卡 Run，独立查原文、前后处置、根题及直接答复。只有确认确属提醒才由本人留下第二份注记。有异议或无法判清则回报缺项。

```text
/note

AUTHZ-NOTICE-REVIEW/1 <scope> <原通知UUID> <摘要> <成员注记UUID>
```

3. 等独审 Run 正常完成，按原号核每条 `signal_pending`、资格回执和余额。原通知及两份注记保留原文与事件，编辑或删除后重新阻断。仅消除本次范围内对应提醒的误报，另行完成业务独审、验权与实际结果读回。

升级沿上节备份及恢复步骤。在已安装原生来源的实例上以 `python3 -IB upgrade_notice.py` 生成仅更新两函数的事务，按上节执行。存在有效未消费票或已有信号判断改变时事务拒绝提交。回退须先恢复旧 signal_pending 再移除无依赖的新函数，保留原账。

2026-12-20 腾讯部署经隔离 52 项回归，切换前后 11 个授权范围、历史信号判断及用量一致。备份位于主机 `/var/backups/guard-notice.1cwveeTD`。在 [CLOU-180 原通知](http://10.207.56.3:3000/cloud-work/issues/CLOU-180#comment-01a29211-1f04-763e-a51b-1c4ea07021e3) 实测，升级及仅补成员注记时仍阻断，[独审注记](http://10.207.56.3:3000/cloud-work/issues/CLOU-180#comment-01a2924a-0217-7862-a615-c1cf5e784461)所属 Run 完成后原信号保留且不再阻断，核查时消费为零。

### 单次内部台本冻结的逐条核证

仅用于原生 L2、单次 `artifact.freeze`、`internal_script_freeze`。保留全部 journal 事件。复核原卡全文、上下文、权限、时间、直接答复及实际处置，分清条件句和其他支路的限制。真实停办、混合指令、争议、范围不明一律保留阻断。不得根据命中词自动生成通过清单。此机制不处理录音、领用、发布或其他授权。

1. 原批准成员逐条核清，按事件号严格升序列出序号、原帖 UUID、原文 UTF-8 SHA-256、分类。条件说明用 `condition`，原题之前的无关范围用 `other`。每行一件，最多 64 件。用 LF，无尾换行。

```text
/note

AUTHZ-SCOPE-CHECK/1 <scope> <execution>
<seq> <comment_id> <sha256> <condition 或 other>
```

2. 管理员按本次获准范围锁定已逐项核过的清单。沿上节备份、演练及停新流程，用 `python3 -IB upgrade_notice.py --reviewed-note "$FILE"` 生成事务，核完再应用。原范围只登记一次完整清单摘要。部署前后逐事件比较，任何状态变化都拒绝提交。未指定文件的升级不会登记清单。
3. 原批准成员在同卡发上述独立根注记。原指定独审人须在其后以本人独立 Run 核全部原件和未决异议。全部符合才直接回复该注记。正文为 `/note`、两个 LF、`AUTHZ-SCOPE-REVIEW/1 <scope> <成员注记UUID> <成员注记全文SHA256>`。该 Run 核实完成后逐条查 `signal_pending`。任一原件变更、后续信号、正式停令或证据不完整仍阻断对应项。资格独审另按原协议办理。
4. 回退先停新、核有效票和在途，恢复原 `signal_pending`，保留清单、原帖、票据及已耗账。不得用数据库备份覆盖新业务记录。2026-12-21 腾讯升级前后 12 个范围、26 笔消费不变。仅发成员注记后 43 项全部仍阻断。

**现场核验。** [成员清单](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298b3-c421-7dde-9be8-de7ca70398fd)含 32 条条件说明和 11 条其他范围记录。[原指定独审人核证](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298b8-7d36-71a1-9c97-a36cf6de45a2)并正常结束后，原 F 范围仍有 43 条记录，待核降至 0，当时未出票或消费。[独立资格回证](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298b8-9292-75e9-a81f-fa7aa5fa4f69)单独存证。原始限制对其他动作继续有效。仅核对该清单涉及的同一批原件，不把其他卡、其他动作或新事件并入旧清单。

**已耗后的指定补核。** 本次仅限 [3096 原题](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298ed-1ec4-71e1-8ec9-07d3c55cbf80)与 [3097 直接答复](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298ee-5ef6-78e1-ab04-35f17c7776bb)。复核两条原文、父链和处置，存在疑点或实际停令则停。校验原 F 已耗、原执行及同任务写回、原清单仍在。按上节演练和停新后，运行 `python3 -IB upgrade_notice.py` 生成事务，不传 `--reviewed-note`。两条新增清单按原格式升序列为 condition，全文 SHA-256 固定为 `73c9f64a65939db8b9e979ffd432fb789b4f0cda3dc6b4ea4eebf32f3b0c9c47`。成员核证和原独审两者必须齐备。对照原 43 条与其他范围，只有这两条可从待核变为已核。原文变更或写回缺失时两条均须阻断。后续信号按各自原号处理。已耗额度不恢复。回退须保留原账，恢复上一版函数并核实两条恢复阻断。

隔离测试用 `python3 -B test_spent_notice.py` 生成只供空白临时 PostgreSQL 库的合成事务，末尾回滚。禁止把合成事务用于业务库。

2026-12-21 腾讯按上述两条原件实施。备份及恢复演练位置 `/var/backups/guard-recheck.sQ8PgPwX`。影子库初测发现整行读取超出原列权限，改用既有列权限核摘要，未加权限。迁移前后原有事件判断一致。[成员注记](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298fa-35fc-71c6-a24a-b620a662b15f)后两项仍待核。首次独审批次父帖不匹配，按原注记根定向触发一次，[原指定独审人回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a298fd-445c-70a9-9e47-757e8893602b)完成后共保留 45 条原始信号，待核 0。原冻结实耗及回报各一次，未重签或恢复额度。隔离恢复容器已撤下。随后[另一条记录](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a2990b-4be6-7de2-a4ea-b1bb60176d59)产生新信号 3108，仍阻断当前核验。不得用上述两条核证覆盖后续事件。

### 已耗单次内部冻结的新增说明

先沿[绿色通道](../../docs/v3/project-collaboration-proposal.md#guard-绿色通道)查现状。仅支持原生单次内部冻结在原任务已耗并写回后，原经办在其他支路发布的未修改说明。公子的后续委托限本次冻结范围内的同类误报。其他对象另核权源，不跨执行复用。信号捕获保持原样。

1. 管理员核原冻结帖、原执行、写回、审批及独审资格，按原范围和执行号仅取仍待核的事件。逐条核原文、父链、作者、时间和完整意图。真实停令、混合意图、结构化标记、原题下回复、歧义及规则未覆盖的措辞仍阻断。初筛不能代签。
2. 原批准成员将核实无关的同批清单作为原卡根注记。前两行为 `/note` 和空行，第三行为 `AUTHZ-SPENT-CHECK/1 SCOPE EXECUTION`，其后每行 `SEQ COMMENT_UUID SHA256 context`。按事件号升序列 1 至 64 条，摘要取原文 UTF-8 字节，清单无末尾换行。原独审另核整批，直接回复同样的注记头和 `AUTHZ-SPENT-REVIEW/1 SCOPE MEMBER_NOTE_UUID PIN`，PIN 为完整清单摘要。不得为已签批次追加行。
3. 首次安装按上节备份、隔离恢复、核在途和无参数升级。已有机制只需管理员用 `python3 -IB upgrade_notice.py --spent-note FILE --member-note-id MEMBER_UUID --review-note-id REVIEW_UUID` 生成核证事务，复核后沿原入口执行。一次核准整批，重复同证读回，交叉或异证拒绝。任一原件改变整批失效。新事件只核新增项。写入结果不明先按原号查。
4. 复查原帖、Guard 当前性、原账、其余未决和实际后续动作。原冻结已耗，不再签票或执行。回退先停用新增判断，恢复备份中的原判定函数，复验新批恢复阻断，保留事件、双核和消费账。

2026-12-21 腾讯主库先备份到 `/var/backups/guard-spent.JdIgTk2r` 并隔离恢复。影子库核重复登记及一行变更整批失效，演练容器已回收。现场沿 [3108、3112 成员清单](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29917-31ac-7709-a25c-cb68e4adae4b)与[原独审回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-177#comment-01a29918-d031-70f7-87ce-bfcde1e140b6)核证。47 条信号保留，待核 2 → 0。原执行 `9075a47b-e8cb-5e2b-9fbb-814edc1d72c2` 实耗仍为一次，23:09 核原冻结回执匹配。

### 独审报告触发误报

先停相关动作，核原卡、原文、角色、源修订、时间、真实意愿与原号账。保留原始 journal，按 `release_guard.signal_pending(j)` 判每条信号是否仍阻断。没有有效澄清时维持阻断，不能靠编辑、删帖、换号或重发许可处理。

仅原生自动绑定的原独审人可澄清自己的未编辑取证范围说明。独审人核实本人没有表达或转达任何停办意见后，在同卡另一次真实 Run 发表原生注记，正文为 `/note`、两个换行、`AUTHZ-STATUS-ONLY/1 原报告UUID 原报告UTF8全文SHA256`。只引用评论原文，不对渲染后的 Markdown 计算摘要。等该 Run 正常完成再复核。同一独审人在该 Run 内的后续回件如再次提到核查范围，须同父帖、同时引用原报告与澄清注记 ID，且正文不含独立停办指令。其他回件不能沿用这项澄清。后续绑定重新采集同一原件时，只有基线影像与当前原件逐项一致，且仍符合本次绑定的独审人和澄清条件，才可复用。原帖或澄清发生修改、删除，相关判断重新阻断。批准人在独立取证说明中逐字引用同一状态说明时，还须有匹配的原件号、摘要和后续原作者澄清。直接答复授权问题、实际暂停撤销、混合指令、身份不符或其他未决信号不适用。

澄清只处理对应误报，不能替代独立审核。核对每个动作的来源、原额度、旧票和已消费记录后再从原号重验。授权问题须分开发独立根帖，避免客户端把回复挂到共同根帖。

## 独立核源与自动关联

以下为既有 registration_proof 专项流程。

1. 经办人关联原问题、实际答复、原生有权账号和同版对象。独立岗核原件、时序、范围与撤销，管理员在受信绑定的 registration_proof 指向审核过的原生 verification 评论，以 anchors 固定作者和原文摘要。既有批准依据可复用，原件换版或更改范围再核。不能凭聊天转述、连接身份、模型自报或任意见证自动签发。
2. 当前负责人沿受管入口预检，核同版独审及其后实际采用。仅在没有实质未决异议时留 AUTHZ-NO-OBJECTION/1 注记，沿实际父帖并保留原字节。其他新评论改变挑战时重新核异议。核查挑战不能授予执行权。
3. Guard 复核原生权限、核源岗独立性、原件及 Run、审批范围、时效、余额和变更完整性。prepare 在同一事务按 scope、epoch、challenge、changes、refs 保存核验记录和短票。只读请求不落账。consume 锁定对应记录并重验，成功才消费。无需逐笔写表或在原生 Run 内等待管理员。同号重放只查账。过期未用票若更换 Run，须重验新挑战，只允许替换 clearance，其他证据、范围与代次保持不变，旧票不复活。
4. 更正或撤销时先暂停原授权、处置在途、核查独立原件和失效票，保留原核验历史。禁止靠删除单条核验记录撤销许可。失联、超时、不可读均不推定未消费。仅在原生实时核权、留痕完整且同范围没有票和登记时返回 not_registered，云端缺记录仍为 UNKNOWN。

升级先核空闲、备份和数据库恢复。停 Guard 写者后用 python3 -IB upgrade_attestation.py 生成事务 SQL，经部署管理员 psql -X -v ON_ERROR_STOP=1 执行，实际脚本不读取凭据。迁移去掉 evidence_id 的单列唯一约束，保留复合主键，替换 snapshot、bind、receipt。服务和客户端同批恢复，核原有凭据失效、登记总数与原号回读。回退先停写、新旧核验记录对账并保留全部历史。已有同一来源多次核验时不能重建单列唯一约束，保持暂停，向前修复，勿覆盖当前账本。

## 答复意图与回程

在原任务执行环境运行 `python3 -IB native_qualification.py intent 场景 原答复UUID` 可核对原卡直接问答。执行任务和签发身份分开。只返回判断、范围、修订和摘要。调用方必须校验已知原问题及用途。单独调用诊断不改变授权。只在语义复杂且当前岗位有项目访问权时，使用现有 Decision Service v1 choice、recall=skip。没有同项目 DECISION_AGENT_TOKEN、不能安全提交完整问答、服务拒绝或答复变化时保留未知。稳定请求号按原件与场景生成，重复请求沿原号取结果。Decision Service 结果只作经办建议，不能替代实际独审、触发业务写入或恢复许可。

| 场景 | 实际消费位置 | 限制 |
| --- | --- | --- |
| approval | Guard bind_source 取原卡直接答复并保存来源，独审后再由写者消费 | 「可以，按你的建议执行」限定原范围。附加条件不得截断 |
| choice | decision_loop.reply choice 记录候选及原始引用，--read 重核 | 仅选项，禁止自动执行 |
| adoption | sample.adopt 跨宿主挑战或 cover.adopt 受管执行号 | 候选必须与问题、对象和版本对应。真实宿主覆盖查入口矩阵 |
| feedback | decision_loop.reply feedback 记录原件并可复核 | 「完整，清晰」只记反馈，不宣告整集通过 |
| stop | 原生评论变更触发留痕，Guard 在签票与消费时阻止暂停、撤销和冲突 | 「可以，但先不要执行」暂停。同号核在途，不自动重批 |
| continuation | cover-cycle inspect SOURCE --continuation ANSWER_UUID | 封面仅核原账。decision_loop.reply continuation 按下文处理明确约定的后续动作 |

选择与反馈使用 `python -m decision_loop.reply choice --issue 原卡 --checkpoint 稳定检查点`，反馈改用 feedback。Mac 已部署入口为 `python3 -IB ~/.config/authorization-guard/decision_loop/reply.py`，参数相同。标准输入为 question_id、answer_id、question_revision、answer_revision、question_sha、answer_sha 六字段 JSON。摘要按原始 UTF-8 计算。--read 重新核对原件与检查点。使用现有岗位配置及私有检查点，旧决策恢复命令保持原用途。

隔离验证调用 `python3 -IB test_semantic.py` 和在仓库根执行 `../decision-service/.venv/bin/python -IB authorization/test_semantic_contract.py`。后者使用真实应用路由和临时库，模拟模型供应商。新授权及六类原生问答的 PostgreSQL 联测需相邻 decision_loop 与 deployment/fanren-audio/qualification 目录，沿 check-native-sources.sh 运行。

### 原题和修订

- 原题明确展示 B、A 时，第二种是 A。多候选可在问题末尾单独一行冻结展示顺序，例如 `CANDIDATES/1 [{"id":"warm-v2","label":"B","name":"温暖"},{"id":"dry-v1","label":"A","name":"干净"}]`。经办人生成，答复者无需书写结构。标签、名称或序号命中多个候选、重复 ID、越界均不能自动落账。选择不签发许可。
- “完整，但不清晰”记录 mixed 和两项原意。条件另标 conditional，细节依原文摘要核证。复杂表达仅给建议。原文改动后按连续修订重新核对，旧版留证。新候选问题必须先于其答复。仅认已留痕的连续同源编辑，历史断档拒绝推断，绑定后的变更不得自动续权。
- 新原生自动绑定的批准人可在原问题或原批准下直接回复暂停或撤销。主责在当前原生 Run 用 `python3 -IB native_qualification.py stop-receipt 原回复UUID` 读状态、原 scope、首次同类事件号及已提交数。写入点是原评论事务。回执仅供对账，无回执、错绑或其他停止信号须核原件与在途，不批量撤销、不重试消费。静态历史授权仍按原有安全停用规则。
- “可以，先核对再处理”先核既有回执。检查点入口 continuation 输入 `{"prior_kind":"feedback","prior":{...},"reply":{...}}`，两个对象各含上述六字段，prior_kind 也可为 choice。新问题直接回复原答复。验证既有回执和当前修订后保存 receipt_checked，重跑同号，条件不明留待核实。任何后续业务写入仍独立验权。

升级以 upgrade_sources.py 同事务装载修订记录、现有 capture 更新及精确撤销函数。仅记录变更摘要、版本、时间与连续性，保留原件在 Multica。回退先停写、核未结、保持撤销和日志连续，不还原旧额度或删除修订表。

### 条件满足后续办

复用原生 Run 和原检查点。限当前项目负责人在主责 Run 内处理已明确约定、具独立有效授权及独审的动作。只问查账的原问题、历史 P023、Mailbox 任务和任意外部命令均不适用。G8 不代办，T5 仍由 Worker 独写。已有明确许可和原件时不重复提问。没有可机器核验的动作约定时，沿已有授权由原执行人办理，禁止拼接原话补造接续指令。

1. 在需约定后续动作时，由主责在对应选择或反馈回件下生成问题。运行 `python3 -IB ~/.config/authorization-guard/decision_loop/reply.py continuation --issue 原卡 --checkpoint 原检查点 --plan`，仅输出问题。输入 JSON 含 prior_kind、prior 及 plan。prior 为上节六字段，plan 必须且只能含以下字段。公子按原问题简答即可。
   - 资格登记 action 为 qualification.register。其他固定写者见下表。scope、candidate、purpose 取自原生授权。candidate 为同版 SHA-256。
   - intent 是该动作原业务 UUID，跨班和重试不换。review、review_sha 为具名独审评论 UUID 和正文原始摘要。prior 是已核选择或反馈的 operation_id。
   - choice 的稳定候选 ID 须等于 candidate。feedback 原题为“候选 <candidate> 的验收反馈如何？”，必须全部正向。混合、负面、条件未落实或错版不接续。
2. 主责收到原生答复后用同一命令去掉 --plan，输入 prior_kind、prior、reply。CLI 从原帖取 CONTINUE/1，核模板、前置及修订。普通查询至 receipt_checked 截止。仅复核已落账检查点加 --read，不触发登记。变更后的动作问题停下核对，不能靠改帖替换原动作。
3. 受管入口先读原号，准备与消费前核原卡主责、Run、前置和条件，消费按 Guard 票据及最新留痕重验。登记核 registered，其他动作复验实际结果后才交负责人核收。pending 或结果未知先对账，原号重入只补缺失环节，不换号重派。回帖不能代替负责人验收。
4. 客户端故障暂停自动续办。恢复匹配版 reply.py、reply_client.py、native_qualification.py，先查原登记回执与原卡。禁止重置 Guard 或检查点。此路径由原生主责任务调用，不新增监听进程。

### 受管写者及最终回程

资格登记保留原业务 UUID。下列四种动作的 intent 用实际写者按 subject 和项目生成的 execution UUID，candidate 为授权原件中的候选摘要。生成计划及续办均在标准输入顶层另传 inputs。程序将其规范化摘要写入 CONTINUE/1，禁止在评论附本机路径、访问令牌或票据。不可从留言载入命令、模块或写者地址。--plan 仅生成原题。--read 仅读原检查点。没有明确下一步不写业务。

| action | inputs 必需字段 | 复核效果 |
| --- | --- | --- |
| artifact.freeze | parent、attachment、sha、version，可另给 attachment_comment | 当前触发须为已授权冻结父帖，核附件、版本及唯一冻结评论 |
| sample.adopt | issue、release、owner_comment | 仅现行包及既有签认，保留协调员交接和 Win 挑战，复读 already_applied 与索引 |
| cover.adopt | episode、version、comment、asset、previous_index，首次为 null | 仅 Windows 固定索引入口，核原 PNG、前版、批准与独审 ID |
| episode.accept | state、evidence | 仅本机既有可信状态文件，沿受管验收事务落账并重验成品摘要和终态 |

除冻结父帖外，当前触发须为接续答复。原生路由先核当前项目负责人和执行 Run，实际写者再核 scope、执行号、独审及前置。Guard 已提交而未确认结果只查同号。committed、writer_returned 都不能代替业务完成。未证实结果不发成功回件。已证实效果但报告丢失只补 Guard 报告。不可跨渠道代发，不接管 T5。

1. 主责本人执行直接复用本 Run，无需再次提及自己。writer-result 是实际效果的证据，awaiting_review 时由负责人在同一 Run 对照原件作判断。缺权限、换任或线程不匹配时停止该段，按原号交接，不伪造原签名。
2. 用同一 issue、checkpoint 和 continuation，附加 `--recover 执行UUID --review`。标准输入为负责人亲自核实的 JSON，字段为 execution、result_id（原结果评论）、scope、conclusion、missing、next。没有缺项时明确写无。只允许当前负责人，不能由调用方填报身份。lead-review 实际读回后自动沿原帖发送 lead-return，核 returned 与 comment_id。核收允许报告未通过，不能用写者成功代替质量结论。
3. 丢响应或跨班仅传 `--recover 执行UUID`，复核原帖与绑定的 Run，不调用写者。允许原触发、已核结果或审核评论下的原生续办。已认领而无法确认的发送保留 pending，人工先核原帖，不重发。纯历史 qualification-return 存在时沿原回执复核。

### 跨岗接续与核收

1. 当前项目负责人沿同一原卡和检查点生成上述计划。仅跨岗时追加 plan.specialist，取当前承办 Agent UUID。原生许可、独审及执行号须已绑定该岗。提交续办时复用原 inputs。只在原请求明确约定、当前条件仍成立且无在途时发送 NATIVE-HANDOFF/1。已有执行岗在途先核原号，未交接待空闲再沿原检查点续办。
2. 承办岗收到原生直接委派后，在本机任务环境运行 `python3 -IB ~/.config/authorization-guard/decision_loop/reply.py continuation --issue 原卡 --checkpoint 执行UUID --delegated`，无需另填原件。Windows 使用本机受管 Python 和用户配置目录。程序核原问题、答复、委派来源、当前主责与动作后才调用固定写者。不得把令牌、本机路径、票据或敏感正文放入 inputs。
3. cover.claim 用 source、dispatch 和 Mac release 摘要，只领 layout。跨岗 cover.adopt 沿上表。recording.produce 和 recording.rework 用 issue、slot、release、dispatch、window、owner_run 及父领用的 claim_execution、claim_scope、claim_review、claim_review_sha、claim_candidate、claim_purpose。父领用是同一任务内的独立授权动作，不单独派发。窗口失效或已领未出件先对账。
4. 效果复核后由执行岗自动具名交还 SPECIALIST-RESULT/1。负责人沿原计划的 issue 和 checkpoint，运行 continuation 加 `--receive 结果评论UUID`，核实后加 `--review` 输入上述六字段。程序核原派发摘要与回执，读回 LEAD-REVIEW/1 后沿结果线程提及原答复人并读回 LEAD-RETURN/1。returned 表示原帖有回程，收件人是否已阅另核。仅补回程去掉 --review。换任、原检查点缺失、归属不符或投递不明先查原帖，禁止改号重做。T5 仍由 Worker 独写。
