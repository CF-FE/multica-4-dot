# 云端 Dot 与腾讯共用原生唤醒

原生唤醒由 Multica 保存，到时或指定 Run 结束时可新建或合并协调员 Run。腾讯原定时轮继续识别漏交接。云端 Dot 只为已获准又缺可靠回程的检查点安排核查。两边共用腾讯原库的写前认领，分别以各自的原生身份办理。无需新增定时任务、代理岗位或自定义命令。

## 正常入口

在原 Multica Backend Cloud 连接选准实例、工作区、项目和原卡。所有修改带稳定请求 UUID。重放必须保留原身份、原参数和原 UUID。

| 场景 | 正常处理 |
|---|---|
| 巡查 | `list_issue_wakeups` 配合 `list_issue_runs`。按 `get_issue_wakeup` 核父评论与版本，按 `list_issue_wakeup_runs` 查最近至多 10 次直接触发。合并的 Run 沿 `last_run_id` 查原卡。不可见、截断或待发只核账。 |
| 安排复查 | `create_issue_wakeup` 必须绑定原父评论，目标取配置中的现任协调员。重点只允许 `handoff`、`delivery`、`dependency`。禁用自由指令。 |
| 定时或等回件 | `plan.kind=at` 配带时区的 `at`。或用 `task_terminal` 指定同卡同评论在途的 `task_id` 与 `events`，可选 task.completed、task.failed、task.cancelled。默认等一天，超时静默结束。 |
| 周期 | 默认关闭。另行授权后在指定工作区配置 `periodic_wakeup_projects`。仅允许 `every`，间隔至少 900 秒，必须显式给出 1–4 次上限。 |
| 调整 | 仅能管理本云端主体创建且未消费的有效规则，核 `wakeup_id` 与 `expected_revision`。`update_issue_wakeup` 只改核查重点。`trigger_issue_wakeup` 仅把三分钟以外的一次性定时提前。`disable_issue_wakeup` 停止后续触发，已启动的 Run 另核。 |

## 无原生事件的外部回件

链接、明确回收人和复查时间分别核实。GitHub 普通 Issue 的回复不属于本站评论事件。可靠回调能交还原线程时直接复用。无回调时用一次性到点核查，有明确周期授权且需要多次复查才采用有次数和期限的原生规则。这样能覆盖无人值守的等待，又不会长期创建空 Run。到点只触发内部核查，不保证外部服务可读或已经回复。

