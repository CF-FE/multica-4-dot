# 工作区建岗建队操作手册

适用于在已有 Multica 工作区增设岗位、组建小队或更换队长。工作区管理员配置岗位与任命，宿主或服务维护者配置执行权限，队长在有项目归属的原 Issue 上实办，原卡指定的验收人核收。交付分三项记录：**岗位可接单、小队能交付、队长能维护共享经验**。哪项已有原件，就验哪项。

## 1. 从交付物确定岗位和小队

先在原卡写清“由谁接手，交什么，在哪个宿主操作，谁凭什么验收”。读取原卡的 `project_id`、现任主责和活动 Run，再查工作区的岗位、运行时和小队。已有成员能交付就复用；成员只缺工具或服务授权时，补对应能力。遇到确实没人承担的长期职责才建岗，需要多岗协作并由队长汇总时再建队。[岗位模板](../role-library.md) · [运行时选型](../harness-role-guide.md)

以下管理员命令以 Multica CLI 0.14.2 为例。使用已登录的维护 profile，变量从目标实例读回。原卡 Run 内则使用 Daemon 注入的 CLI 和任务身份。

```sh
mc() { multica --profile "${PROFILE:?}" --workspace-id "${WS_ID:?}" "$@"; }
mc issue get "${ISSUE_ID:?}"
mc issue runs "$ISSUE_ID" --active
mc runtime list
mc agent list
mc squad list
```

**岗位指令**写本岗负责的结果、执行宿主、可用资源和动作、交付证据，以及超出授权时找谁。**小队指令**写队长如何接手、哪些缺口交给哪位成员、成员如何回原卡、谁汇总，以及专属索引和 bank 的维护人。独立复核是原任务要求时，点明由未参与该版制作的成员复核。[小队指令模板](../squad-specialization.md)

## 2. 配置岗位、成员和派工方式

1. 核对目标 runtime 的宿主、在线状态和心跳。创建新岗时绑定该 runtime，按实际调用人设置 `permission_mode`。私有岗位由 owner 调用；确需委托他人调用时，owner 在 `public_to` 中登记已获准对象。复用岗位先读原指令，再合并本次职责。
2. 选定现任队长，逐一加入所需成员。需要队长收件、汇总时选 `leader`。工作流本就允许成员直接交接时可选 `direct`。保留原项目主责与验收人。
3. 按服务端回执取 UUID。读回岗位、队伍和各自简报，再由日常实际派发者在原线程定向交办一次。核触发评论的 `trigger_outcomes` 和对应 Run 的 Agent、runtime、具名接手。若调用被拒，先查允许调用的对象和原触发结果，由已获准调用者接续。

下例只执行缺失的创建或成员加入步骤。先填好岗位和小队指令；每次创建后，用返回的 ID 填下一步。

```sh
mc agent create --name "${ROLE_NAME:?}" --runtime-id "${RUNTIME_ID:?}" --instructions "${ROLE_BRIEF:?}" --permission-mode private
mc squad create --name "${SQUAD_NAME:?}" --leader "${LEADER_ID:?}"
mc squad member add "${SQUAD_ID:?}" --type agent --member-id "${MEMBER_ID:?}" --role member
mc squad update "$SQUAD_ID" --instructions "${SQUAD_BRIEF:?}" --handoff-mode leader
mc squad get "$SQUAD_ID"
mc squad briefs "$SQUAD_ID" --agent "$LEADER_ID"
mc squad briefs "$SQUAD_ID" --agent "$MEMBER_ID"
```

## 3. 把工具和权限补给实际执行者

| 层级 | 配置动作 | 通过依据 |
|---|---|---|
| Skill 与 CLI | 按岗位挂载原卡协作、后端操作及必要的专业 Skill。用 `mc agent skills add "$AGENT_ID" --skill-ids "$SKILL_ID"` 增量挂载，随后用 `agent skills list` 核启用状态。 | 新 Run 读到实际指令，能用注入的 CLI 读原卡、回原线程。 |
| 运行时与 MCP | 启用所需工具，通常采用工作区写和按需提权。复用已授权的服务连接；确需变更 MCP 配置时，保留原条目，经本机受保护文件或标准输入更新。 | 在该岗位的新 Run 用自己的服务身份读取一个获准对象。核宿主、实际可用工具和返回结果。 |
| 宿主与业务权限 | 需要管理宿主服务时，由有权者指定管理岗、服务、动作和撤销方式，由宿主维护者发布受限入口。业务批准、付费额度和生产写入逐项沿原项目授权。 | 用实际岗位令牌验一个获准对象及一个相邻越界对象。涉及可撤销策略时验撤销与恢复；只读验权则比对业务账前后增量。 |
| Git 与 Hindsight | 仓库维护者确认执行宿主能检出目标仓库并按约定发布；bank 维护者确认队长可通过受管入口追加本队原文档。 | 队长本人从原卡写入，验收人按远端文件和原文档分别读回，见下两节。 |

管理员用 `agent get` 核岗位、运行时、权限和指令，回卡时只摘必要字段。若宿主拒绝访问，记录“哪个身份、哪个对象、哪项动作、什么错误”，交实际服务维护者处理。保留其他已获准的工作。[身份与 Skill 挂载](../../skills/multica-backend/references/access.md)

## 4. 给小队登记一个索引文件和一份 bank 原文档

在小队简报和队长岗位指令登记以下对应关系。业务仓保存原件，中央 Git 索引按问题指向可复用的方法，工作区共享 bank 的指定文档保存实测结果、适用条件及来源。

