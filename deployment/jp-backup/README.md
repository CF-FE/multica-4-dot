# JP 协作服务的异机备份与恢复

生产应用、账本和 T5 在 jp-vps。Vultr 继续承接原公网入口，另保存带签名的密文。Mac 保管恢复私钥和用于验签的独立公钥副本。旧实例、旧授权和迁移归档单独保留。业务回退先查最新生产数据，不要直接启动旧副本。

## 日常核对

| 宿主 | 北京时间 | 结果 |
| --- | --- | --- |
| jp-vps | 每天 08:05 | `jp-backup.timer` 调用 `archive.py snapshot`。核账本、封装 T5 授权、加密并签名，原子发布 `/var/lib/jp-backup/latest.bundle` |
| Vultr | 每天 08:20 | `jp-archive.timer` 调用 `archive.py pull`。通过专用 SSH 身份只读 JP 最新密文，核当天时间、签名和摘要，回读后保留最近 14 个成功日的归档 |
| 恢复工作机 | 首次、版本变化或需要恢复时 | 先验签，再解密和核数据。需要迁机时，在目标受控环境试验同名重封和账本读回 |

两端按 UTC 日期命名，使用持久系统定时器。每日一个快照，不替代发布前的即时备份。重复执行当天的 snapshot 会复用验签通过的已有密文。pull 拒绝过期、未来超过五分钟、同日期内容冲突或损坏的文件。归档须小于 128 MiB，落盘后留出至少 2 GiB。轮转只处理专用目录内符合命名约定且验签通过的文件，不处理历史迁移包。失败时查两端日志，确认原因后沿原日期核对，不能把上一天成功当作当天成功。

```sh
ssh jp-vps 'systemctl list-timers jp-backup.timer; systemctl show jp-backup.service -p Result -p ExecMainExitTimestamp; sha256sum /var/lib/jp-backup/latest.bundle'
ssh vps-herdr 'systemctl list-timers jp-archive.timer; systemctl show jp-archive.service -p Result -p ExecMainExitTimestamp; ls -lt /var/backups/jp-archive/ | head'
ssh jp-vps 'journalctl -u jp-backup.service -n 12 --no-pager'
ssh vps-herdr 'journalctl -u jp-archive.service -n 12 --no-pager'
```

## 覆盖范围

- Decision Service 的决策、反馈、审批、Guard 投影与 OAuth，目录快照、策略、服务配置和关键单元。
- Multica Backend 的动作和派发账本、OAuth、项目查询、唤醒及任命读取配置。Task Mailbox 的 SQLite、OAuth、观测接入及专用转发配置。Hindsight 网关的 OAuth、签名和上游连接配置。
- T5 的 `state.db`、`managed.db`、切换记录、路由及绑定。原机 `systemd-creds` 授权在内存解封后纳入加密载荷。恢复时同名重封，不复制主机级凭据密钥。
- 归档包含运行发行路径及应用文件，排除可重建依赖环境、历史试验目录和日志。恢复时按相同发行重建 venv，另核应用依赖、服务用户、文件属主、模式、ACL 和链接。不是启动盘镜像。
- Win-work 的 Hindsight 原库、平台观测 PostgreSQL、腾讯 Multica 与 Guard 原库、Vultr Caddy 及宿主网络各归其维护方。这里不备份这些外部原库，也不接管其恢复。

SQLite 使用只读连接和在线备份 API，检查各库 `integrity_check`。仅允许 Decision Service 原账号在持久目录创建 WAL 辅助文件，主库挂成只读。归档期间若源文件元数据或 SQLite 数据版本发生变化，丢弃本轮候选并由 systemd 有限重试。策略可发现采集期间的变化，不能提供跨服务业务事务。恢复前仍须核游标、写入意图、派发状态与原生回执。停写迁机仍用停写后的最终归档。

## 隔离验证

在有恢复授权的 Mac 上用 Python 3.11+（含 SQLite serialize / deserialize）、OpenSSL 3、OpenSSH 和已固定指纹的 SSH 别名。只下载密文。按实际 UTC 日期指定 day，工作目录不得放在仓库内。

```sh
set -eu
umask 077
day=20261223
keys="$HOME/.config/jp-collaboration-recovery"
work=$(mktemp -d)
ssh vps-herdr "cat /var/backups/jp-archive/jp-$day.bundle" > "$work/archive.bundle"
export PATH="/usr/local/bin:$PATH"
openssl version
python3 -IB deployment/jp-backup/archive.py verify --keys "$keys" --bundle "$work/archive.bundle"
python3 -IB deployment/jp-backup/archive.py verify --keys "$keys" --bundle "$work/archive.bundle" --drill-host jp-vps
```

