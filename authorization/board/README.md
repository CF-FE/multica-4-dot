# 腾讯只读授权看板

在已连腾讯内网的设备打开 [授权看板](https://10.207.56.3:18741/)。先经管理员核验独立服务器证书指纹并在客户端建立信任，证书异常立即停止。使用同一浏览器在 [原 Multica](http://10.207.56.3:3000/) 登录后返回看板刷新。原站仍为内网 HTTP，只在可信隧道使用。不要粘贴令牌或传递会话。未登录时仅静态页面可见。

服务仅开放既定查看人，逐次用原生会话查询 /api/me、项目与任务，再以数据库成员关系和已绑定的工作区可见项目复核。没有负责人身份代理。仅把原生 multica_auth 会话送到已绑定的内网 backend，禁止 PAT、任务令牌和共享账户。页面每分钟刷新，可手动刷新。权限变化下一次读取重新判断。原生会话失效请回原站重新登录。

按项目分组显示最新 500 条可见记录，超出会提示截断，筛选及翻页只覆盖已返回的记录。基线启用、票据状态与执行登记分别展示。额度是当前余量。仅保留同一执行号的当前票据视图，不是完整变更日志。未持久化的判定拒因、原生低风险活动和外部结果不可从空列表推断。看板不能操作业务。

## 维护

与 Guard 使用同一 compose.yaml，独立 board 服务、身份 release_guard_web 和 /etc/multica-board 挂载。仅部署 cloud_board.py、protocol.py、policy.py、bindings.json、board.sql、board/index.html 到 board-code。证书轮换须同步可信指纹。仅需停用看板时执行 docker compose stop board，保持 Guard 运行。

仓库根执行 python3 -IB authorization/test_board_server.py 和 python3 -IB authorization/board/test_board.py。后者需 Playwright Chromium。实机另核未登录拒绝、本人合法登录后原卡与时间、权限收回和看板无写入。
