# win-work 语音写入与旁路复核

2026-12-18 北京时间 00:12–00:13，经受管桥现有 SSH 目标，以宿主管理账号只读查看路径、SHA-256、源码、NTFS、进程及计划。摘要仅列前八位。未使用生产岗身份，未执行脚本、读密钥、导入模型或修改权限。

## 实际控制点

以 `D:/fanren-workspace` 为根。以下是时点观察，不能据此宣布整条生产链已强制验权。

| 范围 | 本次读回 | 判定 |
| --- | --- | --- |
| audio-speed-bridge | audio_speed_bridge.py 14b3c1fd、audio_speed_slots.py bd0c423b、audio_speed_supervisor.py 5a54b541、guard_writer.py 8460aca1、check_win_identity.py 65e7139a | 槽位脚本加载同目录 run_protected。目录 ACL 有 OWNER RIGHTS、SYSTEM、Administrators 的 FullControl。抽查槽位脚本没有普通 Users 的显式读取项。尚无真实生产岗原生 Run 的执行证据 |
| audio-speed-runtime/role-readers/cdc29186… | win_role.py 27d067fe、role_cast.py 7dfffc45、guard_writer.py 8460aca1、win_assembly.py 4f58dd1b | 受管角色有 run_protected 调用。装配写者以 guard.dispatch/v1 核 nonce、Run 和执行号的签名。这是执行交接验签，不能替代业务许可。Mac 录音中继剥离 MULTICA_ 环境，SSH 登录不提供 Windows 原生执行身份 |
| 同层旧包 | 206a0289… 目录无顶层 Python 文件。c62ed591… 仅三个 Python 文件，装配模块未匹配 adopt-role 或 adopt-preview。其余十个旧 role_cast.py 均定义 submit 且无 run_protected 字样 | 抽查 0e308c80… 的 submit 仍引用 serial.base.launch。其依赖是否完整、能否独立执行未证实。不能以 win_role.py 被移走推断下层模块没有写能力 |
| 历史归档 | runtime 下 retired-bridge-ec91e6c.zip 53223712、retired-c123-readonly.zip 935ab4f9、retired-slots-292e51d.zip 867a48ef | 归档留证，不能约束拥有解包和模型读取权限的主体 |
| clou99-0904/tools | casting_proposals.py fea98196、dialogue_continuation.py 645b032d 在原位。后者仍以 ctx.model_path 构造本地模型并调用 wrapper.generate_custom_voice | 仍有绕开受管入口的代码路径。未运行验证。历史[验真依赖](../../deployment/fanren-audio/legacy99/README.md)仍需迁移 |

在 `D:/fanren-work/_preparation` 抽查 qwen-quant-1p7b-20261030-1 下 venv/Scripts/python.exe、venv/Lib/site-packages/qwen_tts/inference/qwen3_tts_model.py（e1da4507）及 model-readiness-20261026/downloads/custom_voice 下两件 model.safetensors。这四件与 dialogue_continuation.py、cdc29186…/win_role.py 均有 Authenticated Users 的 Modify 与 Users 的 ReadAndExecute 允许项。实际有效权限还受令牌、沙箱、目录与拒绝规则限制。仅核过文件 ACL，未证明具体岗位实际可加载，也未证实模型副本已清点穷尽。

进程命令行按 win_assembly、win_role、audio_speed、generate_custom_voice、dialogue_continuation、casting_proposals、qwen3_tts 筛查未命中。计划任务参数按上述写入脚本名筛查未命中。不能据此排除短任务、封装调用、远端排队、未结槽位或结果未知。停换前须另核主库执行号、当前 Run 和槽位回执。

## 收敛顺序

1. 语音维护人沿[现有包检查](../../deployment/fanren-audio/role-scopes.md)核活动指针和历史读者，先迁移摘要依赖。复验历史 53 件、签认和回程一致，再移出仍含 submit/launch 的旧模块与两个直调脚本。保留原始摘要及隔离恢复材料，不在活动目录留可执行回退副本。
2. 宿主维护人核真实工作账号及模型副本，分离模型读取、写者执行和部署修改权限。普通角色保留原件只读及受控输出。先在隔离副本验无权读取权重、替换写者及直接调用均被拒绝，再安排受控切换。避免修改共享 Python 包或全盘 ACL。
3. 项目负责人核真实生产岗当前原生身份及原件范围。[CLOU-172](http://10.207.56.3:3000/cloud-work/issues/CLOU-172#comment-01a28397-de36-7b44-80c3-38833668baa3)只验过运维诊断身份。对受控写者用隔离资源验证授权正例、缺票、旧签名、撤销及同号恢复。无合法自然样本时保留待验，禁止以复验为由领用或录音。

## CLOU-99 旧代码退出条件

00:14 后在同一 SSH 目标只读核对。**目前不能做完历史只读验真就删除两个文件。** 除直接引用摘要的 13 个单集脚本外，现役两条链都会执行导入。只保留摘要清单会同时破坏历史重读与受管提交。

| 路径相对各单集 tools 目录 | 原件摘要及本次命中行 |
| --- | --- |
| clou100-0905/xu_first_piece.py、clou101-0906/cast.py | casting_proposals.py，16、15 |
| clou103-1001 和 clou104-1002 的 continue_episode.py | casting_proposals.py，61、63 |
| clou120-1105/first_pieces.py、clou125-1110/cast_episode.py | casting_proposals.py，30、17，实际 pinned 加载在 212、79 |
| clou99-0904/dialogue_continuation.py | casting_proposals.py，28，load_pinned 导入后重定向 base.__file__ |
| clou103-1001 和 clou104-1002 的 rerecord_cast.py | dialogue_continuation.py，均为 30 |
| clou99-0904 下 finish99.py、reuse020.py、serial020.py、uncle020.py | dialogue_continuation.py，均为 7，均在第 10 行 exec_module |

- **语速桥**。audio_speed_supervisor.py 第 115–116 行按摘要导入 dialogue_continuation 及其 base，第 148 行 read_slot，第 209 行 base.launch，第 227–243 行替换 generate_once 并调用 worker。
- **角色包**。cdc29186…/role_cast.py 第 261–262 行同样导入，第 310–322 行重设入口、操作号和请求绑定，第 348、359 行读取 read_request、read_slot，第 455、473–484 行使用 launch、generate_once 和 worker。同层共 11 份 role_cast.py 含 serial.base.launch 字样。静态引用不代表各包都在运行。
- **切换次序**。先把旧 request 读取、摘要映射、签认和回程迁至只读实现，不导入旧可执行体。将必需 launch、worker 及生成逻辑收进唯一受控写者，绑定已消费执行号与实际工作身份。重建桥与角色包的摘要引用，隔离验证历史 53 件、槽位、签认和回程，再测缺权拒绝及同号防重。维护窗口复核无在途后切换。活动入口不再依赖旧路径且回退无需恢复直调能力时，移除旧执行文件，仅保留必要验真证据。未实测前不得宣称直调已关闭。
