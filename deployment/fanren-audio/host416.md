# 416 宿主增量 · 禁用旁装与现场交接

父提交 79c68678d03abc64f392a2d8af7af03efbbfe4e8。仅用于 QA-AUDIO-01，沿 qa416.md 的三项参数候选、期限、核退及禁止重发约束。本版用 install_host416.py。客户端、桥 RELEASE 与宿主 DEPLOYMENT 均未绑定。安装、通过测试或独审均不授予生产权。

## 离线复验

在同提交 deployment/fanren-audio 执行。CLIENT 是 fanren-work@75125f5970acbb6d43d34e1cb40a2be78a846088 的 skills/fanren-audio/scripts/qa_client.py 物理绝对路径。DATA 是私有物理目录，存原帖三份 JSON，只当数据读。416-inputs.json 取 01a2b2c2-7dc8-7529-8d44-2c396f2e197c，QA-AUDIO-01.json 和 QA-AUDIO-01-acceptance-v1.json 分别按 8c0244c3 与 da68406e 开头的完整 pin 核对。TMP 为新建私有物理临时目录。先从独立交件记录核 Git 和文件摘要。无需下载包或编译。

```sh
P=/Users/ghy/.venvs/fanren-skills/bin/python
PIN=86383fad40d341b9a676f87ae6e13f2c1f4d515dc7d41b451cccf759095a68e6
isolated416() {
  sandbox-exec -p '(version 1)(allow default)(deny network*)' /usr/bin/env -i TMPDIR="$TMP" "$P" -B -I -S "$@"
}
isolated416 install_host416.py list &&
isolated416 install_host416.py stage "$TMP/program" "$CLIENT" "$DATA/416-inputs.json" "$PIN" &&
isolated416 install_host416.py verify "$TMP/program" "$PIN" &&
isolated416 test_route416.py "$CLIENT" "$DATA/416-inputs.json" &&
isolated416 test_host416.py "$CLIENT" "$DATA/416-inputs.json"
```

list 给出 15 件 SHA-256，聚合对按键排序、无多余空格的文件名到十六进制摘要 JSON 做 SHA-256。stage 仅建新目录。程序包括桥、合同解析库、固定输入、Guard、managed_voice、JobObserver、host416、owner416、route416、transport416、state416、ACL 检查脚本和 trusted_take 的三件依赖。只复用通用句柄与 Job 函数，不运行旧服务、旧登记或旧卡流程。

test_host416 仅在私有临时根创建本地库，实际验证完整包拒绝、并发、落盘、封停、回退与材料重建；原生资格缺失应拒绝。test_qa416 正例在隔离副本使用合成宿主及传输，时间窗到期将拒绝。两者均不证明 Win 接线、模型加载或真实授权。

## 禁用安装与回退 · Win 维护人

- 仅在另获维护授权时，以固定受管 Python 3.11.15 运行 `-B -I -S install_host416.py` 加上述 list、stage、verify 参数。唯一根为 `C:\ProgramData\Multica416`，program 用新目录，inputs、owner、work 初始为空，不共享现有生产路径。拒绝重定向。程序目录、根、inputs、principals.json、once 和 anchor 限 SYSTEM/Administrators 控制。principals.json 的 owner 和 writer 是互异的专用非管理员 Windows SID；禁止为普通岗、交互账号、共用解释器开放数据目录。owner 子树仅监督账户可写，work 仅两受管进程身份可写，两端均需核相应读权。限制根删除、改权限和目录替换，按 Windows 实际有效权限复核，不只检查显式 ACE。
- 先核程序文件与 acl416.ps1。管理员入口 `install_host416.py init` 运行 ACL 检查，将首次标记、门控表、客户端 attempts、不可重置触发器、文件标识及独占锁一次建齐。此动作只在独立授权的现场初装执行。失败留痕，绝不删除 once、换路径或重建库。读回用 `install_host416.py status`。实施前还须核 PowerShell 脚本执行策略、SQLite JSON、NTFS 文件标识、工作目录权限及专用账号间的进程查询/挂起接管权限。
- 回退由监督身份用 `install_host416.py rollback`，先封停再按同一 gate 互斥落 STOP。核 status、原 Job 终态、Guard 及原件后撤回新入口，复核此前只读禁用树。禁止覆盖、删库、清锁或重建用量。UNKNOWN 和无独立 ACK 均继续保留。父版恢复用原提交取件，现有 Skill 0.3.0 不变。

