# win-work 上的 OMP、DSH 与 Hermes 项目记忆接入

更新宿主技能、平台挂载和云端包时按[项目记忆 Skill 发布流程](../deployment/hindsight/README.md)执行。

本方案适用于 win-work 上需要使用 Hindsight 的 OMP、DSH 和 Hermes 会话。各运行端复用 Windows 本机的 Hindsight 1.2.0。项目已有 `multica-4-dot` bank，运行端通过显式项目绑定使用原库。接入状态见[验收](#验收)。

## 使用约定

| 能力 | 使用方式 |
|---|---|
| 自动召回 | 新会话进入首轮时查询当前绑定的项目 bank，按任务相关性注入背景。同一任务持续使用已确认的项目身份。 |
| 手动留存 | 有可复用经验时，由执行者选取必要内容，写入当前获准项目的 bank。记录原任务、观察时间、来源和未证实事项。使用稳定文档 ID，补写前读回对账。 |
| 跨 bank 查阅 | 在原授权范围内显式指定另一个 bank，用 `get_document` 查固定文档 ID，或用 `recall` 按问题查找。查阅期间，当前会话仍按原项目绑定召回。 |

项目绑定决定请求路由。实际权限由服务身份及其授权范围决定。默认 bank 缺失、未知或与当前任务不符时，先从项目登记核实绑定。其他 bank 的只读范围同样需要明确来源。Hindsight 用于补充上下文和保留经验，运行状态、实际产物和业务验收仍沿原任务核对。

## 连接与凭据

Windows 原生客户端使用现有 loopback REST 根地址 `http://127.0.0.1:8888`，由各客户端拼接 `/v1/default/banks/...`。Mac 的现有 LAN SSH stdio 入口和 VPS 的 HTTPS 网关各有自己的连接方式。VPS `/hindsight/api` 接收工具名与参数，和原生 Hindsight REST 路由属于不同接口。 [Win 服务与路由合同](https://github.com/CF-FE/herdr-4-codexcloud/blob/742ab342355b32b70e2bac5ab8cc64290d56e23b/mcp/hindsight-memory/CONTRACT.md) · [OMP REST 客户端](https://github.com/can1357/oh-my-pi/blob/v18.22.2/packages/coding-agent/src/hindsight/client.ts#L277-L361)

从 Windows 已有的受控凭据来源，把 bearer token 仅交给相应启动进程。OMP 识别 `HINDSIGHT_API_TOKEN`。平台的项目配置只保留 bank 路由及行为开关，凭据留在本机私有配置。避免将值写入仓库、角色提示、命令行、工具报告或工作区附件。Hindsight 内置 `ApiKeyTenantExtension` 使用 tenant key 授予配置 schema 的访问权。需要技术性限定到单 bank 时应由服务或受限入口执行校验，仅设置默认 bank 只会影响客户端路由。 [Hindsight 1.2.0 认证逻辑](https://github.com/vectorize-io/hindsight/blob/34a138684a899b6ec34175f7a2b633860466d289/hindsight-api-slim/hindsight_api/extensions/builtin/tenant.py#L44-L79)

## OMP 原生后端

win-work 的 OMP v18.22.2 用 `~/.omp/agent/config.yml` 启用内置 `memory.backend: hindsight`。`~/.omp/agent/extensions/hindsight-project-binding.ts` 在会话启动时解析项目，应用 loopback 地址、当前 bank 和运行行为。`~/.multica/integrations/hindsight/omp-project-banks.json` 集中登记项目绑定。Multica Run 先用 `.multica/daemon_task_context.json` 的 `managed_by=multica-daemon-task` 确认运行来源，再用 `.multica/project/resources.json` 的 `project_id` 按 workspace 和项目 ID 精确匹配。普通 Git checkout 按登记的规范化 origin 匹配。匹配失败时关闭自动召回，原生连接保持无 API 地址、无 token，仍可走只读桥显式查已获准的 bank。在新 OMP 会话用 `/hindsight-project` 核对生效项目和 bank。

```json
{
  "multicaWorkspaces": {
    "<workspace-directory-key>": {
      "<project-uuid>": "multica-4-dot"
    }
  },
  "githubOrigins": {
    "cf-fe/multica-4-dot": "multica-4-dot"
  }
}
```

用 `omp --version` 和 `omp config path` 核对实际二进制及配置目录。下面展示已绑定示例的有效字段。全局 profile 配置与项目绑定分开维护。 [OMP 配置加载顺序](https://github.com/can1357/oh-my-pi/blob/v18.22.2/docs/settings.md#precedence)

```yaml
memory:
  backend: hindsight
hindsight:
  apiUrl: http://127.0.0.1:8888
  bankId: multica-4-dot
  scoping: global
  globalScope: false
  autoRecall: true
  autoRetain: false
  mentalModelsEnabled: false
  mentalModelAutoSeed: false
```

`scoping: global` 在 OMP 中表示使用指定 bank 名称，不按当前目录改名或加筛选标签。为此应保持 `bankIdPrefix` 为空，并核对可能覆盖配置的 `HINDSIGHT_BANK_ID` 和 `HINDSIGHT_SCOPING`。`autoRecall` 在新会话的首轮读取。`autoRetain: false` 关闭按对话轮次自动留存。两项 mental model 开关同时关闭，因为启动加载可能先向 bank 发起 PUT，默认自动种子也能新增远端对象。 [OMP 项目作用域](https://github.com/can1357/oh-my-pi/blob/v18.22.2/packages/coding-agent/src/hindsight/bank.ts#L58-L113) · [OMP 启动与 mental model 行为](https://github.com/can1357/oh-my-pi/blob/v18.22.2/packages/coding-agent/src/hindsight/state.ts#L510-L598)

原生 `recall` 使用当前绑定 bank。手动 `retain` 用于本项目授权的脱敏经验，调用前确认绑定，因为原生代码会先尝试确保 bank 存在。保持 `bankMission` 和 `retainMission` 未设，避免手动留存时附带配置更新。跨 bank 读取使用下述只读桥。 [OMP 原生 recall](https://github.com/can1357/oh-my-pi/blob/v18.22.2/packages/coding-agent/src/tools/memory-recall.ts#L73-L99) · [OMP bank 初始化行为](https://github.com/can1357/oh-my-pi/blob/v18.22.2/packages/coding-agent/src/hindsight/bank.ts#L125-L166)

`~/.omp/agent/mcp.json` 的已有 Hindsight 条目指向共享只读桥，供按需跨库查询。该条目与 OMP 首轮自动召回走不同入口。2026-11-18 的项目绑定扩展 SHA-256 为 `be1897bfad13b442a25f2c1088c3a194ded95b33e28589f27262b431a6ee64cc`。

## DSH 原生后端

2026-11-18 接入时，win-work 用 DSH `0.2.2-rc.3`（Node `24.18.0`），通过插件管理器将官方包 `@vectorize-io/hindsight-coding-agents@0.8.7` 固定在 `~/.dsh/profiles/multica`。重建时用 `dsh plugin --profile multica add @vectorize-io/hindsight-coding-agents@0.8.7 --save-exact --ignore-scripts`，核对 profile 锁文件和下述本机兼容改动。官方一键安装会影响共享配置，本接入采用指定 profile 的包管理方式。[Hindsight 官方 DSH 集成](https://hindsight.vectorize.io/sdks/integrations/coding-agents#deepseek-harness) · [0.8.7 发布包](https://www.npmjs.com/package/@vectorize-io/hindsight-coding-agents/v/0.8.7)

2026-12-15，win-work 保留 `~/.multica/integrations/dsh/dsh-multica-workspace.cmd` 的默认禁用开关。插件先读环境变量，再读项目文件。默认关闭能避免独立 SSH 或未识别任务误用项目记忆。旧绑定依赖原目录下的 `.multica/project/resources.json`，漏掉独立审核 worktree，且旧补丁只接收 `multica-4-dot`。原 0.8.7 补丁后 `dist/dsh.js` 摘要前缀为 `830499e4cdfb`。

在运行时启动器旁部署[项目绑定脚本](../deployment/dsh-ops/hindsight-project-binding.cjs)。只在原桌面 CLI 的 `--profile multica --stdio` 下用当前 Run 的原生 CLI 查询本岗在途任务及原 Issue。核工作区、岗位、Run、Issue 和项目后读取已有 `~/.multica/integrations/hindsight/omp-project-banks.json` 路由。仅允许原运行时验证项目对应的 `multica-4-dot` 和凡人项目对应的 `fanren-work`。无匹配、映射重复、身份不符、配置不符或查询失败时关闭本次召回。项目文件 `hindsight-<bank>.json` 的 `disabled: false` 只覆盖已核准的绑定。无需在 SSH 中模拟 Run。

用 pnpm 为 `@vectorize-io/hindsight-coding-agents@0.8.7` 固定[部署补丁](../deployment/dsh-ops/hindsight-coding-agents-0.8.7.patch)。核对本机回环服务及项目库后，沿原凭据来源初始化，跳过向共享 skills 安装 Companion。补丁后 `dist/dsh.js` 的 SHA-256 为 `acec8120899f2d2390b7bedf997d4fc747e2a855b95ba66c1efe019da3cc71b0`。本次仅启用首轮 `autoInject: recall` 与原生页面查询，关闭会话留存、自动播种、仓库调查、Git 导入、库配置管理和自动更新。另行挂载的 MCP 仍按原权限办理，写入经验须有明确授权。

隔离测试分别召回 17 和 15 条。运行时验证项目 [CLOU-2 同轮回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-2#comment-01a277a4-f1d4-7479-a983-d387e6d9557c) 与宿主日志对应，首轮 `session_start` 命中 `multica-4-dot`，`inject_recall` 13 条、4212 ms，随后 `inject_ok`。凡人项目未另发业务 Run。条数仅作该轮证据。回退与版本见[运行时指南](harness-role-guide.md#win-work-dsh-ssh-直启故障案例)。

## Hermes 原生后端

### 2026-12-16 使用 v1.0.4

win-work 受管安装位于 `%LOCALAPPDATA%\hermes`。[v1.0.4](https://github.com/NousResearch/hermes-agent/releases/tag/v1.0.4) 对应 `3158e0779add50282a6fa69e16e4eb2a26a9a623`，实际 CLI 和检出一致。主回执 `logs/update_receipts/latest-update.json` 为 partial，依赖、构建和重启成功，升级器保留了旧版 3 处本地改动。不要用插件同步结果覆盖这个结论。保留 stash `ca6b6575258eb15b757467aa5436d2937acae271` 供追溯。

- 任务目录的 installs 联接已指向宿主 installs，本次新 Run 可正常启动。退役旧版 `hermes_bootstrap.py` 和 `pm/environments.py` 修改。后续升级复查联接和任务启动结果。
- 退役 `agent/agent_init.py` 补丁。新 ACP 会自动拉起 gateway。知识管理员的 [专用启动器](harness-role-guide.md#hermes-的任务私有配置) 在独立 acp 和原受管 gateway run 入口核验角色和任务，按原分配加载决策服务，并仅在任务私有的空 provider 槽选择 hindsight-multica。插件在登记工具、初始化及实际调用时验证项目。权限不随 Skill 发布改变。
- 宿主 config.yaml 仅在 `mcp_servers.node_repl` 内设置 `protocol: legacy`，该 stdio 服务要求先 initialize，收到 server/discover 会断开。其他连接保留原设置。Magpie 未运行时 artifacts 不可用，与本次升级前一致。
- [增量补丁](../deployment/hindsight/hermes-1.0.4.patch) 以已装 CL68 启动器、检查程序和原 hindsight-multica 插件为基线。把二者的 C# 源文件和插件的 __init__.py 复制到同一私有候选目录，先 git apply --check，再 git apply。用 Framework64 v4.0.30319 的 csc 编译两份同名 exe，启动器加 /r:System.Web.Extensions.dll。先运行 KnowledgeHermesCheck.exe 驱动候选启动器，11 项全过再等岗位空闲，备份并逐文件替换，读回摘要后重跑检查。此次原件保存在 `%USERPROFILE%\.multica\ops-backups\dist-KuzcaUyj\h104\original`。回退时对照后续变更，仅恢复这两个程序及源码、插件和 node_repl 协议字段，重验新 Run。
- [CLOU-11](http://10.207.56.3:3000/cloud-work/issues/CLOU-11) 升级后首次 Run `01a27d0f-22f9-7262-9d2b-7aef3f79b6ad` 能显式读取文档，缺节点工具、决策工具和原生注入。调整后 Run `01a27d14-4af1-7b12-a7a7-09ab45ce28f5` 完成，模型确认首轮收到项目记忆，实际读取原件和两份 Skill。网关注册 node_repl 4 项、Decision 10 项、Hindsight MCP 4 项。未执行决策或记忆写入。

原生工具复验 Run `01a27d17-3ac2-7e11-a3dc-59dff8be959c` 已完成。网关日志记录 2 项原生工具注册、bank 为 multica-4-dot 和 `prefetch nonempty=True`。node_repl 的 js 实测返回 42。工具搜索只找到同类 MCP。随后 Run `01a27d1a-8fa8-75b7-843e-03d2546a1b59` 直接调用无前缀的 `hindsight_recall`，工具回执和宿主执行日志均确认返回（3.40 秒、8730 字符）。先检查本轮直接可用的函数，再查延迟工具目录。未调用 `hindsight_retain`。验收期间智能体在同卡工作目录生成了回复用 Markdown 临时文件，并通过 /note 回传。未把这些文件作为项目交付物。

### 历史接入基线

复用 win-work 已安装的 Hermes Agent v0.19.0 及随安装提供的 Hindsight provider。仅在 Hermes 自己的 Python 虚拟环境补装 `hindsight-client==0.6.1` 和 `aiohttp-retry==2.9.1`。该 provider 支持 `local_external`，可连接现有的 Windows loopback REST 服务。 [Hermes v0.19.0 发布说明](https://github.com/NousResearch/hermes-agent/releases/tag/v2026.7.20) · [随版本发布的 Hindsight provider](https://github.com/NousResearch/hermes-agent/blob/v2026.7.20/plugins/memory/hindsight/__init__.py#L884-L923)

该主机的安装目录有 Git 元数据，但 `git rev-parse HEAD` 无法解析。上游 `v2026.7.20` 对应 commit `3ef6bbd201263d354fd83ec55b3c306ded2eb72a`，仅作为发布版本参照。本机 provider 的 Git blob 为 `00b6d7a8f8eaa462eb69f7238212144001bf2012`，SHA-256 为 `506fed3a78c0abe5f5d0dacc9927ac96eb8ff0e55e3af821dca5f9f3da3151af`。本机与发布标签的同路径文件不同，升级时按实际文件重新核对接口。

`$HERMES_HOME/config.yaml` 选用 `memory.provider: hindsight-multica`。本机扩展 `$HERMES_HOME/plugins/hindsight-multica/__init__.py` 复用原生 provider，只有确认工作目录属于 win-work 的 Multica 工作区且 `.multica/project/resources.json` 的 `project_id` 命中登记项目，才加载当前项目 bank，并在进程内读取本机凭据。其他目录或项目没有原生召回和原生记忆工具，仍可通过只读桥显式查阅。扩展 SHA-256 为 `6d7c2ec23228f19d9928b998983e04fe7ff4bf6702c4fafdbda9b03043d9aa73`。 [Hermes 本机插件加载](https://github.com/NousResearch/hermes-agent/blob/v2026.7.20/hermes_cli/plugins.py#L1203-L1245)

项目命中后，`$HERMES_HOME/hindsight/config.json` 的有效配置包括以下字段。混合模式 `hybrid` 同时支持自动注入和显式工具，自动留存关闭。

```json
{
  "mode": "local_external",
  "api_url": "http://127.0.0.1:8888",
  "bank_id": "multica-4-dot",
  "memory_mode": "hybrid",
  "auto_recall": true,
  "auto_retain": false,
  "recall_prefetch_method": "recall"
}
```

若公子要求一条留存有稳定文档 ID 和读回回执，使用已获授权、能指定 `document_id` 的 Hindsight 写入入口。该版本的原生 `hindsight_retain` 只接收内容、上下文和标签，返回简短成功文本。 [Hermes 手动留存工具](https://github.com/NousResearch/hermes-agent/blob/v2026.7.20/plugins/memory/hindsight/__init__.py#L1560-L1588)

## 知识管理员按原卡读写

win-work 知识管理员专用的 `KnowledgeHermes.exe` 在启动受管 Hermes 时，将本 Run 私有 YAML 的 Hindsight 条目指向 `~/.multica/integrations/hindsight/knowledge_project_memory.py`。当前部署采用共享 Windows 账号，宿主管理员能读取服务凭据。正常记忆工具在每次调用前用 Daemon 注入的 Run 身份向腾讯 Multica 查询原 Issue，再用其项目 UUID 查 `omp-project-banks.json` 中本工作区的既有登记。自定义工作目录同样适用。新项目沿该登记增加唯一的项目与 bank 对应关系。外部 provider 的首轮自动召回与这里的显式工具分开验收。

- `recall`、`get_document` 允许读当前 bank，以及已有跨库只读授权。项目未登记、角色或 Run 无法核实，暂停该次记忆操作。
- 写之前按原 Issue、主题、来源查重，然后读候选原文。相同内容沿用原 ID；有增量时传原文 UTF-8 摘要、增量及来源，入口重读并核对摘要后追加。确认无对应文档才以稳定 ID 和 `expected_sha256=new` 新建。语义查重由知识管理员根据召回结果判断。多方同时编辑同一原件时沿同一原卡串行更新。
- 保留一次意图的 `operation_id`，结果未知时查原操作；完成后读回原 ID，对照旧正文、增量及最终摘要。未查清的操作保留待确认。

升级后在新 Run 验证本库召回与原件读回、已授权跨库读、查重、原件补漏与读回。用隔离用例验证跨库写入未发往上游、已有 ID 不被误建、原文变更会触发重新核对、重放保持同一份原件。启动器补丁和桥代码在 [deployment/hindsight](../deployment/hindsight)。回退时等待该角色空闲，从 `~/.multica/integrations/hermes/knowledge-decision/` 的 `KnowledgeHermes.before-cl68.exe` 与同名 `.cs` 备份恢复原入口，用新会话读回原工具清单。已保存的项目原件沿原 ID 保留。

2026-11-28，CLOU-68 新 Run 从自定义工作目录 `D:\fanren-workspace` 成功查重，沿 G8 原文档 `fanren-clou-68-guanghan-closeout-retrospective-20261128` 只追加 08-10 月仙子选角勘误。异步操作完成后按原 ID 读回，原文前缀和追加后的完整正文 SHA-256 均已复算；同 Run 也从 `multica-4-dot` 读回既有案例。早一次探针误用默认工作目录寻找标记，正式入口改为沿服务端 Run 找原卡。[知识管理员验收回执](http://10.207.56.3:3000/cloud-work/issues/01a211a7-8161-75eb-934d-d0157884b429#comment-01a21fcd-1872-7a14-9095-5dd8ede26a7e)

## 跨 bank 只读桥

OMP 的 Hindsight MCP 条目、DSH 的 `project-memory` 和 Hermes 的 `mcp_servers.hindsight` 共用 Windows 本机 stdio 入口 `~/.multica/integrations/hindsight/read-only-memory.py`。它只暴露 `get_document` 和 `recall`，要求显式传入已获准的 `bank_id`，拒绝 `default` 和写入调用。`get_document` 同时传稳定的 `document_id`，`recall` 传具体问题。桥读到的其他库证据按来源引用，当前原生后端仍写入原绑定项目。2026-11-18 桥 SHA-256 为 `c6e65640bc9f258f566e1869035d4a0f318956ab903dc72c867b86344615ed38`。

## 验收

1. 记录实际启动的工具版本、profile、工作目录和 bank。对比当前配置与环境覆盖，只回传必要字段。验证环境凭据存在时使用布尔结果。
2. 开一条新的隔离会话，询问已存的项目案例，例如 `CLOU-3 自动返工的次数和最终状态`。使用工具活动或启动日志确认实际 Hindsight 请求命中了 `multica-4-dot`，对照已知文档 `multica-dsh-review-rework-cases-20261117`。另查测试前后没有新增自动留存文档，仅凭会话答对或 `Run completed` 不能证明使用了记忆。
3. 查询另一个获准 bank 时固定 `bank_id`。`get_document` 需同时固定 `document_id`，例如在 `cf-fe-herdr-4-codexcloud` 读 `herdr-issue13-vps-bank-authorization-20261106`。`recall` 需固定查询问题。检查返回的来源属于目标 bank，并确认下一轮自动召回仍沿原项目。
4. 按授权留存一条可复用经验时，记录内容摘要和稳定 `document_id`。异步结果如返回 `operation_id`，查该操作结束后再按原文档 ID 读回。保存提交成功、内容读回和摘要校验三类证据。遇到未知写结果沿原 ID 对账。

首轮召回适合提供背景。已有回执需要精确数据时，对当前项目发起带任务编号的显式召回，然后按固定文档 ID 核对。

验收观察于 2026-11-18（Asia/Shanghai）。

| 运行端 | 已取得的证据 | 验收边界 |
|---|---|---|
| DSH | CLOU-8，Run `01a1edf4-a769-7e88-b038-c11912e2dba8` 17:21 完成。原生诊断确认 DSH、bank 和认证可用，日志记录 `session_start`、`inject_recall count=13` 和 `inject_ok`。自动注入未覆盖所问 CLOU-3 细节，后续显式召回找到相关条目。共享桥从 `multica-4-dot` 与 `cf-fe-herdr-4-codexcloud` 读回固定文档，独立 stdio 复测分别返回 27 和 6 条记忆单元。 | 本轮手动写入未实测。平台工具输出有 8192 字节截断，较大的结果用独立只读回执对照。桥拒绝写入调用和 `default` bank。 |
| OMP | CLOU-10，Run `01a1ee00-4f54-7b9c-9633-336c98f7628b` 17:35 完成。宿主会话记录 `memory_recall` 的 backend 为 Hindsight、bank 为 `multica-4-dot`，首个工具结果前已注入 3345 个字符。原生 `xd://recall` 返回 11 条，找到 CLOU-3 返工一轮的证据。共享桥两库的 `get_document` 均读回已知文档，随后对 Herdr bank 的 `recall` 返回 5 条，命中已知来源。 | 自动宽查未包含返工次数，由显式召回补足。本轮手动写入未实测。 |
| Hermes | win-work 新 CLI 会话 `20261118_175002_97f291` 退出码为 0，首轮发往模型的消息含 15 条 `<memory-context>` 记忆。模型无工具调用，正确回答 CLOU-3 的最终状态为 `done`、审查使用 Codex。Hermes 正式工具入口从两库读回已知文档，显式召回分别返回 52 和 57 条。默认 bank 读取被拒绝，两种未绑定对照均未暴露原生工具。 | 首次验证已注入记忆，模型回答称未召回；以新会话复测并检查发往模型的记录。手动留存只用本机替身验证路由，未写入共享 bank。本轮验证走 Windows 本机 Hermes CLI，Multica 派发待验。 |

## 回滚

保留改动前的私有配置或文件备份。OMP 的原文件备份位于 Hindsight 集成私有目录下的 `backups/omp-native-20261118T173102`，按文件恢复原 `config.yml`、既有 MCP 条目和项目映射。只撤掉本轮新增扩展，保留同时发生的其他设置变更。关闭旧会话后用新会话复核有效配置、当前 bank 和工具可用性。

DSH 备份位于集成私有目录下的 `backups/hindsight-20261118-171556`。按备份恢复 launcher 和 profile 的包清单、锁文件及 Cordis 配置，并移除本轮在 DSH 智能体增加的 `project-memory` 条目。必要时在恢复后的配置上使用 `dsh plugin --profile multica install --frozen-lockfile --ignore-scripts`，再用新进程核对插件版本。共享只读桥仍被其他客户端引用时继续保留。回滚目标为客户端接入，原记忆文档仍由共享服务与维护者管理。

Hermes 在 `$HERMES_HOME/config.yaml.pre-hindsight-20261118-174512.bak` 留存改动前版本。停止受影响的会话后，从备份只恢复 `memory.provider` 和 `mcp_servers.hindsight`，移除本轮新增的 `plugins/hindsight-multica` 与 `hindsight/config.json`。用新 Hermes 会话核对当前 provider 和工具列表；若本轮新增 Python 包已被其他扩展使用，保留依赖。
