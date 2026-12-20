# 受管单集首录

## 状态与边界

[179 清单](first-179.json)只记录本集已有定稿的摘要、身份和额度上限。仓库入口的 `ENROLLED` 为空。清单标为 disabled，源 TSV 的 58 个声线字段均为 UNVERIFIED。C2 允许工程适配，开录仍须原 C/C1 的实际权限。其他单元不自动启用。

Mac 核同版输入和候选包，Win 本机实派岗按原号办理。首录和补录复用 [Cast](role_cast.py)、[Job](managed_voice.py) 与原生 Guard。现有模型为 CustomVoice；遇 Base 或其他模型的正式合同即拒绝，不能改用相似声线。沿原卡分开记录资料、工程、实岗可读和采用。旧版角色包、全局配置和服务开关保持原状。

## 原件核对

从仓库根运行以下只读检查。目录内须有清单所列的原稿、纯口播、逐轮 TSV 与字节映射四件。加上[项目负责人 C2 索引](http://10.207.56.3:3000/cloud-work/issues/CLOU-179#comment-01a2923b-b87b-7ed5-82ef-990926ee1e7d)后核第五件。缺索引时仅可核四件，reference_index_checked 为 false，启用候选必须读到已钉住的同版索引。检查不会运行模型、收集私有音源、领用或写入。

```sh
../decision-service/.venv/bin/python -IB deployment/fanren-audio/first_episode.py inspect deployment/fanren-audio/first-179.json "$INPUTS"
(cd deployment/fanren-audio && python3 -B -m unittest discover)
```

逐行对照序号、角色、文本、来源、去换行后的字节范围及 SHA-256。disabled 的检查结果仅证文字输入。内部登记与正式冻结分开。要进入真实候选，先由原材料保管人向获准岗位提供同版只读入口。以下内容只在受控目录准备。

1. 在新文件补全实际本集参数。使用 `issue_number`、`writer`、`lead`、`reviewer`、`grant_id`、`valid_from`、`valid_until`、`detector`、`freeze_execution` 和原生冻结证据字段。时间按原批复使用 UTC，限制不得放宽。输入目录取自指定项目的单集目录 `clou<号>-<集号去连字符>/inputs`，不能借用旧卡目录。
2. [输入编译](first_episode.py)按 `{file, sha256}` 读同目录文件。freeze 精确绑定原生冻结执行号与本集三份制作输入。原稿与原冻结帖按 [freeze_script](freeze_script.py) 对照，先由负责人沿原号核到 Guard 真实冻结回执。保留原 TSV，不把 UNVERIFIED 当作通过。每个角色（包括旁白）的 `contracts[角色名]` 给出经核证的声线合同引用及首件和代表槽。合同沿同版批准的 CustomVoice 参数原件，另绑定角色身份、集号和版本、注册号、批准 ID、合同版本与参考 WAV。registry 的 references 按注册号逐项核声线、批准、修订及合同和 WAV 摘要。文件校验不替代授权、实听或同版原生记录。
3. 按 [attest](first_cast.py) 的规范化 JSON 摘要，由负责人及未参与制作的质量岗核实冻结、逐角批准、登记和实岗读取证据。只有核实完毕才各自以本人同卡 Run 留 FIRST-INPUTS/1 原件。引用原作者、未编辑的原生评论，等待正常终态。首次核全后才将新候选的 enabled 设为 true 并用对应的已核摘要，旧清单不动。摘要含 enabled，须先按目标状态计算再送核。
4. 先按 `pilot_turns` 核整集试录集合。本集为 P001、P052 至 P057，旁白和接话共七轮。所有试录均经同版独审通过且负责人采用，才开放集合外任一角色的首次、代表、余槽或补录。选角时，有一轮试录的角色把该轮作为首件，至少两轮的把首件与代表都选在试录内；编译时拒绝循环依赖、缺号或重复号。试录与分组重叠的槽只核一次，不重复生成或计费。
5. 首件通过独审并由负责人明确采用后才开代表槽，二者均通过后开余槽。单轮角色只计首件一次。依据为原件 ID、逐槽注册号、WAV、终态摘要及同卡质量岗 pass、负责人 adopt 原件。补录另核指定质量岗 defect 与前一尝试，沿 `decisions[槽号][尝试号]`、`selected[槽号]` 办。首录为 0，补录依次为 1、2。只更改决策引用时保留输入摘要、既有授权和原账，新候选另存，不能叠开两版。

## 发布、预检与退出

构建器对照仓内固定的禁用基线逐项核项目、原卡、版本、原料摘要、先行集合与索引，另制清单不能自行换卡或漏掉索引。每次现场检查在本次调用内共用同卡评论和 Run 列表。下一次检查重新读取。启用前必须在 Win 受监督子进程的实际身份下核 CLI 和只读权限、最远前序原件的可见性、完整读取和最慢路径耗时，验证仍有足够的 180 秒窗口。核不到时不得领用。

[构建器](first_release.py)只在授权的 Mac 维护端写新的 0700 私有候选目录。须在维护端离线核清输入并能只读访问原卡，沿 [role_package](role_package.py) 取同版依赖。未齐备时不得以测试数据或临时放行替代。

```sh
../decision-service/.venv/bin/python -IB deployment/fanren-audio/first_release.py "$SPEC" "$REVIEWED_SHA256" "$INPUTS" "$NEW_PRIVATE_DIR"
```

Win 仅接收和核验。由受权维护人沿原入口放入全新受控目录，核访问控制。用另行取得的 Mac 构建回执摘要运行 `python -IB first_release.py verify <目录> <SHA256.json的SHA256>`。使用受信维护端的核验脚本，不执行待验包代码。核对文件集合及每个字节摘要，权限拒绝就保留现场，不改 ACL。两端隔离测试都核合成包的生成和接收，Mac 另验真实私有目录模式，Win 另验本机构建被拒。合成测试不证明现场私有包已交付。

核对输出 SHA256.json 及每个文件，双端维护人核实际使用的 Python、依赖版本、受控权限和目录不可篡改。发布前按[受管发行步骤](role-scopes.md)停新、核在途、窗口、票据、锁及余额，保存现役读回和可恢复基线。原发布人按原入口只增本卡独立内容寻址包，不替换既有角色包、受管桥、全局选择器或旧目录。切换后读回新包摘要及实际身份。未核同卡准入、错卡、错岗、过期拒绝、无消费预演和恢复能力时不接生产。

Win 在受限本机原生 Run，以现役受管解释器 `-IB first_cast.py plan ISSUE SLOT ATTEMPT` 获取同一槽的两份 Guard 操作清单及预扣预测。只读 plan 不证明实际权利。使用原资格登记机制分别核 recording.claim 与 recording.produce 或 recording.rework。原账号在原 GPU 排程中必须已有匹配本卡、槽、注册号、原生 Run 的单槽授权窗口，无其他持有人未归窗。入口不会替人创建窗口。需先核实该账号具备合法预约与归窗条件，否则保持停录。按原调度写同 Run 的 FANREN-ROLE-DISPATCH/1，具体字段见 [live](first_cast.py)。有权执行时的参数为 `record ISSUE SLOT ATTEMPT RUN WINDOW DISPATCH`，对账为 `observe ISSUE SLOT ATTEMPT`。Mac 不转交令牌。

本集按完整话轮每槽一次，不自拆超长槽。首录至多 100、补录至多 20 且每轮至多 2 次，领用和调用各至多 120。每次保守预扣监督器 180 秒，4 小时最多 80 次，失败不退款。一次实际授权再取各限制最严者。首次进入 Guard 前保留 first-claim.pending.json。失败、失联或本地账不完整时不得清标记或改号，按原执行号核 Guard、SQLite、Job、进程退出、原件和窗口。停新或到期后由原管理人核在途，恢复已验证的入口并读回；保留原件、待核记录和 first-quota.sqlite3，不回滚额度。