## 发行绑定与读端 · 须另审

1. Win 发行方固定 program 下 Guard cert.pem、endpoint.json 的获准原字节，核服务端版本、证书与 416 路由。固定 inputs/release.json 的 scope 为 qa_contract.SCOPE、supervisor 为独立 Win 监督主体 ID、launcher 为受管 venv 启动器、interpreter 与 bridge_python 为实际解释器映像绝对路径；pins 逐项见 host416.installation。分别核宿主 DEPLOYMENT、桥 RELEASE、客户端 RELEASE 的摘要链，客户端 journal 唯一指向 work/gate.sqlite3。不得把测试副本当发行。核 runtime-spec、CUDA、quant_factory、13 件权重、控件和 -I -S 下的运行环境可用性。
2. 原件保管人与 Win 维护人在 inputs 保管同版原稿与验收清单。三项逐件冻结，末项必须等 QA102 原 WAV 与独立 ACK。仅现场条件齐后，由写者本人在 416 实际 Run 按 qa416.md 的 subject 经 guard_writer.operation 计算原号，按 native_qualification.py question、同卡明确授权、bind、独审办理。Guard 维护人只核现权与同 Run 已报 claim。宿主不问权、不 bind、不申请或消费 claim。
3. 每项 inputs/原号/ 的只读原件由对应保管方交付，不能来自调用参数。ticket.json 含 slot（0/1/2）、issue、agent、run（写者）、lead_run（Mac 负责人）、job、grant、supervisor、expires（整秒 UTC 时间戳）、manifest_sha256 和 params_sha256（qa416.material 的 unit 规范摘要）。origin.json 为 Guard 同号原生登记，review.json 为独验记录，含 id、sha、revision、reviewer、issue、decision=passed 及 subject_sha256。claim.json 为原同卡 claim subject。contract 为合同原字节，license.json 含 issue、preset、model（修订号）、local_only、fee、permitted、sha256、expires。manifest.json 为选版原件。缺少可核的官方原件不得自填。
4. host416.load 从上述输入重建，lookup 用 Guard resolve、route_check 核当前身份、scope、候选、动作、执行号及真实独审引用；补核 resolve 未投影的完整原生 subject 和期限。confirm_claim 与 Job.parent 分别核同 Run 原领用回执。首次启动前须确认维护端能交付这些只读记录，不能把静态记录当实时许可。

## 独立监督与原号恢复

- 仅隔离验证。CHANNEL 为空，未证明存在可信现场通道，禁止使用登录密钥、写者回执或转交令牌。Mac 负责人仅以 416 本人活动 Run 独立从受保护材料构造 Assignment，route416.answer 对一次请求核原生身份与实时 route_check。Win owner416 不读负责人凭据，保留独立持柄、停新及终态。三方身份分离。自动封停只留同 Job 原号 UNKNOWN，不自动再查询；显式审计也须同一有效来源。
- test_route416 用私有临时根、合成 Guard 返回和临时 Ed25519 测试键实跑 OpenSSH -Y 签验。只交换随机挑战、时间、同卡绑定摘要、状态及签名，最多 4 秒，两端各一次，校验失败即废弃。摘要含两端 Run、Job、操作、授权与独审版本。未配置跨主机传输或签发服务。若需现场实现，维护方须提供隔离的一问一答回程，Mac 专用签名端仅由该负责人进程调用，Win 由独立监督端固定验签公钥及唯一收件权。仅凭 SSH 运维入口无法证明这些条件。
- 写者沿定版 Skill 原入口，qa_client 先持久登记，qa416 复核并调用 host416.supervise。独立进程从启动前即监视原号、连接及资格，工厂失败或缺回执超时封停。
- 写者用 CreateProcess 挂起启动，独立端核父子映像、创建时间、实际命令、会话和原线程挂起计数，PrivateJob 设置 kill-on-close 及资源上限，持有原进程和 Job 句柄，JobObserver 读成员后仅发一次许可。写者只恢复原线程；独立端再核唯一解释器成员和 worker PID。现场须验证 PowerShell CIM、NtQueryInformationThread、跨账户最小句柄权限、venv 两进程拓扑。非该拓扑拒绝。停新与消费共用 gate.sqlite3 BEGIN IMMEDIATE。暂停、撤权及登记失效还依赖 Guard 在消费时原子拒绝。
- 终态按原句柄两进程退出、零余进程、实际请求及 WAV、单次生成记录、Guard writer_returned、客户端持久回执联合核验。生成次数依据 begin/return、原号消费和回件交叉核对，无独立 GPU 调用探针。写者可在现权内用原 qa_client --receipt 取证。监督人用 `owner416.py 原号 --audit` 只在 STOP 后核同 Job、原号和 Guard；留不可覆盖审计，不重发、不清锁、不自动返还额度。缺终态或原生读权时维持 UNKNOWN，交 Guard 维护人核原号。无本人可签请求时不提前启动任何进程。

