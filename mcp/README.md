# Multica Backend MCP 服务端

`multica_backend/` 存放服务端 Python 代码。云端 Dot 的插件素材在 [plugin/](../plugin/)，工作区协调员使用的 CLI/REST 指南在 [multica-backend Skill](../skills/multica-backend/SKILL.md)。服务架构与进度见[决策索引](../docs/backend-integration.md)及[交付表](../docs/multica-backend-tasks.md)。

| 模块 | 用途 |
|---|---|
| [multica_api.py](multica_backend/multica_api.py) | 绑定服务端配置的实例、调用身份与目标范围，核对原生项目、Issue 和指定 Run 的读取契约 |
| [delivery.py](multica_backend/delivery.py) · [原生派发](multica_backend/native_dispatch.py) | 在 SQLite 中认领稳定请求，以一次原生请求同事务写入关联属性，超时后回查 |
| [服务入口](multica_backend/server.py) · [Gateway](multica_backend/gateway.py) | OAuth、Streamable HTTP 工具发现、实例目录、项目/Run 读取、稳定请求与操作结果 |
| [唤醒查询](multica_backend/wakeup_read.py) · [计划](multica_backend/wakeup_plan.py) · [受管操作](multica_backend/wakeup_write.py) | 按原卡核查唤醒覆盖，和腾讯端共用写前认领。[操作与回退](../docs/native-wakeup-cloud.md) |
| [业务操作](multica_backend/native_operations.py) · [信箱适配](multica_backend/mailbox.py) | 工作区及负责人、项目、Issue、静默备注、定向引导、复审、取消/重跑与原 job 结果的关联 |

## 读取原卡推进清单

`dispatch_issue` 通过 `new_issue` 建卡时，在首次原生创建请求中随描述写入清单。简单任务默认一项，以卡标题为交付项，初始状态为「待接」，由本次指派的协调员接单并落实实际交付主责。调用方已提供清单时保留原文；原号重放和关联已有 Issue 沿原回执办理。本约定覆盖云端 Dot 的受管建卡入口；网页和原生 CLI 使用官方建卡行为。

`get_issue` 默认只返回卡号、工作区、项目和卡状态。需要判断下一项工作时，沿用原实例、工作区、项目和 Issue ID，传入 `include_checklist: true`。网关从同一次原卡读取中提取清单，使用与工作区协调 Skill 相同的依赖和就绪规则。

`checklist.status` 为 `present` 时，`ready_item_ids` 列出前置已完成的待办项。各项列明实际主责、状态、未满足的前置、下一步或恢复条件以及依据。具名接手和 Run 另由原线程及 `list_issue_runs` 核实。清单缺失返回 `missing`，格式或依赖有误返回 `invalid`；这两种情况都保留原卡摘要，便于向负责人核实。

## 单笔信箱接单

