# Decision Service 引用与回执

凡人 CLOU-121 的 P023 代表轮资格登记沿用 [Multica 原批准评论](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a278bd-bf16-77f3-b2f0-076000bea8b6)。外部引用的 decision_id 为评论 UUID。内部额度键沿用原 clou121-assembly- 前缀，不重复计额。Guard 核对主库原件、作者、版本与摘要，执行前再次校验。独审、采用和异议核实另行核对。仅开放原生来源。Decision Service 建议、旧样板选择和引用镜像均无授权效力。尚未启用以 Decision Service 为正式授权源的动作，不得把这类动作改走本绑定。

## 一致性和恢复

撤销与执行在同一原生主库串行判定。评论变化使旧核验失效，明确撤销、歧义和留痕断链阻止登记。核验档案撤回与消费争用同一行，冲突拒绝。只有受控登记和额度扣减在同一事务。实际录音、封存和发布均未接入。

Vultr 的专用 timer 每轮结束约五分钟后重新读一次腾讯固定范围的当前引用和全部已登记执行号，本期最多一个。由 [专用读取入口](../reference.py) 核独立服务身份，使用 [同一数据库快照](../reference.sql)。不传评论、原始票据或任务令牌。仅保留项目绑定、原始 ID、版本、来源摘要、观察时间、变更序号和登记事实。换任保留原执行者及历史登记，阻断旧绑定。未采集只读诊断和准备过程，查票据状态沿 Guard 原执行号。

Decision Service 项目读者可查询 GET /v2/projects/{project_id}/guard-references/{decision_id}。核 observed_at 与 sequence。review_required 仍需业务证据，blocked 表示存在阻断或待核信号，unknown 表示连续性等未证实。registered 只表示资格登记。未返回原号时状态未知。超时、丢包、服务恢复或乱序时只重拉快照并按原执行号对账。镜像不可用不影响原生撤销，不阻塞无关任务。

## 部署与回退

1. 腾讯 /opt/multica-guard/code 增加 reference.py，首次安装执行 reference.sql，配置独立只读密钥 /etc/multica-guard/reference.key。已有安装在备份后仅应用该函数和代码。确认任务身份、看板账号和 G8 无读取此密钥的权限。
2. Vultr 部署已支持 guard_import 的 Decision Service 后，将对应密钥经受控通道放入 /etc/decision-service/guard-reference.key，仅 root 可读。公开证书沿用 /opt/multica-backend/guard.pem。在 /opt/multica-guard-reference 放 sync_reference.py，安装同名 service 与 timer 至 /etc/systemd/system。
3. systemctl daemon-reload 后先启动 multica-guard-reference.service。读回原项目、原决定、序号、状态和登记数，再启动并启用 multica-guard-reference.timer。失败检查凭据、固定证书、原生范围及版本。恢复只重启同步服务。
4. 回退先停用 timer，等待当前同步结束。保留历史引用，撤回专用密钥和读取函数的访问，切回上一已核版本。不得回退授权账本、重开旧票或重做业务。
