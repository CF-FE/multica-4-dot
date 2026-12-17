# 腾讯只读授权看板

在已连腾讯内网的设备打开 [授权看板](http://10.207.56.3:18741/)。使用同一浏览器在 [原 Multica](http://10.207.56.3:3000/) 登录后返回看板刷新。看板与原站均为内网 HTTP，只在可信隧道使用。不要粘贴令牌或传递会话。未登录时仅静态页面可见。

服务仅开放既定查看人，逐次用原生会话查询 /api/me、项目与任务，再以数据库成员关系和已绑定的工作区可见项目复核。没有负责人身份代理。仅把原生 multica_auth 会话送到已绑定的内网 backend，禁止 PAT、任务令牌和共享账户。页面每分钟刷新，可手动刷新。权限变化下一次读取重新判断。原生会话失效请回原站重新登录。

基线启用、票据状态与执行登记分别展示。额度是当前余量。仅保留同一执行号的当前票据视图，不是完整变更日志。未持久化的判定拒因、原生低风险活动和外部结果不可从空列表推断。看板不能操作业务。

## 查询范围

默认在「全部项目」按时间倒序展示。按工作区与项目 ID 分开的标签显示筛选后的匹配数，按最新匹配时间排列。可用触屏横滑、滚轮或两侧箭头滚动，聚焦标签后按左右键、Home 或 End 切换。切换标签保留其他筛选并返回第一页，正常刷新保留仍可见的项目。组合筛选项目、任务、等级、动作、状态、日期和执行号，重置后恢复已取数据。最多显示最近 500 条，发生截断时筛选与计数仅覆盖本次取回部分。涵盖基线、票据状态和登记回执。基线 active 仅表示覆盖状态。未持久化的临时拒绝、原生 L0/L1 及未接入动作不能由空结果推定结论。看板不提供批准、签发、消费、撤销或重试。

页面与云端共用 [board.sql](../board.sql)，分别核身份与可见范围。权限变化或加载失败时停止使用旧数据。

## 维护

与 Guard 使用同一 [compose.yaml](../compose.yaml)，独立 board 服务、身份 release_guard_web 和 /etc/multica-board 挂载。仅部署 cloud_board.py、protocol.py、policy.py、bindings.json、board.sql、board/index.html 到 board-code。仅需停用看板时执行 docker compose stop board，保持 Guard 运行。

仓库根执行 `python3 -IB authorization/test_board_server.py` 和 `python3 -IB authorization/board/test_board.py`。后者需 Playwright Chromium。实机另核未登录拒绝、本人合法登录后原卡与时间、权限收回和看板无写入。

[返回 Authorization Guard](../README.md)