`get_dispatch_acceptance` 是按原请求的只读查询，接受 `instance_id`、`workspace_id`、`project_id`、`request_id` 和 `job_id`。它回显冻结的 job、摘要、协调员与原卡，返回原生接单备注和 Run 启动证据。新卡的 Run 以服务端记录的备注 `source_task_id` 定位，并单独核验原生 `started_at`。缺少绑定的 Run 只作候选，历史卡沿原操作回执对账。缺少可验证接单回执时返回 `unconfirmed` 及原因，有可靠线索时附历史卡 ID。`get_dispatch` 继续查询派发账本，`get_dispatch_result` 继续查询结果及已读 ACK。协调员写备注及 G8 对账见 [工作区协调员 Skill](../skills/workspace-coordination/SKILL.md#g8-经信箱交给工作区协调员)。

恢复沿原授权身份和原 SQLite 文件办理。发现历史候选卡后，该请求只能对账。以前已确认的记录若缺少冻结的协调员，原查询仍可用。仍具备原权限时，可用完全相同的派发参数重放以补存该身份，确认记录直接读回。上线前需要独立的 Task Mailbox 只读授权，以及协调员本人通过原生身份读取和回复该件的权限。

## 实例地址、授权与换证

实例目录由服务端的 `MULTICA_MCP_CONFIG` 指向，systemd 从 jp-vps 私有的 `/etc/multica-backend/config.json` 提供快照。`instances.<实例标识>.origin` 是 **Multica API 的 origin**，形如 `https://multica.example.org`，不带 `/api` 或自定义路径。工作区在所属实例的 `workspaces` 下登记。云端工具只接受 `instance_id`；将同一实例迁到另一个地址时修改 `origin`，核实专属账号与工作区在该实例的对应关系，然后重启本服务并读回。自托管 HTTP 私网只在固定内网 IP 和已核实的加密 overlay 上显式启用 `allow_private_http`。若是另一套独立实例，新增实例标识和独立凭据。云端的公网入口及 GitHub 服务回调由 `MULTICA_MCP_PUBLIC_BASE_URL` 单独配置。[配置样例](../deployment/multica-backend/config.example.json) · [OAuth 路由](AUTH.md)

在 jp-vps 上执行 `sudo /opt/multica-backend/enroll-pat --replace`，无回显输入新的 Multica PAT。脚本先通过当前实例的 `/api/me` 对比预期用户 UUID，再原子替换配置指向的凭据文件。默认实例为 `tencent`，默认凭据源文件为 `/etc/multica-backend/multica-pat`。原服务在运行时执行 `sudo systemctl restart multica-backend.service`，使 systemd 加载新凭据；共享凭据轮换前须核对 Decision Service 和目录同步等消费者，按[换证步骤](../deployment/multica-backend/README.md#维护现网配置)协调加载与复核。[换证工具源码](../scripts/enroll_multica_pat.py)

在仓库根目录运行以下命令。服务端测试使用已安装 `./mcp[test]` 的 Python 3.11+ 独立环境；仓库级测试覆盖补报、读取及发行检查。

```sh
PYTHONPATH=mcp python3 -B -m unittest discover -s mcp/tests -q
python3 -B -m unittest discover -s tests -q
```

版本更新时可运行[发行检查](../scripts/check_multica_release.py)，再按[只读契约检查器](../scripts/check_multica_contract.py)和[候选版演练](../docs/archive/插件与升级/multica-backend-candidate.md)取证。启动、打包和恢复步骤见[部署手册](../deployment/multica-backend/README.md)。真实云端 OAuth、写入和原件签收须分别核对原生回执。

## 维护工作区 Docs

云端 Dot 通过已接入实例的专属账号使用 Docs。`list_docs_workspaces` 按该账号的原生成员资格发现工作区。文档操作传入明确的 `workspace_id`，由 Multica 校验原生工作区权限。读操作使用 OAuth `read`，写操作还需 `write` 和实例的对应写工具授权。

| 操作 | MCP 工具 |
| --- | --- |
| 浏览目录、搜索和读正文 | `list_docs`、`search_docs`、`get_doc` |
| 创建、编辑和移动文档 | `create_doc`、`update_doc`、`edit_doc`、`move_doc` |
| 新建、重命名和移动文件夹 | `create_doc_folder`、`rename_doc_folder`、`move_doc_folder` |
| 查看版本、读取快照和恢复 | `list_doc_versions`、`get_doc_version`、`restore_doc` |
| 查看讨论、回复和查阅关联 Run | `list_doc_comments`、`get_doc_comment`、`reply_doc_comment`、`list_doc_runs` |

读取正文时沿 `next_offset` 续读，并核对各页修订一致。版本列表最多返回最近 500 个版本。讨论 Run 列表返回所有未结束项和最近 200 个已结束项。回复回执的 `reply_to_id` 为被回复的评论，`parent_id` 为讨论根。

整篇更新和版本恢复前，读取当前 `revision` 作为 `base_revision`。遇到冲突时重新读回并合并。指定同一 `request_id` 可以读回同一项写入的回执。结果为 `unknown` 时，先通过查询核实实际状态。永久删除、发起讨论以及修改讨论状态使用 Multica 网页。参见 [Multica v0.14.0 工作区知识库](https://github.com/multica-ai/multica/blob/v0.14.0/apps/docs/content/docs/workspace-docs.zh.mdx)和 [API 路由](https://github.com/multica-ai/multica/blob/v0.14.0/server/cmd/server/router.go)。

Multica v0.14.2 对 Docs 正文新增 65,536 个 Unicode 码点限制。实例明确返回 HTTP 413 时，MCP 记为 `rejected`，原因为 `content_too_large`。同号读回拒绝回执，调整文档内容后按新请求办理。[v0.14.2 CLI 与服务端差异](../skills/multica-backend/references/cli-v0.14.2.md)
