# T5 请示回程

生产 Worker 由 [systemd 启动器](../deployment/t5-handoff/run.py) 调用 `sweep`，再由 `projects.handle` 处理受管请示。新安装与现有实例升级见[工作区部署手册](../docs/deploy/t5-workspace-from-scratch.md)。

## 早期宿主 CLI 与隔离复验

`python -m t5_handoff` 用于原试点恢复和隔离复验。每个进程只做一轮，使用 `decision_service.dot_poll` 的 MCP 客户端、私有 SQLite 及排他锁。[原卡交接契约](../docs/v2-handoff-contract.md) · [已有巡查说明](../docs/g8-project-patrol-prompt.md)

原宿主手工绑定、旧客户端参数及操作示例保留在[试点记录](https://github.com/CF-FE/multica-4-dot/blob/c5eccc85f6f86e22e2e5730e77f447ab7b476c78/t5_handoff/README.md)。旧入口会实际调用服务，`--stop-new` 仍可写回信箱。勿与生产 Worker 并行处理同一事项。新请示按[标准经办步骤](../deployment/t5-handoff/README.md#新增标准业务决定)查权和恢复。

## 中断与恢复

入箱事件与游标在同一事务提交。已认领但不明时，仅在完整原线程中找回唯一匹配的有效评论后才可按同身份、同键、同参数核回网关回执。找不到原件就保留待核，禁止换键或重新点名。信箱丢 ACK 时按原 E 和冻结内容核版本。签收必须由当前目标直接回复并匹配动作、版本、交接号与下一步。信箱无条件追加不能阻止外部写者追写低阶段版本；读取时按已核签收归并，禁止用最新版本号直接判断进度。停试保留状态、原交接记录及回执，已投递的继续对账。

## 隔离复验与证据

```sh
py=../decision-service/.venv/bin/python
PYTHONPATH=tests:mcp:mcp/tests:../decision-service/src "$py" -B -m unittest discover -s tests -p 'test_t5*.py'
PYTHONPATH=mcp:mcp/tests "$py" -B -m unittest test_audit_thread
```

测试使用临时 SQLite、回环 HTTP 与测试身份。真实子进程在首笔原生评论落盘后、发布前被 SIGKILL；新进程游标 1、新事件空页仍找回同一评论，原生 POST 1 次、有效定向评论 1 条、恢复新增投递 0、原 job 结果 1 版。测试输出保留 J/A/H/C/E、版本和摘要。另一组用原 Decision Service 核证账验证 pending 到模拟明确答复再到投递；身份和原生目录为夹具。测试未操作生产业务。
