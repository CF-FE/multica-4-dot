# Multica v0.16.0 CLI 与服务端差异

腾讯云目标版本 [v0.16.0](https://github.com/multica-ai/multica/releases/tag/v0.16.0) 对应提交 `122478446817690efd8a94fa4af77927ed048be3`。以下按[固定提交的 CLI 手册](https://github.com/multica-ai/multica/blob/122478446817690efd8a94fa4af77927ed048be3/CLI_AND_DAEMON.md)、服务端代码和 Mac 0.16.0 CLI 帮助核对。既有任务派发与回执见 [v0.14.2 差异](cli-v0.14.2.md) 和 [v0.14.0 基线](cli-v0.14.0.md)。具体宿主的运行版本和实际权限分别读回。

## 项目与文档可见性

- `project create` 默认对工作区可见。私有项目用 `--visibility private`，可重复传 `--member` 添加成员。更新项目时指定成员会添加成员。查不到目标时先核对工作区、身份和项目成员资格，避免重复建项。
- `doc list`、`doc search` 和 `doc folder list` 接受 `--scope workspace|private|all`。操作者默认查全部可见文档，任务令牌默认只查工作区。只有在授权涉及个人文档时才指定私有范围，实际读取仍受服务端身份校验约束。共享交付前排除私有草稿及摘要。
- `doc create` 和 `doc folder create` 可指定 `--visibility workspace|private`。在符合身份要求的单聊或私有文档讨论中，新建内容可能默认私有。核对上级目录、可见性和实际读回结果。通过 `doc move` 或 `doc folder move` 切换可见性限操作者身份，Run 不可代为发布。[服务端文档权限](https://github.com/multica-ai/multica/blob/122478446817690efd8a94fa4af77927ed048be3/server/internal/handler/doc_access.go)

## 宿主与工作目录

- 无本机浏览器时可用 `login --remote`，由账号持有人在可信设备授权，验证码只输入原终端。已有登录沿原 profile 核验。
- `repo checkout --sparse-paths` 可按仓库相对目录检出。首次检出时 `--no-sparse` 优先于命令行路径、项目资源和工作区仓库默认值。已有检出保留原稀疏设置。检查缺失目录时先核实稀疏范围，`--fresh` 会丢弃未提交改动。
- 用 `daemon gc --dry-run` 预览回收范围。默认工作区容量上限为 50 GiB，已结束任务的工作目录及开放任务的未改动检出都可能被回收。交付时核实产物已保存到获准的持久位置。实际清理按单独授权办理。
