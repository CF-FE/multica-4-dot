# win-work 受管语音

2026-12-18，根目录 D:/fanren-workspace。Mac 生产选择器 ec36efbb 和 Windows 角色包 10c027b3 已配对。只读复测使用宿主管理连接。真实生产岗须在 Windows 本机有权 Run 中执行，拒绝转交 Mac 令牌。

## 实际控制点

- [Mac 桥](../../deployment/fanren-audio/release/mac/audio_speed_bridge.py)只负责调度与对账。[Windows 桥和监督器](../../deployment/fanren-audio/release/win/)使用同版凡人仓库 346573c 的 audio_speed_slots.py。与 role_cast 共用 [managed_voice](../../deployment/fanren-audio/managed_voice.py)。核同一任务、槽位和父领用，加载前取票，生成前重验并消费，原号回报。无身份的 SSH 只读检测返回 missing_native_run、execution_permitted=false。
- 5 张关联卡切换前均无活动 Run。26 个角色尝试均有终态、无残留子进程。删除 casting_proposals.py、dialogue_continuation.py 及旧执行依赖。voice-retirement-20261218.json 记录 175 个路径和原摘要，另删 fanren-work/scripts/audio_speed_bridge.py（35a85dc6）。角色包目录仅留 10c027b3。Mac 已移除旧监督器与回退入口。
- 五份旧归档中另删 21 份关联监督器和 role_cast。各包 retirement.json 存前版与移除对象摘要，其余成员逐字节比对，恢复只读。按 bridge、c123、role-cast、role-cdc29186、slots 顺序，新摘要前缀为 34ad97347389、504494808948、325133ff4971、cc733e01ad7a、2c76fb6979fc。旧清单仅作历史证据。
- 切换后 Mac probe 返回 ok，ticket_read 和 gpu 均为 false。两卡原读取输出摘要 c1e785b1、a9d0840f 未变。11 笔语速回执 complete。[历史核账](../../deployment/fanren-audio/legacy99/README.md)保留 17 笔成功与 1 笔失败。CLOU-123 的 selected_episode_check.py 由 assembly_history.py 提供，check 验 53 件，索引 ee460973。CLOU-122 仍缺 2 件。history_outputs.py check 读取 3 份成品及两项未完成状态。

## 恢复与 Todo

停受影响的新写，按原执行号核 Guard、Job、终态与文件摘要。只向前修复受管包，不恢复旧执行能力。生产对口由项目负责人确认。获权原生 Win 录音岗位与自然回程待验，禁止转交 Mac 令牌或为测试签发许可。

## Windows 资源边界与复验

[现任负责人确认](http://10.207.56.3:3000/cloud-work/issues/CLOU-172#comment-01a28679-b5b6-7b79-9c52-481e42a9830c)现有录音由 Mac 主责经 SSH 调度。没有持有语音生产许可的 Windows 原生岗位。产物处理岗只承接 [CLOU-174](http://10.207.56.3:3000/cloud-work/issues/CLOU-174) 工程验收。Guard context 要求当前进行中卡的实际主责，本次仅变更工程卡主责。

### 维护窗口

1. 核角色版本、在途、GPU、计划、共享依赖和文件链接。两个已核工作根及用户 Hugging Face 缓存中检出 base 和 custom_voice 两套主权重及各自 tokenizer。主文件均单硬链接。按 Python 调用语句扫描，准备区 36 处文件、工作区 118 处文件，含历史、测试、现役与探针，同一份可能多次出现。扫描排除虚拟环境、依赖目录和 _work。命中不证明可生成。优先限制必需权重，不修改共享 Python 或按旧脚本逐个配置。
2. 在现有受管主机管理员会话运行 [protect-voice.ps1](../../deployment/fanren-audio/protect-voice.ps1) -Revision <角色包完整目录摘要>。默认盘点。核对无自定义子 ACL 和目录重定向后在已授权维护窗口加 -Apply。本次只处理 role-readers、base、custom_voice 三个根和 45 个继承项。角色包留读取，权重限 SYSTEM 和启用管理员组的令牌。OWNER RIGHTS 只加读取安全描述符。未改生产根所有权。重跑显示 Already protected。原 DACL 留在管理账号 LOCALAPPDATA/voice-acl-2d4ce8d5-2aeb-4b19-9eeb-1697916bebff.json。
3. 若部分失败停新，按现场与原 ACL 逐项比对，仅补齐合法消费者必要的访问。禁止整棵目录重置、重开普通账号权重访问或恢复旧执行包。切换后通过维护端现役 managed_voice.load_context 只读验证 13 份输入摘要，无推理。角色两卡、11 笔桥回执、18 笔旧请求及 53 件单集素材复验通过。
4. 原生核验使用 [check_voice_boundary.py](../../deployment/fanren-audio/check_voice_boundary.py)，在只读 native-check-172/voice26 目录配套同版 check_win_identity、guard_writer、公开证书、endpoint、revision.txt、桥、监督器、槽位、managed_voice、audio_managed_profiles、speed_evidence、test_managed_voice、test_win_managed_speed 和 policy-fixture。比对正式包 SHA，禁止携带生产配置、令牌或业务账。按[显式委派](../../deployment/dsh-ops/review-workspace.md)用 DSH 专用 Python -IB -X utf8 运行。文件探针只打开既有句柄并关闭。真实 Guard 只读 resolve，测试用隔离资源。必须看两行 JSON 与退出码。测试数不代表实际登记，execution_permitted=false 为探针固定安全标记，实际绑定看 bindings。
5. [切换前回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-174#comment-01a2867f-ef0d-7b0f-baf6-31855f5668d7)仅证资源访问。受托岗当时非卡片主责，resolve 未通过，非专用解释器的临时目录用例失败。切换后 [Windows 原岗回件](http://10.207.56.3:3000/cloud-work/issues/CLOU-174#comment-01a28682-ba87-70aa-a530-8685870f1c24) 与 [负责人核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-174#comment-01a28682-f9a8-7eed-9564-d2b1f8ba6096) 可对账。Run 01a28681-a000-711d-ad75-7cbc1bf32cec，task_hash 1836f0511e9732ca。两套权重可读转拒读，桥拒读，角色可读，四项均不可写、删除或改 ACL。身份 verified、recording.claim 绑定 0。隔离桥 unclaimed，9 项包含模拟凭据、错绑、过期窗口、同号复读和改件拒绝。未跑生成。

限制仍按入口标部分接入。相同系统用户名下，高权限 SSH 与受限 DSH 的有效权限不同。管理员、SYSTEM、其他沙箱、其他副本或自行安装的模型没有全局拦截。后续如需区分同等高权限的写者与普通调用方，须先分离实际执行身份和权重读取权，不靠脚本名称或退役清单判定。
