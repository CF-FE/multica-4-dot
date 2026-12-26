# 可复用配音受管端 · 禁用候选

父版 8c950d2bf724ad7ae23cae9bf7adab33397cb866。配套 CF-FE/fanren-work@b1181a5794066ed9b68be98814c01bd35419b882 的 skills/fanren-audio 0.4.0。保留旧脚本名以便追溯。CLIENT 是其中 scripts/qa_client.py 的物理绝对路径。八件取包 pin 为 9b4c6ee50c36047b5075d3189743f332d90b8b53e1cfca6b1db667974c43c076。客户端 RELEASE、桥 RELEASE、DEPLOYMENT、BINDING 均禁用。首次获准发行时由维护人固定静态程序、桥和配置摘要，独审变更后的实际字节。不得现场执行临时测试绑定。

## 禁网复验

使用同提交 deployment/fanren-audio 目录。SKILL 是上述 Skill 目录，DATA 仅存 416 三份原件，TMP 是本卡私有临时物理目录，均用绝对路径。内容供测试读取，不进入程序包。使用 Python 3.11.15，音频套件另需 FFmpeg、FFprobe。

```sh
P=/Users/ghy/.venvs/fanren-skills/bin/python
CLIENT="$SKILL/scripts/qa_client.py"
PIN=c5b786afe21c30a96035a662bd7b6449596163a1d7edf1b5f6e6dfee0d0e8e58
isolated_audio_check() {
  sandbox-exec -p '(version 1)(allow default)(deny network*)' /usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin TMPDIR="$TMP" "$P" -B -I "$@"
}
isolated_audio_check -S install_host416.py list &&
isolated_audio_check -S install_host416.py stage "$TMP/program" "$CLIENT" "$PIN" &&
isolated_audio_check -S install_host416.py verify "$TMP/program" "$PIN" &&
isolated_audio_check -S test_switch_audio.py "$CLIENT" "$DATA/416-inputs.json" &&
isolated_audio_check -S test_host416.py "$CLIENT" "$DATA/416-inputs.json" &&
isolated_audio_check -S test_qa416.py "$CLIENT" "$DATA/416-inputs.json" &&
isolated_audio_check -S test_route416.py "$CLIENT" "$DATA/416-inputs.json" &&
(cd "$SKILL" && isolated_audio_check -m unittest discover -s tests)
```

list 输出 14 件 SHA-256，聚合按文件名到摘要的排序紧凑 JSON 计算。安装器只建新树，fixture_audio.py 与测试不安装。切换测试同树起独立进程，实际建私有 SQLite、重建材料、写入并封存原号、切另一契约再切回、复算安装摘要。边界回执为合成。Skill 测试仅在私有副本一次绑定测试桥。原桥正例用临时传输、模拟凭据和内核观察；传输正例使用匿名管道与临时 OpenSSH 签验。不得用测试自动延长过期契约。未访问 Guard、Win 内核、模型或服务器。

## 固定发行与任务数据

