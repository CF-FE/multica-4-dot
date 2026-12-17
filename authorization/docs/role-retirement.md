# Windows 角色包退役记录

以下为历史迁移记录。12 月 18 日清除旧执行副本后，旧包摘要和恢复步骤已失效。按[当前记录](windows-audio.md)核验。

2026-12-18，win-work，根目录 `D:\fanren-workspace\audio-speed-runtime`。以下结果以退役切换时点为准，后续运行版本另核生产选择器。

## 依赖和在途

- `role-readers` 下 11 份 role_cast.py 都含 serial.base.launch，仅 cdc29186 在写入路径内调用 run_protected。早先已从 10 个旧包移走 17 个 win_role.py / win_assembly.py，残留的 role_reader.py 仍可导入同包 role_cast.py。逐包将历史归档 retired-c123-readonly.zip 中 retired-292e51d 的入口文件计入摘要，10 份原始发行摘要全部一致。
- [退役脚本](../../deployment/fanren-audio/retire_role_cast.py)限定旧包前缀 0e308c80、3d74d116、3fae3071、625f535e、77759569、7cb14d8a、92b02e6e、b962f1fc、d12fced8、db8179cf，并以完整目录哈希复核。排除受管版本 cdc29186 与 CLOU-123 只读包 c62ed591。
- CLOU-121、122、123、164 当时无活跃 Run。Windows 未发现相关在途进程或指向旧包的计划任务。CLOU-122 和 123 共 26 份 attempt 按 run_id 与 job_id 对到原 run.json 及命令行，全部已终止，活动子进程为零，25 笔退出 0、1 笔历史失败。历史 worker_entry 保留在原件中供终态命令比对，未改签认、监督器或回程。实际执行依赖已由现役包承接。
- 另有 6 份 _work 临时审核源码副本，涉及交件 manifest，未改该批历史材料。管理员仍有解包与手工调用能力。本次仅证明旧活动包已移出，不宣称所有模型入口都受控。

## 备份与核验

[两项隔离测试](../../deployment/fanren-audio/test_retire_role_cast.py)验证部分归档重组、源码漂移及归档成员变动拒绝。用宿主已有 Python 以 -IB 执行预检，通过后一次 --apply。旧包剩余 71 件以 .retired 后缀保存到只读归档 `retired-role-cast-20261218.zip`，SHA-256 为 `d19cec14fc354924210c4f12a7649b8c495d0532c3565fde5aace3db08527686`。先逐项核归档并解至临时目录复核，再核在途并移出旧目录。重验通过后清理暂存。另行读回 CRC、文件数和只读属性，暂存目录为零。

切换前后 cdc29186 和 c62ed591 发布摘要一致。现役 role_reader.py 两卡只读输出 SHA-256 分别为 `c1e785b18f9bc04c74a5d6387501199d1637b83424fcda809d9bf0cf7c732733`、`a9d0840f69d0c4b26ad3024ea3391176356d6e7556f1a500ed1ab9ec0decf51f`，均未加载模型、未写音频。移除完成时 role-readers 仅余 cdc29186 的 role_cast.py。

## 恢复与升级复验

恢复取证先核上述 SHA-256，在隔离目录解压并保留 .retired。按目录分组，逻辑文件名去掉末尾的 .retired，合并旧归档中的对应入口摘要，用文件名排序的 JSON 哈希比对原完整发行目录名。不可直接恢复运行目录或原写能力。若新版本缺失必要读取能力，先停受影响新执行，从归档提取只读校验逻辑，按现役受管版本重新构建并核双范围输出、签认和在途。不要重跑历史 Job。脚本是一次性迁移，升级不重复执行。

## 本轮后续切换

与 Mac 选择器比对后，使用 0341cc7b 替换 cdc29186，仅 guard_writer.py 变化。再次确认 26 份任务终态和进程、计划，14 个文件按 .retired 封存到 retired-role-cdc29186.zip，SHA-256 为 d6a8236837353ffa80a25e3c8351be84c29ff4f6c456959f091eea66e4b6ecb7。核归档与原件摘要后将旧目录移出 role-readers，保留只读取证。现行 Mac 启动器调用 Win 生产解释器对两卡读回上述同一摘要，model_loaded、wav_written 均 false。保留 c62ed591 只读依赖。管理员可恢复文件的风险仍存在。
