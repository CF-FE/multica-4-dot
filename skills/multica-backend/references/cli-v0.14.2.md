# Multica v0.14.2 CLI 与服务端差异

官方 `v0.14.2` 于北京时间 2026-12-08 18:30 发布，tag 指向 `f496e547c504969b17d565783910449a5c1535f5`。已按此提交核对 CLI 与服务端行为。基础身份、任务、技能和实测仍参见 [v0.14.0 基线](cli-v0.14.0.md)。CLI、运行中 Daemon 与服务端分别读回版本。[官方发布](https://github.com/multica-ai/multica/releases/tag/v0.14.2) · [固定提交的 CLI 手册](https://github.com/multica-ai/multica/blob/f496e547c504969b17d565783910449a5c1535f5/CLI_AND_DAEMON.md)

## 用 v0.14.2 CLI 查账和回件

- 默认 `issue list` 保留 done，隐藏 cancelled 和 `closed` 类自定义状态。查全量时显式加 `--include-closed`，按单一状态查时用 `--status <key>`。新 CLI 通过服务端状态类别筛选；对混合版本以实际结果为准，查询覆盖不明时按原卡 UUID 和 `issue runs` 补核。MCP 的原生 REST 列表沿自己的现行查询范围。
- 普通 `@名字` 只写入文本。需要通知成员或唤起 Agent 时使用 CLI 支持的规范 mention 链接，读回评论和实际 Run。CLI 会提示未成形的文字提及或未触发的规范提及。Squad 的 Agent 转交全部被拒时，新服务端可能回到队长，按触发结果和实际 Run 对账后再处理。
- `auth status` 和要求升级服务端的报错显示服务端版本供诊断。出现 v0.14.2 的 `503 pat lookup unavailable` 或 `503 task token lookup unavailable` 时，先查服务端查询和可用性。无效凭据仍按 `401` 处理。

## 服务端写入边界

- Issue 评论与工作区 Docs 正文的 65,536 字符限制按 Unicode 码点计。超限写入返回 HTTP 413 `field_too_long`。长评论可在目标 CLI 支持时通过附件交付，并在原评论留结论、回执和范围。新 Daemon 也可能将长交付保留在可折叠评论内，实际正文及产物从原卡读回。
- 历史超限 Docs 可读，允许保持长度或缩短，超限期间跳过实时协作。Docs 创建、更新、编辑及恢复均受新规则约束。沿原文档读取 revision、保存来源，再缩短或拆分。MCP 若收到确定的 413，可记录拒绝并按新的内容另发原入口请求；通信中断继续沿原请求对账。

## 宿主配置

- Windows 登录后自启动的 Daemon 从实际启动环境取 PATH，使用系统可见的运行时和目录。CLI 与 Daemon 受支持的环境可用 `MULTICA_CA_BUNDLE` 或 `SSL_CERT_FILE` 补充信任链；排查时保留目标 origin 与证书核验。
- `runtime profile create/update --fixed-args` 接收字符串 JSON 数组。更新时省略保留原值，`[]` 显式清空。更新运行时配置时，按已有授权读取当前值，核实际进程与新 Run。

## 2026-12-09 核对范围

北京时间 09:57:18，腾讯云前后端均已切换到 `v0.14.2`，内外 readiness、网页和 PostgreSQL 检查通过。生产查询与真实业务写入分别以本轮回读和后续授权原件为准。
