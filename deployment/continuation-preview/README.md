# 只读接续预览发布

现有 `workspace-coordination` Skill 分发接续预览。原 Run 从本次加载的 Skill 目录运行 `python3 -B scripts/preview_continuation.py INPUT.json`，读取原委托、在途和下游原账形成的本地快照。快照字段及建议含义见[输入口径](../../skills/workspace-coordination/references/continuation-triggers.md#从已核原件预览接续)。

## win-work 运行入口

win-work 的 OMP 审核 Run 已用宿主现有的 `D:\Hindsight\app\.venv\Scripts\python.exe`（Python 3.11.15）执行接续预览。Git Bash 从本次 Run 的工作目录使用下列命令，将 `SKILL_DIR` 和 `SNAPSHOT` 分别设为本次已加载 Skill 的目录及冻结快照路径。

```bash
'/d/Hindsight/app/.venv/Scripts/python.exe' --version
'/d/Hindsight/app/.venv/Scripts/python.exe' -I -B -X utf8 \
  "$SKILL_DIR/scripts/preview_continuation.py" "$SNAPSHOT"
```

`python` 和 `python3` 曾解析到 WindowsApps 占位程序并退出 9009。复验先核实际路径及解释器版本，再从已加载的 Skill 目录执行。

CLOU-154 的 OMP 补验 Run `01a254fb-910f-7935-b8e8-89bc76bc09c2` 已完成，使用实装 Skill 1.25.9 运行归档快照。解释器版本见工具消息 13，命令及原始输出见消息 15、16。快照 SHA-256 为 `439d403929e5a6f2029573cd73ce95cf4a21d78bb770d82c523b5b064e506f9d`。退出码为 0，输出 `scan_remaining / confirmed_result` 和原开发回件引用，余项反映 17:21:32（北京时间）的冻结截点。办理时从原卡重核实际余项和发起者验收。[CLOU-154 独立审核回件](http://10.207.56.3:3000/cloud-work/issues/01a254ee-f2f6-7884-964c-f312d7327b99#comment-01a254fc-f876-75e5-9583-2c6a603436b6)

## 离线回放 CLOU-48 与 P004

由仓库下的回放工具读取已归档的导出目录。旧命令的导出参数改交给 `replay_continuation.py`。它复用 Skill 的判断函数。按原件填写实例、项目、Run 与截点。

```sh
python3 -I -B deployment/continuation-preview/replay_continuation.py "$CLOU48_EXPORT" \
  --export clou48 --instance "$INSTANCE" --run "$RUN_ID" --cut "$CUT"
python3 -I -B deployment/continuation-preview/replay_continuation.py "$P004_EXPORT" \
  --export p004 --instance "$INSTANCE" --project "$PROJECT_ID" --cut after
```

CLOU-48 的截点为 `start` 或原工具消息序号，P004 可用 `before` 或 `after`。加 `--normalize` 可取得已校验的标准 JSON 快照，再传给日常预览脚本复核结果。历史结果仅反映归档截点，当前权限和回执沿原卡重核。

## 发布及读回

沿用受权的 Multica CLI profile，从仓库根目录执行。已部署的 cloud-work 工作区 ID 为 `e25be43b-82b6-419d-9085-bb5c5700b1af`，Skill 原 ID 为 `f2d07e40-d395-4033-8090-ac15952428c5`。

```sh
ws=e25be43b-82b6-419d-9085-bb5c5700b1af
skill=f2d07e40-d395-4033-8090-ac15952428c5
root=skills/workspace-coordination
evidence=$(mktemp -d)
multica --workspace-id "$ws" skill get "$skill" --with-content --output json > "$evidence/before.json"
```

读回正文及全部文件，按路径比较仓库与现网，保留现网独有的变更。用 `agent list --output json` 核对挂载，用原卡 `issue runs <id> --active --output json` 核对受影响的在途。保存本次变更文件与上一步读回的原件。

更新 `scripts/preview_continuation.py` 与适用的 `references/continuation-triggers.md`。逐文件写入，每次从上次重新读回的 JSON 取 `revision`，核对对应文件字节。以下命令中的 `file` 为本次变更的相对 Skill 路径，`revision` 为实际读回的整数。

```sh
multica --workspace-id "$ws" skill files upsert "$skill" --path "$file" \
  --content-file "$root/$file" --base-revision "$revision" --output json
multica --workspace-id "$ws" skill get "$skill" --with-content --output json > "$evidence/current.json"
```

如果当前附件仍含 `scripts/continuation_preview_exports.py`，仅在标准 JSON 入口已更新、旧导出调用已经收口后移除。用读回的附件 ID 和最新 `revision` 执行 `multica --workspace-id "$ws" skill files delete "$skill" "$file_id" --base-revision "$revision"`，随后读回。在途 Run 沿本次加载的版本继续。

需要更新正文时，使用上一步读回的最新 `revision`。

```sh
multica --workspace-id "$ws" skill update "$skill" --content-file "$root/SKILL.md" \
  --base-revision "$revision" --output json
multica --workspace-id "$ws" skill get "$skill" --with-content --output json > "$evidence/after.json"
```

最终核正文、附件、启用挂载和目标运行时。从实际 Skill 路径在获准的原卡验证 Run 执行，核对工具输入输出、终态和原卡回件。Run 内只读核证时，从该次加载的目录取得脚本并按原卡授权汇总。详见[管理员挂载技能规范](../../skills/multica-backend/references/access.md#管理员挂载技能)。

## 回退

保留发布前的完整响应和已变更对象。仍有并行修改的字段逐项核差异并合并。按发布前快照恢复变更的正文及附件。若需恢复旧导出入口，先 upsert 原适配器再恢复依赖它的预览脚本，每次写入前读回最新 `revision`。需清理本次引入的脚本时，从读回的 `files` 取对应 ID，用 `multica --workspace-id "$ws" skill files delete "$skill" "$file_id" --base-revision "$revision"` 逐个办理。回退后读回原正文、附件和启用挂载。用原卡回件和在途继续办理既有工作。

## 2026-12-08 发布回执

17:13:32（北京时间）线上原 ID 的正文从 `1.25.8` 升为 `1.25.9`，revision 由 40 升至 44。正文与八份附件读回逐字节一致。14 个启用挂载均保持原 Agent 和运行时。Mac 目标宿主从生产读回分发内容复跑历史导出，CLOU-48 第 22 条读齐两项回执并返回交验，P004 入账前跟原登记 Run，入账后列出 12 个余项。发布前检查的五张原卡在途为零，接续预览和技能提示两组 14 项测试通过。该回执覆盖发布与同机正式入口冒烟，正式 Multica Run 记录由原卡补充。

| 发布文件 | SHA-256 |
| --- | --- |
| `SKILL.md` | `a28ff077b260465f63fe8bafca078da88c06fabb1ca3f2948c11c6bed5497e47` |
| `scripts/preview_continuation.py` | `87885e001b21e53c977ac1b0337bfcc6d40251cb2ddf5a1690eedcec59dec25a` |
| `scripts/continuation_preview_exports.py` | `118b40819672db7933d5dc5ff9c2f8064999b8ca2c11c45080b11ee16da09bbc` |
| `references/continuation-triggers.md` | `9ee6be4d6dfe323743f8315ccb6b3f50a393c786d3820af343e6e3df4f986f78` |

## 岗位描述与使用说明更新回执

同一 Skill ID 当时更新到 1.25.10／revision 46。revision 45 在原参考文件中补上 Windows 实测解释器与原卡裸调委托回程，revision 46 更新正文的发现描述、版本及平台描述。两个 Python 脚本与 CLOU-154 实跑的版本逐字节相同。当时正文 SHA-256 为 `0337470c8f265c3415317545a4b0a606090b989627ed97c9137517d3ba14ecec`，参考为 `4450bd9380b3665f6c6e411f2983c917d3457f8da5620f56ceb4ae516eb9fbd1`。线上正文及八个附件按路径逐字核过，十四个启用挂载及其 Agent、runtime 组合逐一一致。[CLOU-154 实装回执](http://10.207.56.3:3000/cloud-work/issues/01a254ee-f2f6-7884-964c-f312d7327b99#comment-01a254fe-a19d-77ce-a8b4-f23f29af26d8) · [CLOU-155 岗位回程](http://10.207.56.3:3000/cloud-work/issues/01a254f1-ccd7-707f-8ecf-2a92a93cf569#comment-01a254fc-702c-7cf9-8793-d3061280b255)

若需要退回 revision 44 的内容，先读回最新 revision 和并行变更；按原 ID 恢复 1.25.9 的正文与平台描述，再将原参考文件按当前修订写回。原值保存在本机 `/private/tmp/adr009-prod-handoff.VnZgvg/skill-before-followup.json`，revision 46 的完整回读同目录保存为 `skill-after-followup.json`。已在读回副本上按字段还原并对照完整旧对象，未对生产做来回切换。平台修订号与时间戳由服务生成。
