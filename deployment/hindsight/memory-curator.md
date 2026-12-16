---
name: memory-curator
description: 在明确绑定的 Hindsight 项目 bank 中审计过期、重复或冲突记忆，核对原件、整理候选、评估派生观察和验证保真。日常查询使用 hindsight-memory。
metadata:
  version: 0.2.1
---

# 项目记忆策展

本包为 Memory Curator 0.2.1 的 Hindsight 专用版本。仅处理实际授权的项目 bank，不管理宿主文件记忆。普通召回读 hindsight-memory。接到盘点、治理或收益核验任务时按[工作流](references/hindsight-workflow.md)和[验收协议](references/hindsight-evaluation.md)办理。

1. 先核当前任务、项目 UUID、明确绑定的 bank、读写范围及实际工具。Multica Run 只使用该岗位受管入口，云端使用已授权的 Hindsight Project Memory Cloud。工具不足时报告缺项，不能改用宿主凭据、其他身份或未授权接口。
2. 只有 recall 和 get_document 时可定位原件和列出候选。没有分页、事实详情与来源关系时，禁止宣称完成全库审计。无相应工具或权限时，把事实 ID、来源、影响范围和所缺能力交给获权维护者。
3. 先核证据再判断重复。独立证据、反例、历史适用条件必须保留。未经专项授权不调整 bank 配置或重算。重算前覆盖全部关联观察与共同支撑事实；无关事件被当成旧版本、条件缺失、覆盖或召回下降时停止扩大，沿原证据核对。
4. 永久删除前读全原件及受影响记录，列明对象与影响并取得明确确认。不得以删除原文、改写正确事实或重投文档代替观察去重。操作受理、完成、读回、有效知识验证分别报告。沿原任务回传，不扩大权限。