1. Win 维护人在授权后将 program 设为只读，固定根 C:\ProgramData\FanrenAudio。principals.json 定义独立 owner 和 writer 受管 SID。根、program、release.json、active.json、tasks、任务目录、contract.json、inputs、once、anchor 只许管理员或 SYSTEM 控制。owner 仅监督身份可写，work 仅受管写者和监督进程可写，不给普通交互进程。核 acl416.ps1 与实际有效权限。Mac 使用同构保护目录。不得迁移或重置已有原号；旧目录若有在途必须先核退，不能借新树重新消费。
2. 从现有受管交接提供 active.json，字段 issue、contract（独立 SHA-256）、operation（已核原号）、slot（从零起）。位置固定，岗位无选择参数。一次一项，前项已核终态、独立 ACK、无活动会话再原子切换。程序按 tasks/规范卡 UUID 固定分区。任务契约置 contract.json，独立审批数据与原件置 inputs。Win 受权交接阶段调用 install_host416.py sync，只在首次为该卡初始化门控，已有 once 只验不重建，记录绑定卡号、契约摘要、固定路径与文件标识。使用 install_host416.py status 回读。原有调度方负责提供受保护选版和交接数据，不要求开发或运维逐句改程序；现场自动交接与 ACL 尚未验证。
3. 每卡契约包括 scope、deadline、script、plan、inputs 三个原件摘要、episode、version、usage、lead、channel、generation 和有序 items。见独立受信配置 profiles/416.json，原件摘要 3a3a7a3ad780328d95f37df08cee2d32cea154157deb634ec3871720b35c4242，仅用于该卡。原稿、验收清单、逐项内容以 script.json、plan.json、content.json 固定数据名交付。416 对应 QA-AUDIO-01.json、QA-AUDIO-01-acceptance-v1.json、416-inputs.json。不得改原件标志，验收数据不授执行权。每项仅一次，修订 prior 引用同角色、同文本、同预置与同种子的已核前版，另核合同与实际 WAV。仅本地免费中文 CustomVoice，不能外推 Base、克隆或任意整集。
4. 每项沿 inputs/原号/ 核受保护的 ticket.json、origin.json、review.json、claim.json、license.json、contract 和 manifest.json。ticket 含 slot、issue、agent、run、lead_run、job、grant、supervisor、expires、manifest_sha256 和 params_sha256。origin 取 Guard 同号登记；review 为独审记录，含 id、sha、revision、reviewer、issue、decision=passed、subject_sha256。license 含 issue、preset、model、local_only、fee、permitted、sha256、expires。host416.load 重建后对照原生 resolve、route_check、receipt 和 Job.parent；禁止自行回填。原生动作仅在该卡实际 Run 由写者本人按审批流程办理。申请领用不在本工具内。
5. 工作站入口和调用示例见同版 references/interface.md。Win fanren-repo/read_fanren_skill 只更新指定岗的 fanren-audio 提交及聚合锁，其他映射保持；获准后本人新 Run 读回 commit、directory、python_executable、八件逐项摘要、聚合与 --help，未授权不试用生成入口。固定 qa_client.py 只连接发行绑定的绝对桥路径和摘要，不接受外部账根。receipt 按当前卡原号取证，失权或回执不明继续封停。

## 受管通道与撤销

沿原程序 transport416.py mac|win start|stop|revoke，限定身份与授权版本。Mac 项目负责人本人同卡独立 Run 签发只读结果，Win 独立监督身份持柄、挑战和一次验签。route416 的四秒上限不变。发行 transport.json 由 BINDING 独立固定，含 side、channels、endpoints。按受信 channel 取两端共同协议和本机资源，禁止外部命令参数。

- channels 每项只许 verified=true、restricted=true、server_policy（服务端有效策略独立摘要）、mode。subsystem 模式另需唯一 subsystem 名，经 SSH -s 发送。forced 模式禁止 subsystem，发送固定非交互请求标记 fanren-audio-request-v1，服务端必须强制替换为获准唯一程序。两种形式只选其一；禁止通用 shell、回落或按客户端猜测。未取得实际服务端强制策略证据时不得标注已核。
- endpoints 同名项绑定 policy（同版协议规范摘要）、side、expires 和本端 pins。Mac 另固定 signing_key、mux、mux_inode、Guard 证书与端点摘要；Win 固定 verifier 和 allowed 摘要。仅限既有专用受管复用连接，不复用登录密钥，不转交凭据。每项受保护 inputs/session.json 含 id、mode、server_policy、expires、assignment、context。两端核同一协议摘要和契约摘要、Job、操作、两端 Run、授权及独审。会话状态只在本卡 owner/会话 UUID。
- 416 临时许可须独立核实生效。最晚北京时间 2027-01-02 22:10，取各权限更早截止。QA101 Vivian 原件、QA102 Ryan 原件及仅 QA102 同词停连修订各一次。仅内部，不克隆、不外发、不入库。未授权不得新建身份、试连、开通或登记。失联、超时、授权改变沿原 Job 和原号 STOP/UNKNOWN，禁止重发。
- 用毕由维护方先 Win 后 Mac 撤销该任务绑定并核拒收、余进程与原号回执。Win 按需执行 install_host416.py rollback 封存本卡，保留所有任务账和程序；撤销不卸载工具。故障回退恢复此前禁用宿主 8c950d2b 和 Win 取包器原岗 0.3.0 映射，不能恢复过期权限。现场持柄、专用连接、实际权限、回退与撤销均待两端核验。
