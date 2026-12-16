---
name: kimi-project-memory
description: Use Kimi's project-bound Hindsight tools in Multica for explicit recall, document readback and authorized sanitized retention, including a cold first turn.
metadata:
  version: 1.0.1
---

# Kimi 项目记忆

首轮自动召回由宿主 UserPromptSubmit hook 提供，实际注入须核当次回执。需要进一步查阅或按需保存时，优先使用本会话的 Hindsight 工具。Kimi 2.6.3 偶尔在首个回合固定工具列表时还没有收录 MCP。如果本回合看不到工具，仍可从当前任务的真实工作目录调用本技能的 `scripts/project_memory.py`。它与原生工具共用已安装的项目受限代理、同一服务及同一权限。

从已挂载的本技能目录取得脚本绝对路径，**保留任务工作目录**。macOS 用 `/usr/bin/python3`，win-work 可用 `D:/Hindsight/app/.venv/Scripts/python.exe`。以下示例中的 `$SCRIPT` 是该脚本的绝对路径。

```sh
python "$SCRIPT" tools
printf '%s\n' '{"bank_id":"multica-4-dot","query":"CLOU-3 复审与返工"}' | python "$SCRIPT" recall
printf '%s\n' '{"bank_id":"multica-4-dot","document_id":"multica-dsh-review-rework-cases-20261117"}' | python "$SCRIPT" get_document --receipt
```

`tools` 返回当前目录实际获准的工具与参数。手工留存仅限公子明确要求保存的、与当前项目相关的脱敏经验。用实际工具 schema 提供稳定文档 ID，检查原操作并按原 ID 读回。两个获准 bank 的显式读取分别执行，共享记录只回传所需字段。遇到代理拒绝或不可用时报告原原因。验证中区分模型原生 tool_call、通过本脚本调用同一 MCP、自动注入三个证据。

## 保留事实与来源

先核本次项目绑定。上方 bank、文档 ID 只用于已获准的对应项目。自动召回、显式读取和写权分别核实。已有原件先读回，新内容只补有依据的增量。保存条件、例外、证据和时间边界，避免单独记录无业务含义的日期地点。遇到重复观察先区分原事实和派生结果，不能通过重投、改写正确事实或删除原文去重。仅在工具实际支持和另有授权时由对应维护者处理，工具缺失时不绕过项目代理。
