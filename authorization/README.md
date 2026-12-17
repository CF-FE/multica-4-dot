# Authorization Guard

Authorization Guard 是自部署 Multica 的执行授权服务。它回答一个具体问题：**当前任务的执行者，现在能否对指定版本的对象执行这一次操作？** 它沿用 Multica 的任务身份和项目权限，在执行前核对授权依据、撤销记录及剩余额度。

角色、CLI 完整参数与异常处理见 [authorization-guard](../skills/authorization-guard/SKILL.md)。

**当前范围**　仓库中的 [生产绑定](bindings.json) 只有 `fanren.p023`，对应凡人 CLOU-121 的 `representative.register`（登记 P023 代表轮资格）。该绑定为 L2，要求独审，限一次，短票有效期 120 秒。登记成功不授予四槽录音、资源领用或整集发布权限。配置文件表明设计范围，实际启用状态须核对部署环境和执行回执。

| 我想知道 | 从这里开始 |
| --- | --- |
| Guard 怎样判定、扣额和登记 | [架构与执行时序](docs/architecture.md) |
| 哪些动作需要验权、如何接入 | [授权适用范围](docs/authorization-scope.md) · [接入新动作](docs/authorization-scope.md#接入新动作) |
| 这次登记为什么被拒绝 | [诊断与对账](#诊断与对账) |
| 如何按项目和任务查记录 | [看板使用与维护](docs/board.md) · [云端只读查询](#云端只读查询) |
| 如何验证、部署和升级 | [验证与部署](docs/operations.md#验证与部署) · [升级与恢复](docs/operations.md#升级与恢复) |

[Guard 签名原件与短答](docs/signed-evidence.md) · [Decision Service 引用、撤销和回执同步](docs/decision-service.md)

[上线验收、证据与 Todo](docs/acceptance.md)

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

## 升级与恢复

先按[服务运维手册](docs/operations.md#升级与恢复)核对目标提交、数据库迁移和留痕连续性。看板单独维护，见[看板部署](docs/board.md#维护)。

## 只读看板

腾讯只读看板 http://10.207.56.3:18741/ 仅在 EasyTier 内网使用，在同一浏览器用获准 Multica 账号登录。按项目、任务、等级或执行号核回执。无访问权时不转交 Cookie、任务令牌或短票。[登录与部署说明](docs/board.md)。

## 云端只读查询

通过原 Multica Backend App 按当前身份与原卡范围查询。工具按角色分工，详见 [授权操作规范](../skills/authorization-guard/SKILL.md)。实际可用性以目标会话发现和调用为准。所有结果均为只读证据，不能代替执行前重验。无数据、不可见、不可用和结果未知分开记录。
