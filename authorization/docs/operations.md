# 部署、升级与恢复

以下命令以仓库的 `authorization/` 为工作目录。腾讯部署步骤在获准的维护环境执行。

## 验证与部署

在服务根目录运行只使用合成输入的本地测试。默认跳过 PostgreSQL 集成部分。

```bash
env -u GUARD_SYNTHETIC python3 -IB test_guard.py -v
bash -n provision.sh
```

[集成测试](../test_guard.py) 的 `GUARD_SYNTHETIC=1` 分支会修改隔离数据库。先核对目标容器和库名，在可丢弃的独立 PostgreSQL 实例中准备 [fixture.sql](../fixture.sql) 与对应数据库对象。不得对业务库执行测试夹具。

[Compose](../compose.yaml) 运行独立的只读文件系统容器，通过 Multica 网络访问后端与主库。[首次安装脚本](../provision.sh) 面向腾讯自部署宿主，会创建凭据、备份数据库、安装角色及触发器并启动服务。它不是日常重启或升级命令。

- 部署根目录为 `/opt/multica-guard`，容器将发布目录的 `./code` 挂载到 `/code`。先按挂载布局准备代码、绑定与策略，不能直接把源码目录当成已装配发布包。
- 核对镜像摘要、网络、证书、访问范围及数据库备份。私钥和数据库凭据保留在受控宿主的 `/etc/multica-guard`。客户端只分发经核对的公开证书。
- 在 /opt/multica-guard 放置清单中的 SQL、compose.yaml、compatibility.py 和部署脚本。code/ 仅放 authority.py、native.py、reference.py、read_api.py、board.sql、fanren.py、protocol.py、bindings.json、policy.py、p023_representative_policy.py。首次安装一并执行 board_access.sql 与 read_api.sql。仅分发公有证书 cert.pem 到受管客户端目录和原网关 /opt/multica-backend/guard.pem。私钥及数据库凭据留在腾讯。看板独立执行 provision-board.sh，参见[看板部署](board.md)。
- 独立运维核验记录应在原授权之外独立保管，含经办身份、时间、原始引用与版本、已核变更范围及异议处置。先核实当前原件及启用后留痕。缺失文本无法还原且影响判定、存在未解异议或核验档案不可验证时拒绝出具。仅管理员可根据独审档案录入当前版本的证明。不得根据 challenge 自动生成。数据库信任受控运维岗，没有独立验证档案内容。暂停或恢复后重新核验。
- 安装后核对实际生效的绑定、触发器、数据库权限及授权服务可达性。用获准身份只读验证。隔离试验与真实业务放行分别留证。

受管客户端安装 guard.py、client.py、protocol.py、policy.py、bindings.json、p023_representative_policy.py、cert.pem 及同版 deployment/fanren-audio/warm.py。仅接受原生直接任务环境或 Daemon 活动会话覆盖文件，拒绝失效或不一致的身份。

## 升级与恢复

按 [Multica 升级清单](../../docs/multica-upgrade-checklist.md) 和 [腾讯升级手册](../../docs/tencent-upgrade.md) 办理。兼容检查需要获准读取源码及数据库的维护环境。

```bash
# 比较当前源码和目标提交，并核对现网所需表列
python3 -IB compatibility.py --live /opt/multica --target "$TARGET_COMMIT"

# 已安装环境的只读一致性检查
python3 -IB compatibility.py --live /opt/multica --installed
```

升级或恢复前先停止受保护写入，核在途和执行回执，按 [暂停脚本](../suspend.sql) 使旧票失效。备份并隔离演练原生表、独立 Schema、函数、触发器和权限的恢复。核对恢复点之后的实际执行，避免回退账本导致额度重复使用。

恢复前运行 [历史审计](../audit.sql)，核实变更连续性、权限和已消费回执，再审阅 [恢复脚本](../resume.sql) 的前置条件。恢复后重新检查服务与真实身份。无法证明连续性时保持暂停。凡人绑定采用当前基线加启用后留痕，启用前的历史局限不自动适用于其他项目。

[返回 Authorization Guard](../README.md)
