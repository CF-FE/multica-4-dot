# 项目记忆 Skill 发布与回退

这里维护分发流程、宿主差异和验收。公共正文继续在 [Hindsight Memory](https://github.com/CF-FE/mymcp-4-codexcloud) 和 [Memory Curator](https://github.com/ghyghoo8/memory-curator) 的源仓库维护。宿主绑定见 [win-work 接入](../../docs/win-work-hindsight.md)。服务端、MCP 服务和云端 Dot 巡查各自独立发布。

## 1. 准备同一批候选

从本仓库根执行。两个源仓库默认与本仓库同级，其他位置用 `--hindsight-repo` 和 `--curator-repo`。先通过各自测试、提交推送，再更新 [构建脚本](build_skills.py) 的完整提交和对应版本说明，核查适配段与上游是否重复。构建直接读取 Git 对象。候选、完整导出和备份只放私有目录，发布前另存到持久备份位置。

```sh
umask 077
work=$(mktemp -d)
base=deployment/hindsight
python3 -B "$base/build_skills.py" "$work/stage"
python3 -B -m unittest discover -s tests -p 'test_*hindsight*.py'
```

| 目标 | 来源及差异 | 验收 |
|---|---|---|
| Mac Codex 和独立 Skill | 两个源仓库完整插件及原链接 | 发行版本、启用状态、逐文件比对及新会话发现 |
| Windows 公共目录、OMP | shared/hindsight-memory | SOURCE、LICENSE、正文摘要 |
| Windows Kimi、Multica 通用入口 | multica/hindsight-memory，保留 Kimi 受限代理 | 同上并核对 win_kimi_memory.py |
| Windows Hermes | hermes/hindsight-memory，保留规范追加和摘要核验说明 | 区分宿主目录和 Run 私有目录 |
| Multica 专用入口 | multica/kimi-project-memory 与 multica/memory-curator | Kimi 代理、策展的两份参考和许可 |
| 私有云端插件 | cloud/skills 下的公共记忆和 bank 专用策展 | 原 App、两份清单、七个随包文件和云端新会话 |

## 2. 本地与 Windows

Mac 先核实下列 marketplace 指向对应源仓库的目标提交，工作树内插件目录干净。保存原版本、链接目标和插件状态。需要更新时使用原 marketplace 安装，已一致则跳过。

```sh
codex plugin add hindsight-memory@cf-fe-hindsight-local
codex plugin add memory-curator@memory-curator
codex plugin list --marketplace cf-fe-hindsight-local --json
codex plugin list --marketplace memory-curator --json
ls -ld ~/.agents/skills/hindsight-memory ~/.claude/skills/memory-curator
```

逐个比较源包跟安装版本目录的受控文件。核对独立链接的真实指向和正文，不手改缓存。重开目标客户端核对实际来源，同名项分别记录。

win-work 将候选目录 stage 和 [更新程序](update_windows_skills.py) 复制到同一个全新私有目录。确认升级收尾、目标空闲后，在该目录运行。程序只接受已核对的旧摘要或本批目标内容。下次升级根据前次回执更新旧摘要。脚本、许可、路径异常先查差异。

```powershell
$py = 'D:\Hindsight\app\.venv\Scripts\python.exe'
& $py -IB -X utf8 .\update_windows_skills.py .\stage
# 核对目标与差异数后发布，最后一次应显示 changes 0
& $py -IB -X utf8 .\update_windows_skills.py .\stage --apply
& $py -IB -X utf8 .\update_windows_skills.py .\stage
```

## 3. 自部署 Multica

用目标工作区管理员 CLI。先列全量 Agent，按 ID 保存各自的 `agent skills list`，包括停用项。下面三次默认仅预览。发布时逐项复核 ID、revision、changes 和 retained，再在对应调用末尾加 `--apply --backup-dir "$work/backups"`。新建省略 Skill ID，首次导入后固定返回 ID。仅对确定需要新增的岗位传入 attach 参数，已停用的挂载保留停用。

```sh
ws=e25be43b-82b6-419d-9085-bb5c5700b1af
knowledge=7fe827c7-11ad-4afa-ba03-9f883deb16c4
preview_memory_skill() {
  python3 -B "$base/publish_skills.py" --workspace-id "$ws" --source "$work/stage/multica/$1" --skill-id "$2" "${@:3}"
}
preview_memory_skill hindsight-memory 3461ccb4-8056-4dc2-9197-f482db9f97ec --attach-agent "$knowledge"
preview_memory_skill memory-curator 53fd32a9-300f-4976-8fcc-bd5c7b7e6e42 --attach-agent "$knowledge"
preview_memory_skill kimi-project-memory b85fc6f6-d857-4b50-a3e7-105b736009df
```

附件先行，正文最后，每次用当前 revision 写入并读回。v0.16.0 首次 ZIP 导入可能遗漏 LICENSE，按原 ID 补齐。冲突、超时或中断后先读线上状态，禁止盲目重建。重跑预览核对零差异，再比对全员挂载。其他工作区单独盘点。

## 4. 私有云端插件

用 Plugin Creator 的 get_plugin_files 导出原插件完整结果到私有 export.json。确认 USER、PRIVATE、当前 release 和原 App，保留原文件。设 next 为高于当前发行的三段版本号。

```sh
python3 -B "$base/package_cloud.py" "$work/export.json" "$work/stage/cloud" "$next" "$work/overlay.zip"
```

在原插件用 update_plugin 增量提交 ZIP，expected release 使用导出时的 current_release_id。保留 .app.json，不清空其他目录。读回发行 ID、版本、可见性、App 和随包文件。兼容清单可能自动添加空 keywords，核对其余字段。新云端 Dot 会话分别发现两个 Skill，读参考文件并用原 App 只读查询已知项目文档。按[云端 Skill 发布验收](../../docs/multica-upgrade-checklist.md#云端-skill-发布验收)分别记录发行、会话加载、安装发行号与实际读取。

## 5. 生效验收和回退

原验证卡按不同运行时和岗位配置选样，使用独立新线程。记录 Run 终态、实际加载路径、正文版本和摘要，核对代理、参考文件、实际 get_document 工具及原文事实。无该工具时保留缺口。避免借其他身份验证、写 bank 或重复派工。

按失败端独立回退。Mac 恢复原源版本和链接，再由原 marketplace 重装。Windows 从程序打印的时间戳目录按原路径逐文件恢复并核摘要。平台用原备份还原正文和附件，基于线上最新 revision 预览后写回。仅撤回本轮新增挂载，新增附件和新建 Skill 单独比对引用再处理，脚本不自动删除。云端基于最新 release 用旧内容发更高修订，逐项核对新增文件的移除和绑定。各端重做读回及新会话验证。

## 2026-12-16 回执

- 源提交分别为 `d05ae11`、`1118e08`。Mac Hindsight 插件 1.0.2（Skill 1.0.1）、Memory Curator 0.2.1，安装文件 10、43 个逐一相同。Windows 公共目录、OMP、Kimi、Hermes 已读回，四处合计 changes 0。[Hermes 升级与复验](../../docs/win-work-hindsight.md#2026-12-16-使用-v104)。
- [私有云端插件 1.0.1](https://chatgpt.com/plugins/plugin_asdk_app_6b1629a8aaa481919bd0ec9a0ef22b13) 发行 `splugrel_6b2208cf0a40819192ddaf8d2038fd30`。七个文件和 App 已核。维护端用 Plugin Creator 的 `get_plugin_metadata` 复核当前发行号、版本和 USER / PRIVATE 范围。G8 会话未暴露实际安装包版本，仍记 UNKNOWN。
- 公子转回的 G8 新会话回执确认加载 hindsight-memory 1.0.1、memory-curator 0.2.1，并打开两份策展参考。两个项目的 recall 和 get_document 均成功。腾讯 cloud-work 可见 3 个项目，Mailbox 报告 all_projects=true、execution_enabled=false。仅确认这两个 bank 的跨项目读取，未测试跨库写入或管理权限。
- G8 主题召回中，multica-4-dot 的 8 条有 2 条关联 `multica-v0160-native-review-adr010-20261216`，fanren-work 的 12 条均未直接关联 `fanren-clou-117-11-02-v1-script-freeze-qa-r19-r20`。维护端通过云端连接另查「CLOU-117 11-02 v1 台本冻结 独审 第19轮 第20轮 反驳」（budget=low，max_tokens=800），10 条中 2 条关联目标文档，首条命中。单卡核验优先按已知 ID 读原件，未知 ID 时加卡号、版本和轮次检索。不同条件的结果不用于判断召回质量升降。
- cloud-work 全部 19 位核对，知识管理员新增两项。Hindsight revision 4 启用 13 位，Curator revision 2 启用 1 位，Kimi 专用 revision 2 启用 1 位，原停用项不变。星载-动环没有既有挂载，未新增。
- [CLOU-11](http://10.207.56.3:3000/cloud-work/issues/CLOU-11) 首轮 7 个 Run 全部完成并读到新版。Hermes（升级前）、两位 Kimi、Mac Codex、主 DSH、OMP 回传迁移 809 → 855、附件 5208。质量审核员 Run `01a27cf6-1f09-76b0-b084-f3185125d7b2` 读到新版，岗位没有配置主 DSH 所用的 hindsight MCP。**Todo** 如需按 ID 访问原件，先确认该岗位范围再补验。未扩大权限。
