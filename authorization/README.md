# Authorization Guard

Authorization Guard 是自部署 Multica 的执行授权服务。它回答一个具体问题：**当前任务的执行者，现在能否对指定版本的对象执行这一次操作？** 它沿用 Multica 的任务身份和项目权限，在执行前核对授权依据、撤销记录及剩余额度。

角色、CLI 完整参数与异常处理见 [authorization-guard](../skills/authorization-guard/SKILL.md)。

**当前范围**　仓库中的 [生产绑定](bindings.json) 只有 `fanren.p023`，对应凡人 CLOU-121 的 `representative.register`（登记 P023 代表轮资格）。该绑定为 L2，要求独审，限一次，短票有效期 120 秒。登记成功不授予四槽录音、资源领用或整集发布权限。配置文件表明设计范围，实际启用状态须核对部署环境和执行回执。

| 我想知道 | 从这里开始 |
| --- | --- |
| 哪些动作需要验权 | [授权适用范围](authorization-scope.md) · [动作分类](policy.py) |
| 这次登记为什么被拒绝 | [诊断与对账](#诊断与对账) |
| 如何接入新项目 | [接入新动作](#接入新动作) |
| 如何验证、部署和升级 | [验证与部署](#验证与部署) · [升级与恢复](#升级与恢复) |

## 架构与职责

```mermaid
flowchart TD
    A["原决定与授权证据"] --> B["实际执行入口"]
    B --> C{"可信动作分类"}
    C -->|"L0 / L1"| D["按原生权限办理"]
    C -->|"L2 / L3"| E["Authorization Guard"]
    C -->|"未知或策略冲突"| X["停止该动作"]
    E --> F["Multica API 核身份范围与原件"]
    E --> G["项目适配器核证据与用途"]
    E --> H["PostgreSQL 主库"]
    I["原生评论变更"] -->|"触发器"| J["基线与变更记录"]
    J --> H
    H --> K["重验、消费、登记、回执"]
    E -->|"证据不足或状态不明"| X
```

- **统一策略**　[policy.py](policy.py) 定义动作最低等级，[protocol.py](protocol.py) 校验绑定和请求。调用方提交范围标识，不自行选择等级或加载代码。
- **服务端判定**　[authority.py](authority.py) 处理请求，[native.py](native.py) 访问 Multica 与主库。[fanren.py](fanren.py) 和 [P023 规则](p023_representative_policy.py) 核对同版原件、作者、审核与采用证据。
- **执行入口**　[guard.py](guard.py) 是 P023 客户端入口，[client.py](client.py) 负责身份检查、HTTPS 及回执核对。服务端使用 [release_guard 独立 Schema](install.sql)，与 Multica 共用 PostgreSQL。短票只保存摘要。

| 等级 | 动作示例 | 当前处理 |
| --- | --- | --- |
| L0 | 阅读 Issue | 沿原生读取权限 |
| L1 | 登记决定、隔离测试、请求停止 | 沿原有职责和权限，记录决定不会自动授予执行权 |
| L2 | 代表轮登记、录音领用 | 受保护，当前仅为代表轮登记提供业务适配 |
| L3 | 发布、扩大权限、对外承诺 | 要求更严格的审批与独审。当前没有配置可执行的 L3 动作 |

等级表不会自动拦截任意 CLI、SSH 或人工操作。只有把实际副作用收敛到受控入口，才能对该动作声明强制验权。

## 一次执行如何完成

```mermaid
sequenceDiagram
    participant R as 负责人当前 Run
    participant G as Guard
    participant P as PostgreSQL
    R->>G: prepare，提交执行号及原件引用
    G->>P: 核身份、范围、证据版本与额度
    alt 证据不完整、已撤销或超额
        G-->>R: blocked，返回原因
    else 满足条件
        G-->>R: prepared，返回版本和短票
        R->>G: consume，沿同一执行号提交原票
        G->>P: 在事务内锁定并重验
        alt 授权有效且凭据未消费
            P-->>G: 消费并写入资格登记和执行回执
            G-->>R: registered
        else 已变化、过期或重放
            G-->>R: 拒绝或返回错误
        end
    end
    opt 响应丢失或执行结果未知
        R->>G: receipt，查询原执行号
        G-->>R: 已登记、未消费、过期、已失效或未知
    end
```

**授权、短票和回执分别管理。** 原授权决定可做什么、可做几次。短票仅供一次执行，过期后先重验已有授权。回执回答某次动作是否已经提交。换班、换 Run 或网络超时都不能成为重复扣额的理由。登记与消费可以在同一数据库事务完成；外部录音或发布另需执行端幂等及结果对账。

## 诊断与对账

入口为 HTTPS `POST /v1/authorization`。P023 客户端需要 Multica 为负责人当前 Run 注入的任务身份、CLI 和配置目录，以及与部署匹配的 `cert.pem`。不使用个人令牌代跑。下列命令从本目录执行。

```bash
# 本地查看参数，不访问服务
python3 -IB guard.py --help

# 仅在获准的负责人 Run 中诊断或查原执行号
python3 -IB guard.py --inspect
python3 -IB guard.py --receipt --execution "$EXECUTION_ID"
```

| CLI 模式 | 服务端模式 | 语义 |
| --- | --- | --- |
| `--inspect` | `inspect` | 只读诊断，不签发短票 |
| `--register` | 内部 `prepare` → `consume` | **实际扣额并登记**，严禁用于诊断。短票仅在进程内传递 |
| `--receipt` | `receipt` | 只查原执行结果，不补发、不消费 |

当前 CLI 将诊断和回执查询输出到标准错误并返回 2，须读取结构化内容。退出码 2 也可能表示拒绝或调用失败。不要依靠 HTTP 200、进程退出码或 Run 完成状态推断已登记。

实际登记使用 `--register --execution 执行UUID --ab 原AB包路径 --review 独审UUID 修订号 正文SHA256 --adoption 采用UUID 修订号 正文SHA256 --clearance 核查UUID 修订号 正文SHA256`。每组包含评论 UUID、正整数修订号和正文 SHA-256。准备回执包含短票，只在受控进程内传递，禁止写入工单、日志、仓库或记忆库。

| 看到的结果 | 下一步 |
| --- | --- |
| `independent_source_check_missing` | 本轮 P023 由运维独立核对原件并留存核验记录 UUID。部署管理员在受限 release_guard.attestation 绑定 scope、epoch、challenge、changes 及按 review、adoption、clearance 排序的引用。缺失时 independent_source_check_missing，由经办补齐，不请公子重复审批。 |
| `registered` | 核对执行号、范围和决定，沿用回执，禁止重复登记 |
| `version_changed`、`anchor_changed` | 重读原件和版本，确认变化是否影响原授权 |
| `revoked_or_ambiguous`、`continuity_gap` | 停止相关动作，核撤销来源和历史连续性，不能靠重新取票消除缺口 |
| `quota_exhausted` | 查已消费的执行回执，不能换执行号继续尝试 |
| 超时、未知或服务不可用 | 先查原执行号并核实实际状态，未确认前保持停止 |

## 接入新动作

1. 按[适用范围](authorization-scope.md)确定真正产生副作用的入口、责任人、最低等级及已有原生权限。列出人工、自动化和重试路径。
2. 在可信动作表中声明策略，沿用现有适配器或实现领域校验并显式注册。录音、发布等新动作不能借用代表轮登记的适配器。
3. 在绑定中明确工作区、项目、Issue、执行者、决定、用途、候选、证据、撤销人、有效期与额度。服务端绑定、数据库登记及客户端校验须一致，只改 JSON 不会更新已安装的数据库对象。
4. 用隔离正例验证有效授权可执行，用反例验证跨项目串票、过期、重放、并发、撤销、额度耗尽和依赖故障。通过独审并核实实际入口后再启用。无法收敛的旁路单列。

## 验证与部署

在本目录运行只使用合成输入的本地测试。默认跳过 PostgreSQL 集成部分。

```bash
env -u GUARD_SYNTHETIC python3 -IB test_guard.py -v
bash -n provision.sh
```

[集成测试](test_guard.py) 的 `GUARD_SYNTHETIC=1` 分支会修改隔离数据库。先核对目标容器和库名，在可丢弃的独立 PostgreSQL 实例中准备 [fixture.sql](fixture.sql) 与对应数据库对象。不得对业务库执行测试夹具。

[Compose](compose.yaml) 运行独立的只读文件系统容器，通过 Multica 网络访问后端与主库。[首次安装脚本](provision.sh) 面向腾讯自部署宿主，会创建凭据、备份数据库、安装角色及触发器并启动服务。它不是日常重启或升级命令。

- 部署根目录为 `/opt/multica-guard`，容器将发布目录的 `./code` 挂载到 `/code`。先按挂载布局准备代码、绑定与策略，不能直接把源码目录当成已装配发布包。
- 核对镜像摘要、网络、证书、访问范围及数据库备份。私钥和数据库凭据保留在受控宿主的 `/etc/multica-guard`。客户端只分发经核对的公开证书。
- 在 /opt/multica-guard 放置清单中的 SQL、compose.yaml、compatibility.py 和部署脚本。code/ 仅放 authority.py、native.py、read_api.py、board.sql、fanren.py、protocol.py、bindings.json、policy.py、p023_representative_policy.py。首次安装一并执行 board_access.sql 与 read_api.sql。仅分发公有证书 cert.pem 到受管客户端目录和原网关 /etc/multica-backend/guard.pem。私钥及数据库凭据留在腾讯。看板以登录用户运行 python3 -IB install_board.py，先核脚本支持的宿主和现有安装。
- 独立运维核验记录应在原授权之外独立保管，含经办身份、时间、原始引用与版本、已核变更范围及异议处置。先核实当前原件及启用后留痕。缺失文本无法还原且影响判定、存在未解异议或核验档案不可验证时拒绝出具。仅管理员可根据独审档案录入当前版本的证明。不得根据 challenge 自动生成。数据库信任受控运维岗，没有独立验证档案内容。暂停或恢复后重新核验。
- 安装后核对实际生效的绑定、触发器、数据库权限及授权服务可达性。用获准身份只读验证。隔离试验与真实业务放行分别留证。

## 升级与恢复

按 [Multica 升级清单](../docs/multica-upgrade-checklist.md) 和 [腾讯升级手册](../docs/tencent-upgrade.md) 办理。兼容检查需要获准读取源码及数据库的维护环境。

```bash
# 比较当前源码和目标提交，并核对现网所需表列
python3 -IB compatibility.py --live /opt/multica --target "$TARGET_COMMIT"

# 已安装环境的只读一致性检查
python3 -IB compatibility.py --live /opt/multica --installed
```

升级或恢复前先停止受保护写入，核在途和执行回执，按 [暂停脚本](suspend.sql) 使旧票失效。备份并隔离演练原生表、独立 Schema、函数、触发器和权限的恢复。核对恢复点之后的实际执行，避免回退账本导致额度重复使用。

恢复前运行 [历史审计](audit.sql)，核实变更连续性、权限和已消费回执，再审阅 [恢复脚本](resume.sql) 的前置条件。恢复后重新检查服务与真实身份。无法证明连续性时保持暂停。凡人绑定采用当前基线加启用后留痕，启用前的历史局限不自动适用于其他项目。

## 只读看板

在已配置的 mac-work 使用 [本机看板](http://127.0.0.1:18741/)。由本机登录用户运行 [board_server.py](board_server.py)，依赖 Multica CLI 当前获准账号与腾讯 SSH 通道。每次加载核对登录主体、项目和原卡，按 [只读投影](board.sql) 查询，不能代替云端身份。以页面最近刷新时间为准，权限变化或加载失败时停止使用旧数据。

默认按工作区与项目 ID 分组，组间和组内最新优先。组合筛选项目、任务、等级、动作、状态、日期和执行号，重置后恢复已取数据。最多显示最近 500 条，发生截断时筛选与计数仅覆盖本次取回部分。涵盖基线、票据状态和登记回执。基线 active 仅表示覆盖状态。未持久化的临时拒绝、原生 L0/L1 及未接入动作不能由空结果推定结论。看板不提供批准、签发、消费、撤销或重试。

## 云端只读查询

通过原 Multica Backend App 按当前身份与原卡范围查询。工具按角色分工，详见 [授权操作规范](../skills/authorization-guard/SKILL.md)。实际可用性以目标会话发现和调用为准。所有结果均为只读证据，不能代替执行前重验。无数据、不可见、不可用和结果未知分开记录。
