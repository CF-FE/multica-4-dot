# Authorization Guard

Authorization Guard 是自部署 Multica 的执行授权服务。它回答一个具体问题：**当前任务的执行者，现在能否对指定版本的对象执行这一次操作？** 它沿用 Multica 的任务身份和项目权限，在执行前核对授权依据、撤销记录及剩余额度。

**治理方案**　[通用架构](docs/architecture.md)按工作区继承规则、按项目隔离授权，在共享资源与正式状态写入处验权。新项目复用已准入入口，不复制项目专属客户端。项目可见、策略适用、存在许可、入口已强制及业务已完成须分别核实。

**迁移状态**　旧专属接入方案已退役。按[一次切换与退出条件](docs/architecture.md#一次切换与退出条件)核实实际下线，禁止新增旧版依赖或通过旧入口补办。具体运行版本和有效范围查[验收记录](docs/acceptance.md)。岗位操作见 [authorization-guard](../skills/authorization-guard/SKILL.md)。

| 我想知道 | 从这里开始 |
| --- | --- |
| 原生账号如何一次答复并绑定 | [原生资格登记](docs/operations.md#原生资格登记) |
| 谁可受托审批，怎样撤销 | [委托范围、接口与恢复](docs/delegation.md) |
| Guard 怎样判定、扣额和登记 | [架构与执行时序](docs/architecture.md) |
| 哪些动作需要验权、如何接入 | [授权适用范围](docs/authorization-scope.md) · [接入新动作](docs/authorization-scope.md#接入新动作) |
| 凡人生产动作由哪个入口执行 | [入口矩阵、岗位权限与旁路](docs/fanren-chain.md) |
| 这次登记为什么被拒绝 | [诊断与对账](#诊断与对账) |
| 如何按项目和任务查记录 | [看板使用与维护](docs/board.md) · [云端只读查询](#云端只读查询) |
| 如何验证、部署和升级 | [验证与部署](docs/operations.md#验证与部署) · [升级与恢复](docs/operations.md#升级与恢复) |

[Guard 签名原件与短答](docs/signed-evidence.md) · [Decision Service 引用、撤销和回执同步](docs/decision-service.md)

[上线验收、证据与 Todo](docs/acceptance.md)

## 诊断与对账

使用获准的只读连接，先按工作区、项目、原卡和具体动作分页读取 `list_authorizations`，使用与原件唯一匹配的 `scope` 调用 `get_authorization`。示例值、旧回执和项目名不能替代当前列表。无法确认时查原件与可见范围，不盲选、不重批。通过 `check_authorization` 查当前缺项，已有执行号时通过 `get_authorization_receipt` 核对原号。查询不会发放执行资格。记录授权来源、版本、执行号和业务回执，禁止传递有效票据、令牌或私钥。故障排查不要触发真实登记。

| 看到的结果 | 下一步 |
| --- | --- |
| `independent_source_check_missing` | 由具备独立性的核验者核对同版原件及来源。经办方补证，不要求公子重复审批。 |
| `not_registered` | 有效原生身份在当前范围内未查到对应票据或登记，执行前仍须重验。 |
| `not_readable` / `unknown` | 身份或范围不可读 / 结果未知。保持原执行号并查证，不自动重做。 |
| `registered` | 核对执行号、范围和决定，沿用回执，禁止重复登记 |
| `version_changed`、`anchor_changed` | 重读原件和版本，确认变化是否影响原授权 |
| `revoked_or_ambiguous`、`continuity_gap` | 停止相关动作，核撤销来源和历史连续性，不能靠重新取票消除缺口 |
| `quota_exhausted` | 查已消费的执行回执，不能换执行号继续尝试 |
| 超时、未知或服务不可用 | 先查原执行号并核实实际状态，未确认前保持停止 |

[独立核源自动衔接与恢复](docs/operations.md#独立核源与自动关联) · [样板登记复盘](docs/acceptance.md#一次样板登记闭环)

## 升级与恢复

先按[服务运维手册](docs/operations.md#升级与恢复)核对目标提交、数据库迁移和留痕连续性。看板单独维护，见[看板部署](docs/board.md#维护)。

## 只读看板

腾讯只读看板 http://10.207.56.3:18741/ 仅在 EasyTier 内网使用，在同一浏览器用获准 Multica 账号登录。按项目、任务、等级或执行号核回执。无访问权时不转交 Cookie、任务令牌或短票。[登录与部署说明](docs/board.md)。

## 云端只读查询

通过原 Multica Backend App 按当前身份与原卡范围查询。工具按角色分工，详见 [授权操作规范](../skills/authorization-guard/SKILL.md)。实际可用性以目标会话发现和调用为准。所有结果均为只读证据，不能代替执行前重验。无数据、不可见、不可用和结果未知分开记录。