第一条核验只在本机内存恢复。第二条在本地验签解密后，经固定 SSH 主机密钥的加密通道交给获准目标，使用独立 systemd 单元、禁网、只读系统与临时文件系统。逐文件读回，再打开恢复库并核对清单。T5 两份授权重封后需再次解封比对。退出即释放本轮临时目录。只看命令退出成功还不够，两次清单、各库计数与业务原号都要核对。不要把解密载荷重定向至日志或普通磁盘。

## 故障恢复与回退

1. 先停受影响的写入和 T5 定时器，核在途、最后一次成功快照与其后增量。保留故障现场，确认没有第二套写者。恢复时点以实际归档为准。
2. 在受控的独立 Linux 恢复环境完成上面的隔离演练。需要持久暂存时只在另获恢复授权后使用 `stage`。它接收验签和解密后的 gzip tar 字节流，必须来自可信验证端，在受限临时挂载中新建空目录，不得接收公网输入。先核主机凭据保护条件。不得整包直接覆盖生产。
3. 按清单重建应用和原身份，按同版部署手册设置服务用户与最小权限，重新核主机密钥、原生源地址、共享路由 ACL、目录和任命。暂存文件默认仅恢复经办人可读，不能照搬 UID。保留当前 OAuth 刷新状态，失效项经原授权路径恢复。
4. 在独立副本对齐数据库与信箱增量。按原动作号、派发回执、Guard 修订、T5 写入意图和版本核实外部效果。未决保持未决，禁止自动重放。确认唯一写者后恢复应用、项目查询 socket、转发与最后一个 T5 Worker。
5. 先验 JP 回环，再验 Vultr 转发、原插件和真实权限边界。对账摘要须新鲜，检查下一轮定时器结果及 Komari 新采样。验收失败先冻结新增写入，按最新一致状态回退。

## 安装和维护

两端将同版 [archive.py](archive.py) 安装到 root 管理的 `/usr/local/lib/jp-backup/`。JP 安装 `jp-backup.service` 与 `.timer`，Vultr 安装 `jp-archive.service` 与 `.timer`。用 `systemd-analyze verify` 核单元，再 `systemctl daemon-reload`。以下材料由运维私下配置，不进 Git。

- Mac 保管 `recovery.pem`、`recipient.crt` 和 `allowed_signers`。目录 0700，私钥 0600。恢复私钥不能由归档重建。另行离线保管，换钥前保留历史解密与验签资料。
- JP 的 `/etc/jp-backup` 放恢复证书、专用 Ed25519 签名密钥 `sign`、`allowed_signers` 和限定来源的读取公钥。CMS 使用 AES-256-GCM 与 RSA-OAEP。签名绑定格式、UTC 时间戳和密文摘要，命名空间为 `jp-collaboration-backup`，验签主体为 `jp-backup`。
- JP 的 `/var/lib/jp-backup` 归 root 和专用只读组 `jp-archive`，0750。服务端限制唯一来源和公钥，关闭终端、口令、转发和用户 rc，强制命令只允许读取 latest.bundle。Vultr 的 `/etc/jp-archive/ssh.conf` 配置别名 `jp-archive`、专钥和固定主机公钥，启用严格校验。将验签公钥独立固定在同目录 `allowed_signers`。归档目录 `/var/backups/jp-archive` 为 root 0700。
- 首次在 JP 启动 `jp-backup.service`，成功后在 Vultr 启动 `jp-archive.service`，核对双方归档摘要并在 Mac 验证。再分别启用 `systemctl enable --now jp-backup.timer` 和 `systemctl enable --now jp-archive.timer`。同日重跑验证幂等。若停用，停两端定时器并保留已有密文和恢复材料。
- 本目录运行 `python3 -B -m unittest -v`。覆盖模拟 15 日轮转、重放旧包、篡改、跨目录条目、损坏库、六库恢复与两份授权重封。测试密钥和账本均为临时夹具。

2026-12-23 首次实测，异机取回件与源摘要一致，隔离恢复 6 库和 2 份 T5 授权通过。日历定时器已启用，首次自然触发和真实故障接管待核。参见[旧授权范围](../../docs/deploy/jp-migration-inventory.md)、[网关](../multica-backend/README.md)和 [T5](../t5-handoff/README.md)。