## 416 传输增量 · 仅禁用交件

本版入口均在 15 件包内。BINDING、CHANNEL、DEPLOYMENT、RELEASE 未配；命令说明仅标识后续经授权、另定版的办理位置。两端按上文 stage 和 verify 旁装到独立保护目录，Mac 仅用签发侧，Win 固定 program。参数为原件物理路径，取包时外部独立核对清单摘要。禁止把测试目录或临时密钥用于现场。

- 维护方只核现有受管 SSH 专用复用连接能否限定到 fanren-416 子系统。沿既有 SSH 批处理、固定来源、禁转发边界，Mac 只使用已认证且仅此用途的控制套接字。固定无效主机名与失败代理阻断直连回落，无登录认证配置。必须在受管端强制只执行下述 Win 命令，禁止通用主连接、任意命令、转发、登录密钥、环境透传和新增监听。现有能力未证，此版不开设该子系统。
- Mac 负责人本人 416 活动 Run 的入口为受管 Python 3.11 `-I -B -S transport416.py mac start`。仅限指定任务、读取受保护材料和 Guard、使用专用签发键、读写本人一次性状态目录及复用上述专用会话。子进程空环境，令牌留本机。双向标准流只传挑战摘要和一次性签验回件。Mac 运维只维护保护目录、专用会话和键权限，不代签。
- Win 维护方限定既有通道的固定子系统对应 `-I -B -S transport416.py win start`，由与写者及负责人分离的监督账户执行，仅授固定程序、验签源、owner 下专属会话目录及既定 gate、原 Job 句柄、停新和核退范围。进程内绑定 Receiver 后进入原 Owner.execute，保留独占锁、核验与终态逻辑。两端均只启动一次，拒绝覆盖或重新接续。写者不参与传输。
- 两端各自固定 program/transport.json 的独立摘要 BINDING。仅维护端编制，字段为 side、state、expires（UTC 秒）、assignment（从受控材料独立取 key、lead_run、origin、review、binding、claim）、context（route416.context）、pins。Mac 另需 signing_key、mux、mux_inode 和 cert.pem、endpoint.json、guard_writer.py 摘要。Win 另需 verifier、allowed 绝对路径及同名 pins，allowed 只准负责人唯一专用公钥。Win 再同 host416.load 的本地绑定比对。期限取各端权限、同 Job 登记和北京时间 2027-01-02 22:10 最早者；每次挑战最长 4 秒。
- 停用或撤销由有权维护人先在 Win 保护入口执行 `transport416.py win stop` 或 `win revoke`，核实 owner/STOP、gate 及原号 UNKNOWN，再在 Mac 执行 `transport416.py mac stop` 或 `mac revoke`，撤回专用连接与键使用权。两端命令均限定同一绑定。撤销标记阻止未用回件进入消费，失联按原号封停，不自动重发。单端断开不能证明远端即时撤销，须读回 Win 停令。缺绑定时由监督岗沿 install_host416.py rollback 停新。保留原件、意图、挑战、签验与回执，不清锁，不复用旧状态。核退完成后回退到父版 79c68678 禁用树，原 14 件 pin 为 e06f760e65a822ccde2e65b9c7c4b6a095a3d7c2ac04c5794a7f391751231f85。
- 本轮只测 test_route416.py 与 test_host416.py。匿名管道、临时键、合成 Guard 结果，不触发 SSH 或真实身份。未验证现场复用连接、可执行子系统、密钥隔离、双端时钟、时延、真实启停撤销、Win 内核与 ACL。不得使用旧 179 或 review 服务。
