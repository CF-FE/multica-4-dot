# ADR-009 裸调运行入口

Vultr 的授权维护者可通过已登记的 `vps-herdr` SSH 入口执行一次模型判断。主机使用独立的短时 systemd 进程，以 `decision-service` 身份读取 Decision Service 的既有供应端凭据。启动器固定 OpenAI 官方 HTTPS、`gpt-6.2-sol` 和 `medium`，接受一份标准输入 JSON。每次至多发一次请求，限制请求体 16 KiB、输出 1024 token 和请求时间 30 秒。systemd 为整个执行设置 40 秒上限。

## 开发与质量岗位从原卡使用

公子于 2026-12-08 确认，开发和质量岗位在原业务 Issue 的原交接线程具名委托已有 Vultr 运维权限的维护者，结果回同一线程。维护者对口不清时，由工作区协调员 Mike 落实具名接手。本次上线由 Astra 维护者实际接手；win-work 运维岗位实测仅有 Decision Service 专用隧道。委托时写明原卡和触发评论、截止时刻、判断题、本次可发送的摘录及局部编号、允许的请求和用量上限、收件人。维护者核实自己有权读取原件及本次办理授权后，沿固定供应端入口办理。

同一委托以原卡和原请求评论定位。维护者先查原线程、在途和原宿主回执；已经办理的只沿原号回件，结果未知时记下已尝试状态并查原账。只有确认尚未尝试、原授权和预算仍有效时，才由当前唯一维护者在原线程用静默备注登记“开始本次尝试”、输入摘要和发行号，读回备注后发起一次。若接手时已有尝试备注但没有完整回包，将投递和费用记为未知，保留原请求待核；供应端暂时无法对账时仍维持该状态。单次命令限制每次启动的请求数，跨进程去重由原委托的唯一承办人核账。回件包含原请求和输入摘要、发行号、实际模型、请求推理强度、用量、尝试数、错误或结论与所引证据。开发或质量岗位在原卡记录领取及可采用范围，正式决定和签认沿项目原入口。[CLOU-155 真实委托与回执](http://10.207.56.3:3000/cloud-work/issues/01a254f1-ccd7-707f-8ecf-2a92a93cf569#comment-01a254f9-d5af-7eb9-81a8-dd1122ca3cff)

## 维护者执行

从工作仓库根目录运行。

```sh
rtk proxy ssh -T -o BatchMode=yes vps-herdr /opt/multica-raw-judge/current/run \
  < deployment/raw-judge/smoke-case.json
```

实测该版本时使用合成材料。实际业务样本只发送原委托允许且判断所需的摘录。调用方按 `status`、`error` 和 `record.attempts` 判断处理结果。已收答复及证据不足均退出 0，输入、契约、预算及供应端错误退出 2。遇超时或网络断开时按尝试记录对账。目标入口由主机持有，调用方只提交案例。

## 构建与切换

1. 本地运行 `python3 -B -m unittest discover -s tests -p 'test_raw_judge.py'`，再用 `sh deployment/raw-judge/build-release.sh NEW_DIRECTORY` 生成标准库 zipapp、启动器和 SHA-256 清单。用无效案例复测 zipapp 的退出码 2 和尝试次数 0。
2. 将三个制品文件上传到 Vultr 管理员私有暂存目录。在暂存目录运行 `sha256sum --check --strict SHA256SUMS`。以清单 SHA-256 的前 16 位建立新的 `/opt/multica-raw-judge/releases/<发行号>`。由 root 持有目录（0755）、包及清单（0644）和启动器（0750）。安装后再次核摘要。
3. 从现役 Decision Service 进程的受管配置核实供应端为 `https://api.openai.com`，凭据使用既有文件注入。校验只输出布尔或健康状态。用候选启动器输入 `{}`，核无效输入、错误退出 2 和尝试次数 0。用合成样本执行一次，核退出、模型、证据 ID、回答与 token 用量。保留脱敏冒烟回件。查询旧 `current` 与 Decision Service 当前健康状态和 PID。
4. 成功后进 `/opt/multica-raw-judge`，使用 `ln -s "releases/$raw_judge_release" current.next` 和 `mv -T -- current.next current` 切换。若发现并行发布或已有 `current.next`，先核对归属。读回 `current` 及实际文件摘要，再用无效样本从发布入口复验。确认原 Decision Service 的健康和 PID。

## 停用与回退

先将 `current` 移至新的停用记录，停止接收从该路径发起的新调用。保留候选、旧发行和冒烟回执，以便核对在途调用及费用。有上一个已验版本时，将原链接目标用同一原子切换步骤恢复为 `current`，再复验固定地址、无效输入和原服务健康。此次裸调调用只访问模型供应端，原卡写入和正式决定由各自入口办理。

## 2026-12-08 生产验证

北京时间 17:16:16，Vultr 安装并启用发行 `7ed4bb85ab8eb0c3`。zipapp SHA-256 为 `c570bbe02a3dbe709d62dc13ab188244cae9475ca617b3113e2e3d6ab6e23ae4`。用同一受管入口和既有供应端凭据完成一次真实调用，HTTP 200，回包模型 `gpt-6.2-sol`，请求推理强度 `medium`。答复准确引用 `synthetic-receipt` 并指出 `CHECK-PASS-17`，耗时 4224 毫秒。供应端回报输入 225、输出 52、合计 277 token。脱敏回执位于发行中的 `smoke-receipt.json`，权限为 0600。

发布后读回 `current`、两项 SHA-256 及启动器权限 0750，无效样本以 2 退出且尝试数为 0。候选入口的端点覆盖参数已拒绝。Decision Service PID 2699012 保持原值且健康检查通过。19 项本地测试通过，覆盖包内入口的错误退出码。岗位领取与采用范围见上方 CLOU-155 原卡。
