# win-work 受管语音

2026-12-18，根目录 D:/fanren-workspace。Mac 生产选择器 ec36efbb 和 Windows 角色包 10c027b3 已配对。只读复测使用宿主管理连接。真实生产岗须在 Windows 本机有权 Run 中执行，拒绝转交 Mac 令牌。

## 实际控制点

- [Mac 桥](../../deployment/fanren-audio/release/mac/audio_speed_bridge.py)只负责调度与对账。[Windows 桥和监督器](../../deployment/fanren-audio/release/win/)使用同版凡人仓库 346573c 的 audio_speed_slots.py。与 role_cast 共用 [managed_voice](../../deployment/fanren-audio/managed_voice.py)。核同一任务、槽位和父领用，加载前取票，生成前重验并消费，原号回报。无身份的 SSH 只读检测返回 missing_native_run、execution_permitted=false。
- 5 张关联卡切换前均无活动 Run。26 个角色尝试均有终态、无残留子进程。删除 casting_proposals.py、dialogue_continuation.py 及旧执行依赖。voice-retirement-20261218.json 记录 175 个路径和原摘要，另删 fanren-work/scripts/audio_speed_bridge.py（35a85dc6）。角色包目录仅留 10c027b3。Mac 已移除旧监督器与回退入口。
- 五份旧归档中另删 21 份关联监督器和 role_cast。各包 retirement.json 存前版与移除对象摘要，其余成员逐字节比对，恢复只读。按 bridge、c123、role-cast、role-cdc29186、slots 顺序，新摘要前缀为 34ad97347389、504494808948、325133ff4971、cc733e01ad7a、2c76fb6979fc。旧清单仅作历史证据。
- 切换后 Mac probe 返回 ok，ticket_read 和 gpu 均为 false。两卡原读取输出摘要 c1e785b1、a9d0840f 未变。11 笔语速回执 complete。[历史核账](../../deployment/fanren-audio/legacy99/README.md)保留 17 笔成功与 1 笔失败。CLOU-123 的 selected_episode_check.py 由 assembly_history.py 提供，check 验 53 件，索引 ee460973。CLOU-122 仍缺 2 件。history_outputs.py check 读取 3 份成品及两项未完成状态。

## 恢复与 Todo

停受影响的新写，按原执行号核 Guard、Job、终态与文件摘要。只向前修复受管包，不恢复旧执行能力。共享 Qwen Python、模型文件及其他独立调用方未做账号隔离。Todo 由语音维护人在获权的 Windows 生产岗原生 Run 核本机身份、越权拒绝和自然回程。管理账号探测与模拟生成均不能证明该岗能够执行或底层无法直调。
