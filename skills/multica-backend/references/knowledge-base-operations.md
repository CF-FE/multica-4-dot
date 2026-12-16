# 原生操作

网页或桌面端从侧栏打开 Docs，可新建文档或文件夹，用移动菜单调整位置，从历史记录比较版本。Agent 路径使用该 Run 注入的 CLI 和身份。以下示例按 Multica v0.14.0 核对，先用宿主的 `multica doc --help` 检查所需能力。Bash 命令按实际动作选用，文件名指本次准备的 UTF-8 Markdown。

[v0.16.0](cli-v0.16.0.md) 盘点工作区知识库时，对 `doc list`、`doc search` 和 `doc folder list` 显式加 `--scope workspace`。操作者默认可同时查到自己的私有文档。创建共享文档和文件夹前核实发布授权及目标目录，显式指定 `--visibility workspace`。

目标服务端为 v0.14.2 时，正文最多 65,536 个 Unicode 码点。超限写入返回 HTTP 413 `field_too_long`。历史长文仍可在原文档适度缩短或做等长编辑，直到回到限制内才恢复实时协作。整理超限内容时，先保留原来源，按主题拆分或缩短，再按新内容发起写入。[v0.14.2 CLI 差异](cli-v0.14.2.md)

```bash
# WS_ID 来自 workspace list；核对实例和目标工作区再写入
m=("${MULTICA_CLI_PATH:-multica}" --workspace-id "$WS_ID")
"${m[@]}" doc list --output json
"${m[@]}" doc search "$QUERY" --limit 20 --output json
"${m[@]}" doc get "$DOC_ID" --output json
```

`doc list` 返回 `folders` 和 `docs`；在顶层查 `parent_id` 为空且标题等于项目名的文件夹，文档归属看 `folder_id`。搜索默认 20 条、最多 50 条；完整盘点要读列表并展开有关来源目录。

## 创建、移动与导航

```bash
# 仅当查重后确需新建时执行，保存返回的 id
"${m[@]}" doc folder create --parent root --title "$PROJECT" --output json
"${m[@]}" doc create --folder "$FOLDER_ID" --title "$TITLE" \
  --content-file page.md --message "补入已核来源与适用范围" --output json
```

共用文档创建时省略 `--folder`，默认放根目录。移动文档使用 `doc move "$DOC_ID" --folder "$FOLDER_ID"`，移回根目录用 `--folder root`。移动文件夹用 `doc folder move "$FOLDER_ID" --parent "$PARENT_ID"`，同名文件夹应查明现有内容后再处置。移动后重新 `doc list`，比对原文档 ID 与目标位置。

v0.14.0 的创建命令没有幂等键，标题允许重复。创建回包丢失时，按原工作区、父目录与标题重列候选，逐个读正文，对照这次的来源标识和预期内容。唯一相符就沿用其 ID。若有多个相符或读取不完整，保留原请求与待确认状态，先查历史或请原维护人辨认。确认未创建才补一次。

在 Multica 首页或原卡中用 `[主题名](mention://doc/<完整文档ID>)` 引用已读回的文档，向用户回报时用应用中可打开的 HTTPS 或实例内网页链接。链接本身只提供跳转。文档讨论用 `doc comment list "$DOC_ID"` 查询，Agent 回复已有讨论用 `doc comment add "$DOC_ID" --parent "$COMMENT_ID" --content-file reply.md`。开启、解决和删除讨论由具备相应权限的人在界面办理。

## 修改与恢复

```bash
# 从当前正文截取足够上下文，使 old.md 精确且只出现一次
"${m[@]}" doc get "$DOC_ID" --output content
"${m[@]}" doc edit "$DOC_ID" --old-file old.md --new-file new.md \
  --message "修正同版材料的归属" --output json

# 整页改版：从同一次读取的 content 生成 revised.md，revision 用于这次写入
"${m[@]}" doc get "$DOC_ID" --output json > current.json
revision=$(jq -er '.revision' current.json)
# 在保留其他作者修改的前提下，根据 current.json 的 content 准备 revised.md
"${m[@]}" doc update "$DOC_ID" --base-revision "$revision" \
  --content-file revised.md --message "合并已核来源并更新导航" --output json
```

旧片段不存在或命中多次时，重新定位。仅在确实要改所有命中时使用 `--replace-all`。未启用实时协作的服务拒绝过期 revision；启用后可合并互不冲突的正文段落。遇到 409，以最新正文重做本次差异，直接给旧全文换新 revision 会覆盖别人的工作。实时协作下并发改名可能以后一次为准，改名前核当前名称，改后再核标题。

```bash
"${m[@]}" doc history "$DOC_ID" --output json
"${m[@]}" doc history "$DOC_ID" --version "$VERSION" --output content
# 确认要恢复整页标题和正文后，用刚复读的当前 revision 提交
"${m[@]}" doc restore "$DOC_ID" --version "$VERSION" --base-revision "$CURRENT_REV" \
  --message "恢复已核定的历史版本" --output json
"${m[@]}" doc get "$DOC_ID" --output json
```

`VERSION` 是历史列表中选定的版本，`CURRENT_REV` 是刚读取的当前修订号，两者分别取值。恢复会产生新历史版本。只撤回局部错误时优先做定点修订。删除文档或空文件夹须在应用中办理，删除文档会删除其历史。能力与权限细节见[官方工作区文档说明](https://github.com/multica-ai/multica/blob/v0.14.0/apps/docs/content/docs/workspace-docs.zh.mdx)。
