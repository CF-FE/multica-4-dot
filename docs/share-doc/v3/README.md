# Multica v3 项目协作架构 · 4+1 视图

**项目负责人对整体结果负责。父卡按交付契约委派，叶子任务按约交件，质量岗独立复核，父级逐层核收。** 分工、依赖、唤醒和审核沿用 Multica 原生能力。每一步只带入影响本次执行、验收或权限判断的信息。

[五图合册 PDF](multica-v3.pdf) · [从音轨换版示例开始](multica-scenario.png) · [协作方案](../../v3/project-collaboration-proposal.md) · [实施与验收](../../v3/project-collaboration-implementation-plan.md)

## 01　逻辑视图 · 谁对结果负责

![项目负责人、父卡主责、叶子承办人与横向支撑岗位的职责](multica-logical.png)

开工前，从最终成果逐层检查，直到每件都能由一个岗位独立交付、自检并说明验收标准。负责人可以亲办。只有需要独立交付的成果才单独建卡，局部复核和同件返工留在原线程。

[可编辑 SVG](multica-logical.svg) · [通用交付契约](../../v3/contracts/delivery.md)

## 02　开发视图 · 规则与实现放在哪里

![通用契约、项目契约和原卡的引用关系，以及共用模块和服务接口](multica-development.png)

按项目和交付类型选用契约。原卡引用直接适用的定版，只补本次差异。共享页供查阅，冲突时以原卡指定的提交或同版附件为准。简单事项沿用已有约定。

[可编辑 SVG](multica-development.svg) · [ADR-011](../../v3/decisions/011-delivery-contracts.md) · [共享契约发布](../../v3/contract-sync.md)

## 03　进程视图 · 如何推进与恢复

![就绪分支并行制作，缺陷退回原执行人，回件与异常触发下一步核查](multica-process.png)

父子关系表示归属，硬依赖决定开工顺序。收到回件先查同版实物、权限和在途工作。可办的当轮继续，确需等待时写清谁来接、什么变化后恢复、最迟何时复查。

[可编辑 SVG](multica-process.svg) · [原卡接续](../../decisions/009-native-continuation-and-shadow-checkpoint.md) · [复审路由](../../decisions/010-self-hosted-workflow-routing.md)

## 04　物理视图 · 在哪里运行

![云端助手、协作网关、腾讯云自部署平台及两类执行主机](multica-deployment.png)

单卡唤醒查原 Issue，每日查漏看 Multica 自动化，分钟级筛查看腾讯主机定时器。运行记录证明谁做了什么，业务核收还要看实际产物和具名结论。

[可编辑 SVG](multica-deployment.svg) · [巡查运维](../../unblock-operations.md) · [工作树与隔离核验](../../v3/workspace-safety.md)

## +1　场景视图 · 音轨换版后怎么接续

![单集负责人撤下旧候选，核收新音轨，复核字幕，再交装配并回到篇章](multica-scenario.png)

音轨换成 v2，字幕行仍可能显示就绪。负责人先撤下旧装配候选，再按新音轨核对字幕输入与同步证据。未变的封面沿用原结论。此图为流程推演，实际验收以项目原卡为准。

[可编辑 SVG](multica-scenario.svg) · [单集示例与清单](../../v3/project-collaboration-proposal.md#4-单集示例与清单)

## 核收时分开判断

- **资源是否可用**　项目负责人在委托范围内管理资源。旧入口不可用时可先建禁用候选。启用前另核原件、许可、登记回读和实际消费端，保留既有消耗记录。
- **交付是否合格**　可计算的必验项按同版清单全检。独审人说明实际覆盖、差异和未验项，父级核对集成结果及约定签认。
- **流程是否自主**　沿原卡查前置满足后的实际动作。外部催办才促成的步骤保留为干预记录，后续用同类自然交付验证改进。

设计基线为自部署 Multica v0.16.0，文档与实现取自 `multica-4-dot@0b40b83`。图中省略主机地址、账户与单件授权信息。