按[协作 Skill](../skills/workspace-coordination/references/continuation-triggers.md#外部回件)查缺项，按[后端 Skill](../skills/multica-backend/references/cli-v0.16.0.md#外部等待复查)核 CLI 参数。云端工具只执行已有权限内的动作，不能直接设置任意岗位或自由指令。保留原工作和休息两条巡查，无需再增设 GitHub 轮询服务。

### 按阻塞程度复查

当外部服务没有可靠回调且无明确回复时间，按[外部回件](../skills/workspace-coordination/references/continuation-triggers.md#外部回件)区分当前生产受阻（1 小时）、后续任务受阻（4 小时）、普通回件（12 小时）和明确获准的长期观察（24 小时）。优先复用可靠事件，明确时间用一次性定时。纯自然样本不轮询。这样缩短关键等待，也限制无变化时的 Run 数。沿原卡原号合计最多四次，期限与次数取先到者。调档不创建并行规则，不新增后台服务。云端只按已开放参数办理，不能用更新重点替代调间隔。

### 2026-12-17 首次部署

[CLOU-170](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a27ed8-8bdb-7581-ab0a-353134de6e7f) 为 [#12907](https://github.com/multica-ai/multica/issues/12907) 的唯一跟踪卡。Mike 先从关联业务卡接手，随后在原卡 [核收现场证据](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a28194-6ee9-7ae1-a671-51c774742af9)，[项目负责人已收件](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a28194-cc9e-7d43-a3cc-e3d45b4a5e8a)。自动回复只作线索，未确认放行前的撤销重验能力。

原生 CLI 在原外部提问回执下绑定 Mike，规则 `01a28193-7347-759f-b824-7885db29acff`。初始修订 1（已替换）每 12 小时至多 4 次，北京时间 12 月 17 日 21:17 首次到点，12 月 19 日 10:17 到期。[云端新会话复核](../plugin/README.md#2026-12-17--原线程读写解耦)时规则已启用，触发历史为空，无关联 Run。09:19 完成的是交接。

**现行修订 2**。北京时间 12 月 17 日 10:11:24，按公子授权在 0 次触发、无关联 Run 时原号更新。原父评论、Mike 和只读指令未变。每小时一次，最多 4 次，首次 11:11:24，14:26:24 到期静默结束（为第 4 次预留 15 分钟）。[云端 Dot 1.0.8 验收回执](../plugin/README.md#2026-12-17--外部等待分级复查)确认只有一条规则，原生列表完整。Mike 旧帖保留为修订 1 的历史记录，查班以原生最新修订为准。

### CLOU-170 跨班收口

**PASS · 2026-12-17 云端 Dot 回执**。原规则 `01a28193-7347-759f-b824-7885db29acff` 修订 2 自然触发 4/4，4 个 Run 完成，仅第 4 次有 [Mike 原帖回程](http://10.207.56.3:3000/cloud-work/issues/CLOU-170#comment-01a282a1-9f62-79ad-8cbf-de70571fd8ac)。工作末轮和休息首轮查到同一规则及末 Run `01a282a0-9adb-7473-9fe5-75e8780d5558`，无后续触发、重建或重复派工。

休息首轮标称北京时间 18:00，平台记录 17:49:47，未提供独立调度 Run ID。这里只认定两班对已结束规则的处理一致。不能将 Mike 的末 Run 当作巡查运行号，也不能据此认定准点触发或解释时间差。

- **Todo · G8** 沿自然样本核运行中换班重叠、实际超时和 1.0.15 首次自然业务实办。若平台提供独立调度记录，再核实时间差及两班运行号。
- **Todo · Mike 与负责人** 有上游实质增量时沿原号核接续。满次停止未覆盖提前解决、撤销等分支，不重建已结束规则补测。

若提前结束，先核在途及归属，由原登记者撤销该 ID 并读回，保留已交接的 Run 和原始回件。

## 防重边界

两边各查一次再写仍有竞态。原生创建会分配新 ID，故两端先在腾讯 `checkpoints.sqlite3` 的 `unblock_wakeup_reservations` 以 Issue 为单位事务认领，再复核权限、规则及 Run。仅首次 `won` 可尝试。未决认领无自动过期，换项目也不能越过。已确认后跨端保留三分钟冷却。云端对同父评论已覆盖的检查点拒绝换号再建。

云端普通定向交接、重跑、送审和启动式改派也走认领。T5 的专用写入方和登记父评论保留原边界。历史独立登记不接管。普通备注、只读查询、现有 Run 补充不另开 Run。原生网页、CLI 或其他直连写者仍可独立操作，操作前要查原卡。手工新卡无法自动判断与旧卡业务语义是否相同。

## 发布与回退

1. 按[腾讯复查手册](unblock-operations.md)切到 drain 并核空在途。用 `deployment/unblock/build-pickup.py` 打包，核 SHA256SUMS，原子切换 pickup-current。保留 since 和原账本。用 preview 复查，再恢复 active。
2. 在 jp-vps 单独生成仅供 multica-backend 使用的密钥。腾讯端用 root 管理的 `/usr/local/sbin/multica-wakeup-gate`（[受限入口](../deployment/unblock/gate-entry.py)）作同名专用账号的登录 shell 和强制命令。腾讯 `authorized_keys` 中 JP 专用公钥使用 `from` 限制为 JP 私网源，设置 `restrict` 和固定命令。sudoers 仅许该账号以 multica-unblock 执行 `/usr/bin/python3 -IB /opt/multica-unblock/pickup-current/gate-apply.py`。不传递 PAT、凭据或原帖正文。
3. jp-vps 的 `MULTICA_WAKE_GATE=/etc/multica-wakeup-gate/ssh.conf` 固定别名 multica-wakeup-gate、内网地址、来源、主机指纹及专用身份，关闭转发和密码登录。先用 status 验连，核无效命令拒绝。按[网关手册](../deployment/multica-backend/README.md)备份和换版，按范围将四项写工具加入 enabled_writes。发布同一私有插件，刷新原连接，在目标会话核对工具发现、原卡与实际回件。
4. 故障先停新。保留网关保护和原生规则，核腾讯未决认领、jp-vps actions.sqlite3 与原生规则、历史、原父帖。已尝试写入的未知结果只能沿原号复核，禁止换号重发。仅可对确认未尝试写入的认领执行 abort。停用规则后另查原 Run 和漏接信号，单停一条规则不会停止腾讯的独立检查。
5. 回退先冻结两端涉事写入并排空已受理请求。恢复上一版网关指针及配套配置，确认旧程序不会越过尚存的预约后再回退腾讯端。保留新账本。插件回退用原插件的上一版内容重新发版，保留原 App 和连接。

## 2026-12-23 主机变更

现在由 jp-vps 的 `multica-backend` 发起唤醒门控连接，`BindAddress` 为 JP 私网地址，腾讯仅为该来源增加受限公钥。反向的[任命读取](../deployment/unblock/appointment-ssh.md)使用另一身份，单独核对双向 ACL 和回包。新主机用 `status` 只读查询得到 `absent`，非法命令退出 64。旧 Vultr 的专用授权未撤销。此轮未新建唤醒或重放未决动作。

## 2026-12-12 发布与复验（北京时间）

| 组件 | 实测 |
|---|---|
| 腾讯 | `pickup-fc1742efb22ee416`，沿原定时轮、账号、账本及 since。原发行 `pickup-1406ff79a99e9379`。从 Vultr 走内网，正确 status 可读，非法命令返回 64。 |
| Vultr | 最终 `0.1.0-wake-074fc5835666`，原发行 `0.1.0-t56-2ad6f4baa83d`，初始备份 `/var/backups/multica-backend.wake.VJQKqm2h`。中间包补齐旧 T5 父评论保护后已替换。健康正常，未认证 MCP 返回 401。原 T5 恢复轮游标 125，匹配 9。 |
| 云端 | [同一私有插件](https://chatgpt.com/plugins/plugin_asdk_app_6b1625ca1a1881918aee399bd9a134e4) 1.0.3，发行 `pluginrel_6b1d1f73986c819190a0a994cb0d6e75`。读回 6 份文件与预期逐字一致，保留原 App。旧 OAuth 连接可读原卡及实际 Run。 |
| 隔离测试 | MCP 165 项，pickup 35 项，认领及受限入口 15 项，unblock 125 项。覆盖多写者竞争、进程中断、未知结果、伪标记、已解决评论、撤销、周期权限、普通派工与 T5 专用边界。 |

[CLOU-168](http://10.207.56.3:3000/cloud-work/issues/CLOU-168#comment-01a269c4-1a76-742c-ad87-6f8f60afe502) 属于协作路由隔离验证。Vultr 使用已安装包、独立本机验收主体与独立操作账，进程内调用 MCP，原 Backend 服务账号经真实内网和真实原生 API 办理。请求 `9459eb74-904e-482b-a6f1-76d67af431e6` 换进程重放仍返回 `01a269c4-5aba-7ecf-aeb7-a1fa0e8ceba9`。18:23:02、18:24:03、18:25:06 腾讯原定时轮识别同一附件及父评论，均记录 `deferred / wakeup_exists`。18:25:10 到时，18:25:14 现任协调员 Mike 启动 Run `01a269c9-0cf3-72f4-8e15-168450749cbd`，原生触发依据为 `time.due`。本次未用 G8 私聊身份写入，未在业务卡做故障注入。

18:26:10 腾讯原轮读到在途。18:26:32 [Mike 在原父评论下静默回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-168#comment-01a269ca-419d-746f-8acd-7d4689bc6418)，作者、父评论、source_task_id、文件名、55 字节和 SHA-256 `869fb74c147b1f3bea9aac9575f298b0fb19ec2e671b08fc974cf0910ce6da46` 均一致。18:26:39 Run 完成。18:27:11 原轮无新动作，关卡后的 18:28:13 原轮检查亦无新增或未知项。已沿原清单核收并以 no-start 关闭，云端原连接读回 done、delivery_items_ready=true、一个 completed Run。受管账本一条 cloud 认领且已结清，原生规则 fire_count=1、enabled=false，零追加派工。此验收只覆盖受控定时核查。终态事件、周期、提前触发、变更与停用按隔离测试记录。

## 刷新后的云端只读复核

公子确认已刷新原连接并转达 G8。腾讯 Multica 后端在 18:56:30–18:56:38 记录到原 Backend 专属账号对 CLOU-168 的三次规则列表读取、一次上述规则的 Run 历史读取，四个 GET 均为 HTTP 200。此处统计的是原生请求，单次 MCP 查询可以发起多次 GET。18:56:59 本机另以操作员身份复核，仍为一条已停用规则、一次触发、一个已完成 Run、一条具名回件。云端原连接读回清单已完成。原卡未见新增派工。

本 Codex 会话已加载 1.0.3 Skill，仍枚举 41 个旧工具。原生日志能确认 Backend 账号及读取目标，无法单独确认具体 G8 对话、七项工具的完整可见性或 G8 端写入。回查时使用 tencent / cloud-work，项目 `89b40951-f5ce-4e55-9764-93e1fc6b42b3`，卡 `01a269c1-76be-74e1-9df0-d39a00f9159a`，禁止再次触发。

在仓库根目录复跑（使用项目 Python 3.11+ 和 MCP 测试依赖）。

```sh
PYTHONPATH=mcp python -B -m unittest discover -s mcp/tests -t mcp/tests -p 'test_wakeup*.py' -q
for pattern in 'test_pickup*.py' 'test_wakeup*.py' 'test_unblock*.py'; do
  PYTHONPATH=mcp python -B -m unittest discover -s tests -p "$pattern" -q || exit 1
done
bash deployment/multica-backend/build-release.sh /tmp/new-multica-wakeup-release
```
