# 2026-12-17 自部署验收

## 职责与取舍

```mermaid
flowchart LR
    owner[有权人] -->|明确许可原件| guard[Guard 唯一授权账本]
    multica[Multica 身份与原卡] --> guard
    guard -->|执行前重验| writer[受控登记与回执]
    writer -->|脱敏观察| ds[Decision Service 决策召回与经验沉淀]
    hindsight[Hindsight 项目记忆] -->|按来源去重| ds
    ds -->|既往选择、结果和反例| owner
```

只依赖原生评论难以在执行时原子扣额。两套授权中心需要同步撤销并对齐额度，故由 Guard 在主库锁内统一判定与登记。保留原生证据和独立签名证据两种入口。外部签名验真组件已从 Decision Service 移至 Guard，不存在第二个可放行的服务。无决定也能依据有效原件执行，只有决定时不放行。

## 生产读回

- [原卡](http://10.207.56.3:3000/cloud-work/issues/CLOU-121) 只配置 fanren.p023，L2 单次代表轮资格登记。[独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282e6-1188-763d-9d78-3bb426c0fee3)覆盖核验撤销竞争和安装路径。[负责人最终只读诊断](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282fe-036c-7b61-83d7-ad5e48bd1f3e)核到 A/B，来源 multica 第 1 版，尚缺独立原件核验。主库复查 662 条起始记录，10 次变化后 672 条，7 个根帖，账实一致。独立核验、签名原件、票据、登记均为零。
- Guard 与看板部署版本 f7c6a8b。Mac 原生热会话通过同版 warm.py 读取活动任务。平台 authorization-guard 1.0.4、workspace-coordination 1.28.4、multica-backend 0.16.11、decision-service 0.1.9 和 qwen-tts-skill 分别读回修订 5、72、49、11、51。负责人实读五项，凡人 Skill 仅核到正文，未声明内部版本。凡人源码 06f1e70。
- Vultr 网关 0.1.0-guard-f7c6a8b1979e 的六项只读工具按当前连接核项目及原卡，错误项目拒绝，随机无记录执行号返回 UNKNOWN。查询时间不代替同步时间。G8 无授权写入口。
- Decision Service 代码 db08fab，线上运行代码等同 f5d8197。原生决定 UUID 01a278bd-bf16-77f3-b2f0-076000bea8b6 已同步，sequence 10、review_required、执行 0。每五分钟只读对账。255 项回归、58 项专项测试含历史反例、选择返工、反馈、重传、重启后同场景召回。此为隔离样本，不作生产效果依据。
- [腾讯看板](http://10.207.56.3:18741/) 仅内网 HTTP。公子确认登录后可见 CLOU-121。Mac 旧 LaunchAgent 已退出，plist 与启动配置备份保存在 ~/.config/multica-guard-board，旧端口已无监听。腾讯复测 200。滚动标签页以 22 个合成项目、1360 和 390 宽度核验滚轮、触摸、键盘及筛选刷新，线上仅一个项目。未为验收撤销真实用户权限。

## 隔离与回退

腾讯独立 PG 试验覆盖原生与签名正例、重复答复换号、跨项目、过期、换班、同号恢复、重放、超额、并发撤销、证据变更与写入失败。签名试验仅用临时密钥。恢复演练沿官方 v0.16.0 第 831 号索引迁移，854 → 855，暂停期间旧评论编辑、改回、插入、删除均有记录。恢复后的旧票不得复活。未升级线上 Multica。最终部署后再次从包含签名表的全库恢复，隔离库因连续性保护保持拒绝放行，4 次变更留痕完整。未来目标版本仍须单独演练。主仓库回归 505 项（跳过 5 项），MCP 包 169 项通过。

回退先停止对应的 Guard 写者，保留评论留痕、执行账本和撤销记录。腾讯升级前备份 /var/backups/guard-upgrade.eFnAHjpG，Vultr 网关备份 /var/backups/multica-backend.ZcvSHnom。依[运维手册](operations.md)对账后单独恢复。看板异常只停 board。确需临时回退时，核旧用户目录内容和权限，将 retired.plist 移回 ~/Library/LaunchAgents/com.cf-fe.multica-guard-board.plist，再以原用户 launchctl bootstrap 对应 GUI 域。旧版本仅适用兼容投影，不可用旧数据替代线上判定。

## 云端 Dot 回执（验收目标 1.0.9）

据公子转回的新会话实测，随包 `SKILL.md` 和 `references/reconciliation.md` 内容通过。连接可见 cloud-work 三个项目。实装发行号和具名调用主体均为 UNKNOWN。本样本不能替代后续发行的新会话验收。

六项 MCP 均可发现、调用，配错项目与原卡时六项全部拒绝（`scope_unavailable / INVALID_ARGUMENT`）。共 25 次调用，18 次正常、7 次预期拒绝，样本未见敏感原文或凭据。

| 查询 | 实测与边界 |
| --- | --- |
| `list_authorizations` | 匹配与空筛选通过，仅一项且已到末页。多页续读 Todo |
| `get_authorization` | [P023 原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278bd-bf16-77f3-b2f0-076000bea8b6) 限 L2 代表轮登记，两条来源。120 秒是[配置的短票期限](../README.md)，本轮未领票，查询未显示该值 |
| `check_authorization` | `independent_source_check_missing`，判定 UNKNOWN，未放行 |
| `get_authorization_receipt` | 不存在的执行号返回 UNKNOWN。真实登记样本 Todo |
| `list_authorization_events` | 仅见北京时间 15:20:11.597 起的一条基线。已到末页，未证明更早的撤销与拒绝历史完整 |
| `list_authorization_policies` | L2、强制执行、要求独审。仍须核独审原件 |

余额 1 → 1，可见登记 0 → 0。原卡 Run 480 → 481，新增 `01a282f1-eda3-7ab1-9cdb-5d9d7cddae94` 与[具名交办](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282f1-ed57-791c-b5ff-5948502269dc)、[负责人回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a282f2-de24-7573-ba5a-7fde93b8b873) 时间接近。归因 UNKNOWN，Todo 按原 Run 核触发来源、创建者或请求号。补证沿原记录读取，不为验收触发新执行。

## Todo

- 凡人经办与独审按原件补核同版独听、采用、异议和时序。未满足不得登记。四槽、录音、整集发布与外部动作均未接入。
- 当前本地 Codex 简答与云端 Dot 核收不能直接证明个人签名。管理员须先取得已有授权范围内可核验的证据，签发清单默认空。无合法样本前保留 Todo，禁止为验收制造授权。
- 负责人后续按已有授权范围实际登记时按原执行号核回程。云端 Dot 新会话需实读新版随包 Skill 及连接版本。