| 登记对象 | 应填写的值 |
|---|---|
| 原生任命 | 工作区 UUID、小队 UUID、队长所在宿主；入口每次从平台读取现任队长 |
| Git | 中央仓库、目标分支、本队唯一索引文件路径、宿主已有的推送身份 |
| Hindsight | 已授权的 `bank_id`、本队稳定的 `document_id`、调用入口使用的队别参数 |

**已有映射**直接复用。**新队或新工作区**由维护者核实绑定、创建并读回本队原文档，再发布匹配的入口。当前脚本在 `WORKSPACE`、`BANK` 和 `ROUTES` 中固定目标，已登记 `dev`、`qa`、`ops`。新增小队需登记队别、小队 UUID 和原文档 ID；移植到另一工作区需使用该工作区批准的绑定，并在目标宿主验证正确队长可追加、其他队或其他文档被拒。换任时可沿用原小队 ID、文件和原文档。

Mac 入口使用宿主管理的 `multica-host.json` 固定 CLI 与服务地址，并复用 Hindsight LAN 客户端；Windows 入口使用注入的 CLI 和本机项目记忆代理。按对应宿主安装并读回原文。bank 写入范围由入口校验；Git 单文件维护范围由仓库发布约定和提交差异核验。若仓库要求服务端强制限制路径，须另核实际仓库策略。[宿主安装、现有映射与命令](../../deployment/hindsight/squad-index.md) · [入口源码](../../deployment/hindsight/squad_index.py)

## 5. 队长从原卡实写，验收人读回

选一笔已经产生**可复用增量**的真实交付。队长在自己的活动 Run 中查原卡、远端索引及 bank 原文。已有记录完全覆盖时引用原号，首次写权保留待验。有增量时依次办理。

1. **写索引。** 在独立 checkout 只编辑本队文件，写下问题、采用的方法、适用边界和可公开的原件引用。检查单文件差异，提交并正常快进推送。重新 fetch，确认远端目标分支包含该提交，读取远端文件，留完整提交 SHA。若推送响应不明，先从远端查该 SHA。共享 Git 传输身份时，同时保留岗位署名、原卡作者和 Run。
2. **读取写前正文。** 在同一 Run 调用已部署脚本。下例为 POSIX shell，`PY`、`ENTRY`、`TEAM` 分别是宿主解释器、入口绝对路径和登记队别。保存返回的 `bank_id`、`document_id`、`original_text` 和 `sha256`。Windows 用操作说明中的 PowerShell 调法。

   ```sh
   "$PY" -I -B "$ENTRY" "$TEAM" "$ISSUE_ID"
   ```

3. **本人签发写入备注。** 用 Run 注入的 CLI 在原卡发一条静默备注。若由评论触发，回复原触发评论。备注第一行、空行和第三行按下列格式保留，用登记队别替换 `TEAM`。JSON 三项分别填已读回的写前摘要、远端提交和脱敏增量。记录服务端返回的备注 UUID。

   ```text
   /note

   squad-index-update/v1 TEAM
   {"base_sha256":"写前正文的64位小写SHA-256","commit":"远端40位小写提交SHA","addition":"本次实办方法、适用边界和原卡来源"}
   ```

4. **追加后再读。** 先按备注 UUID 调用写入口，保存 `operation_id`。确认状态为 `completed` 后，再用读命令打开同一份原文档。核原文保留、新增内容准确，并按读回的完整正文计算 UTF-8 SHA-256，与写回摘要比对。

   ```sh
   "$PY" -I -B "$ENTRY" "$TEAM" "$ISSUE_ID" --note "$NOTE_ID"
   "$PY" -I -B "$ENTRY" "$TEAM" "$ISSUE_ID"
   ```

5. **验收人沿原件核收。** 对照触发评论、服务端备注作者与队长的 Run 终态；从远端核本次提交的路径、正文；以原 bank 和文档 ID 读回 `last_leader_run`、`last_source_ref`、`last_index_commit` 及 `content_sha256`。三处对得上，才在原卡标记“队长索引与 bank 写权已验”。回执可直接填写：**原 Issue／队长 Run／远端提交及文件／bank 与原文档 ID／写入备注与操作号／写前、写后正文摘要／本次通过范围**。

**中断时接哪一步。** Git 已推、bank 未写，续用已核实的提交。bank 已提交但响应超时，保留原备注，在同一队长的原卡 Run 以同一备注恢复，入口按原操作号先对账。若写前正文已变化，先查原操作及他人增量，重新确定尚需追加的内容。换任时先对账旧备注，再由现任队长签发自己的新增动作。撤权时同步更新平台任命和相关宿主、仓库授权，保留原件供查证。

## 案例：凡人 CLOU-122

工作区复用了现有 Win 运维岗，补建 Mac 运维岗并任命为队长。首次点名受调用范围限制，由获准调用者沿原线程启动。Win 岗位令牌读取活动服务配置遇到拒绝后，由宿主维护者发布受限入口，两岗再各用自己的身份验原对象、换槽、换版和撤销恢复。这次验的是服务策略，业务账零消费。

随后队长在同一张原卡的 Run 中把“受限服务授权的无副作用验证”写进中央运维索引，并追加 `multica-4-dot / ops-squad-host-operations`。远端提交 `fb781f3` 和 bank 操作 `e0ca5c55-d55a-5a71-ba21-51e140034e8b` 均已读回。其他项目可沿用本人验权和双端读回步骤；原卡使用的票、槽、版本和生产窗口只适用于该笔业务。[运维索引首笔提交](https://github.com/CF-FE/multica-4-dot/commit/fb781f321a4b5d4013fe09fb50661d337caed19b) · [部署及验收记录](../../deployment/hindsight/squad-index.md)
