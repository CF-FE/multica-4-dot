# ADR-009 从零部署与首单验收

部署完成的标志是：目标项目的一张原卡收到回件后，实际承办人的 Run 能查到原请求，跟进已在途的项，只办理已授权且确实缺失的项；下游能从原卡找到产物并核收。

| 起点 | 从哪里开始 |
|---|---|
| 新服务器、新工作区 | 从第 1 步安装 Multica。首套只需一台服务器和一个能领单的 Agent 宿主，两者可以同机。 |
| 已有 Multica，要接入另一个工作区或项目 | 从第 2 步核对目标实例、工作区与岗位。已有同名 Skill 按第 3 步更新原对象。 |
| 同一工作区，只换执行机器 | 配置新宿主的 CLI、Agent 和 Daemon，核到新心跳后复用原岗位与 Skill。先核原宿主在途，再将目标工作交给新宿主，直接做第 4、5 步。 |
| 需要工作区自动接入、请示转达及签收回报 | 新环境先完成第 1–3 步，再按 [T5.6 从零部署与首单验收](t5-workspace-from-scratch.md) 安装三个服务和 Worker。已有原生环境可直接进入分册。 |

本手册以 Multica 服务端和 CLI **v0.14.2**、协作仓库 **83aab75** 为复现基线。服务器承载原卡、状态和原生触发。只读 Loop 随 Skill 在承办人所在宿主运行。T5.6 另由工作区级 Worker 转达已核证的标准决定。原生接续、决定签收和业务交付分别验收。各地使用自己的账号、授权和业务原账。命令使用 Bash，变量在同一终端内沿用。Windows 执行端可用 Git Bash，解释器选用宿主实装的 Python。[ADR-009](../decisions/009-native-continuation-and-shadow-checkpoint.md) · [已部署环境的验收记录](../tencent-upgrade.md#2026-12-09-v0142-升级回执)

## 1. 在新服务器启动 Multica

服务器准备 Git、Docker Engine、Compose v2、OpenSSL 和 curl。确认 Docker 可运行且有空间持久保存 PostgreSQL、附件和备份。以下是**空目录首次安装**的单机例子，默认只绑定本机 3000 和 8080。已有实例应使用自己的部署目录、Compose 项目名、卷和原配置。[上游自托管手册](https://github.com/multica-ai/multica/blob/v0.14.2/SELF_HOSTING.md)

```bash
git clone --branch v0.14.2 --depth 1 https://github.com/multica-ai/multica.git multica-server
cd multica-server
git rev-parse HEAD   # f496e547c504969b17d565783910449a5c1535f5
docker compose version

# 仅首次生成。已有 .env 时此代码块退出，避免覆盖现有密钥。
(
  set -euC
  umask 077
  test ! -e .env
  {
    echo 'MULTICA_IMAGE_TAG=v0.14.2'
    printf 'JWT_SECRET=%s\n' "$(openssl rand -hex 32)"
    printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)"
  } > .env
) &&
docker compose -p multica -f docker-compose.selfhost.yml config --quiet &&
docker compose -p multica -f docker-compose.selfhost.yml pull &&
docker compose -p multica -f docker-compose.selfhost.yml up -d
```

等服务启动后运行：

```bash
docker compose -p multica -f docker-compose.selfhost.yml ps
curl -fsS http://127.0.0.1:8080/readyz
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/
```

通过条件为 PostgreSQL 健康、API 的 `status`、`checks.db`、`checks.migrations` 均为 `ok`，Web 返回 200。在浏览器登录并创建目标工作区。单机首次测试可按上游说明从后台日志取得本次邮箱验证码；长期实例配置邮件验证。若浏览器或 Daemon 在另一台机器，先配置它们能访问的 HTTPS 入口、WebSocket 转发及对应的 `FRONTEND_ORIGIN`、`CORS_ALLOWED_ORIGINS` 和 `MULTICA_APP_URL`，再从执行宿主核上述入口。单域与双域代理的具体配置见[上游网络部署示例](https://github.com/multica-ai/multica/blob/v0.14.2/SELF_HOSTING_ADVANCED.md#lan--non-localhost-access)。

## 2. 接入执行宿主、项目和岗位

在**执行宿主**安装对应操作系统和架构的 Multica CLI、一个已登录且可工作的 Agent CLI，以及 Python 3.11 或以上。部署操作端还用到 Git、jq、zip 和 unzip。要复现本基线，可从 [v0.14.2 Release](https://github.com/multica-ai/multica/releases/tag/v0.14.2) 取对应平台二进制，并核对发行校验值。

```bash
multica version
python3 --version
# 以下 localhost 适用于同机；跨机时替换成实际可达的 API 和 Web 地址。
API_ORIGIN=http://localhost:8080
WEB_ORIGIN=http://localhost:3000
PROFILE=adr009-pilot
multica --profile "$PROFILE" setup self-host --server-url "$API_ORIGIN" --app-url "$WEB_ORIGIN"
multica --profile "$PROFILE" auth status
multica --profile "$PROFILE" workspace list --output json
multica --profile "$PROFILE" daemon status --output json
```

在返回的工作区中选定目标，例如用 `read -r -p '目标工作区 UUID: ' WS_ID` 输入其实际 UUID。以下 `mc` 是操作端 Bash 函数，显式绑定 profile 和工作区。新终端需重新设置。进入 **Agent Run** 后改用该 Run 注入的 `MULTICA_CLI_PATH` 和身份。

```bash
mc() { multica --profile "$PROFILE" --workspace-id "${WS_ID:?请设置目标工作区 UUID}" "$@"; }
mc runtime list --output json
mc agent list --output json
mc project list --output json
```

在 Web 创建或选定项目，指定主责和验收人；创建或选择一个绑定目标 runtime 的执行岗位，记下 `PROJECT_ID` 和 `AGENT_ID`。也可使用 `mc project create --help` 和 `mc agent create --help` 按目标权限配置。确认 runtime 在线、心跳属于新宿主，Agent 能读取测试原卡和所需产物、在指定工作区执行并回件。只有原委托要求独审时才配独立复核人。若复刻两队模式，再核 `mc squad briefs <小队ID> --output json` 中每个成员实际收到的职责。[宿主身份与权限](../../skills/multica-backend/references/access.md) · [小队配置](../squad-specialization.md)

## 3. 发布协作 Skill 并读回

在部署操作端另取本仓库。从这一步起，命令的工作目录为 **multica-4-dot 仓库根目录**。以下只使用 Git 中已跟踪的制品，全新克隆也可以执行。

```bash
git clone https://github.com/CF-FE/multica-4-dot.git
cd multica-4-dot
git checkout --detach 83aab7523b3db089486befad56d179f4c43b3f9b
python3 -B skills/workspace-coordination/scripts/preview_continuation.py \
  tests/fixtures/continuation_preview/handoff.json
```

以上固定检出仅用于全新部署副本。保留当前手册所在检出，避免切到早期代码后找不到文档。样例应得到 `action=continue_missing`、`reason=verified_not_accepted` 和来源引用。先将可发行的 Skill 文件导出到独立目录。

```bash
stage=$(mktemp -d)
git archive HEAD:skills/workspace-coordination | tar -x -C "$stage"
```

检查并编辑 `$stage/SKILL.md` 及 `$stage/references/`。将现任协调员、项目授权、允许发送的回程和宿主路径换成目标环境的实际配置。特别核对原资料中 `cloud-work`、Mike、G8、`mac-work` 登记器和 `win-work` 入口的适用性；只给新岗位写入当地已授权的职责。保留原卡回件步骤和 `scripts/` 的相对位置。

```bash
archive_dir=$(mktemp -d)
archive="$archive_dir/workspace-coordination.zip"
(cd "$stage" && zip -qr "$archive" SKILL.md references scripts)
unzip -t "$archive"
mc skill list --output json
```

**目标工作区首次新增**时执行下列命令，保存导入回执。若目标已有同名 Skill，则从 `skill get --with-content` 保存原值，按最新 revision 更新改动的附件和正文，并保留目标现有内容与挂载；操作见[原 ID 更新及回退步骤](../../deployment/continuation-preview/README.md#发布及读回)。

```bash
mc skill import --file "$archive" --on-conflict fail --output json > "$archive_dir/import.json"
cat "$archive_dir/import.json"
```

将 `SKILL_ID` 设为返回的目标 Skill UUID，挂到第 2 步确定的承办岗位。以下脚本核对正文、每份附件的相对路径和内容；最后一条读回岗位的启用状态。

```bash
mc skill get "${SKILL_ID:?请设置目标 Skill UUID}" --with-content --output json > "$archive_dir/online.json"
python3 - "$stage" "$archive_dir/online.json" <<'PY'
from pathlib import Path
import json, sys
root, receipt = map(Path, sys.argv[1:])
online = json.loads(receipt.read_text(encoding="utf-8"))
files = {f["path"]: f["content"] for f in online["files"]}
for path in root.rglob("*"):
    if path.is_file():
        name = path.relative_to(root).as_posix()
        actual = online["content"] if name == "SKILL.md" else files[name]
        if actual != path.read_text(encoding="utf-8"):
            sys.exit(f"内容不一致: {name}")
print("正文与待发布附件已读回")
PY
mc agent skills add "${AGENT_ID:?请设置目标岗位 UUID}" --skill-ids "$SKILL_ID"
mc agent skills list "$AGENT_ID" --output json
```

在承办岗位的原指令中放一条触发说明，使下一次 Run 知道何时用它。可按本岗位职责调整：

> 收到原卡回件或跨 Run 接手时，先查同一请求的产物、授权和在途。原件足够就直接续办；部分件、冲突或多个余项需要逐项核对时，从当次挂载的 workspace-coordination 运行只读预览。实际动作沿原执行入口办理，结果回原线程交给指定人。

## 4. 接当地的一类回执

选一项有权威查询入口的工作，例如“候选包已交，送指定人独审”。目标项目首先要能回答：原请求是哪一条、谁可办理、哪里能读到当前候选、哪里能确认已受理或已有 Run、谁签收。首单可以由承办人从原件整理一次 JSON 快照；相同工作重复出现后，再把读取和转换放进本项目适配器。

以[完整快照样例](../../tests/fixtures/continuation_preview/handoff.json)为起点，将 `scope` 换为目标实例、工作区、项目和原卡，填写本次 `cutoff`、原委托、`target`、当前授权及下游 `readback`。每份证据的 `binding` 和引用要能定位同一事项。按原件填写实际取得时间、所需来源及读取是否完整；旧件能否使用由当次用途和受影响部分决定。输入格式和各动作见[快照口径](../../skills/workspace-coordination/references/continuation-triggers.md#从已核原件预览接续)。

| 在截止时刻能从原件读到什么 | 预期动作 | 原执行人接下来做什么 |
|---|---|---|
| 同一请求已有有效 Run / Job | `follow_existing` | 跟原号收回件。 |
| 所需权威来源已读全，确认未受理，授权仍有效 | `continue_missing` | 只办该项；写前再核在途与授权。 |
| 预期回执已齐 | 按约定 `handoff` 或 `scan_remaining` | 交指定验收人，或核余下独立项。 |
| 查不到受理、读回不全或来源冲突 | `reconcile` | 先按原号核账，继续其余已授权可办项。 |

## 5. 从实际 Run 验收

1. 在目标测试项目沿已有授权验证卡办理；首次可用 `mc issue create --project "$PROJECT_ID" --title "首单接续验证" --description-file <仓库内的任务说明> --assignee-id "$AGENT_ID" --status todo`。说明写明目的、当步允许的动作、快照或原件位置、回件人与签收人。已有同一请求时沿原卡续办。
2. 在新 Run 中找到**当次实际加载**的 Skill 目录，设为 `SKILL_DIR`；将本次可读的快照文件绝对路径设为 `SNAPSHOT`。运行 `python3 -B "$SKILL_DIR/scripts/preview_continuation.py" "$SNAPSHOT"`。回件附脚本路径、原请求引用、动作及原因。Windows 先核解释器实际路径和版本。[双宿主调用示例](../../deployment/continuation-preview/README.md#win-work-运行入口)
3. 原执行人办理一个已授权动作，下游沿同一原卡签收。复查 `mc issue runs <原卡ID> --output json` 和 `mc issue comment list <原卡ID> --full --output json`，串起触发评论、承办 Run、实际产物与下游回执。对同一快照运行两次应得到相同的只读建议；业务侧是否重复办理另查原请求的实际受理数。
4. 验收记下服务端、CLI、Daemon 版本，目标项目、岗位、Skill ID / revision、Run ID、产物引用、下游回执及尚未覆盖的范围。部署可用性可用受控首单验证；节省等待、返工或重复派工需另取自然任务按同一口径观察。

## 6. 按用途扩展、排障和回退

| 当地需求 | 部署入口与边界 |
|---|---|
| T5 标准请示与签收 | 见 [T5.6 部署分册](t5-workspace-from-scratch.md)。G8 逐笔核证，Worker 唯一下发并核静默签收、回报原信箱。项目负责人沿业务原入口办理。 |
| 模型判断 | 在有 systemd、Python、供应端权限的 Linux 宿主，按[裸调部署手册](../../deployment/raw-judge/README.md)构建 zipapp 和版本化启动器。核本地服务账号、凭据文件路径、可用模型、端点和预算；用获准合成样本实调一次，复用同一回执完成开发与质量领取。 |
| 正式决定、解阻提醒或跨端回程 | 分别复用[正式决策路由](../decision-recall-loop.md)、[解阻提醒](../unblock-operations.md)及[云端网关部署](../../deployment/multica-backend/README.md)。用本项目授权身份与原请求号接入；同一动作只保留一个发送端。 |
| 跨 Run 遗失义务 | 原生沿原号仍需人工重建时，对一个交接用专用 SQLite 冻结来源，先做同权限、同截止时间的只读对照。自动发送需额外核证当前授权、旧发送者隔离和跨发送者去重。[检查点边界](../decisions/009-native-continuation-and-shadow-checkpoint.md#什么证据会改变选择) |

常见故障按中断位置处理。Web 正常但 Daemon 离线，先从执行机核 API 地址、认证和心跳；Run 找不到脚本，核新 Run 身份、启用挂载及线上附件路径；一直返回待核，核原号绑定、截止时间与下游是否确实能区分“未受理”和“未知”。返回 `handoff` 后仍无产物，回到原执行端查受理和写入回执。

**回退接续功能**时先查现有在途，再从岗位 Skill 分配中移除本次新增挂载或恢复原值；沿原 Skill ID 恢复变更前的正文与附件，启动新 Run 验证原卡仍能由原主责续办。保留已有产物及原请求回执。**回退平台版本**另按实例备份、迁移状态和恢复演练办理，数据库与附件需使用同一备份时点。运维入口见[全链路升级清单](../multica-upgrade-checklist.md)及[数据恢复手册](../tencent-upgrade.md)。
