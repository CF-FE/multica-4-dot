# 角色续制范围与正式选版

## 如何用

在 mac-work 原授权身份下，按原卡 UUID 读本集的所有组。读取会查原登记、Multica 回执及其附件、当前 Win 生产目录和策略摘要。禁止用别的项目身份补读。已有绑定不需要逐槽重填。

```sh
root="$HOME/.config/decision-service/fanren-cover"
"$root/audio-cycle" role-check 01a22d2f-87b0-7b0e-a023-b9154df34c60
"$root/audio-cycle" role-check 01a22d2f-8b1c-7d59-84fa-c09b81e2f8f5
```

现任负责人从原登记分支的活跃 Run 依次执行 `audio-cycle inspect 登记UUID`、`audio-cycle recheck 登记UUID`。前者保留原观察结果，增加 adoption，后者优先核对已采用实物。来自另一分支的选版只按原评论、父评论、作者、Run、版本和文件摘要读取。原登记 Run 与所有写入的身份边界不变。

- `adopted_existing` 表示这份 WAV 已限定内部采用，停止该源的重复修复、送听及续录。历史 pending、not_met 继续保留。原音和派生件各有摘要。遇到后继、待送、证据缺失、更新索引或版本冲突，沿原登记核账；禁止由旧退件自动再生产。
- `groups` 显示角色范围摘要、选定声线、代表句、原生逐槽状态、待核条件和与原生范围取交集后的结果。整体试听反馈只标 `overall_ok`。未具备同版逐字证据时一律保留文本估算，目标与原专项分开判断。
- 当前三个组均为 `prepare_only`。绑定只说明哪些原槽由同一角色经办。它不能签发合同、代替首次采用、解除阶段依赖或产生录制窗口。Mac 受管派发回调对这三个组的 16 槽和 3 个代表槽做停录保护；Win 保留原生领取、预算、互斥及旧工具的全部拒绝条件。

## 按角色绑定

[role_scopes.json](role_scopes.json) 由维护者根据项目原件制备。一次声明单集、冻结稿、角色、拟用声线、代表槽、目标集合与各槽的文本摘要。一个槽只能属于本集一组。项目适配器读取批次采用目录或单集采用索引，验证原始 Job、请求、源 WAV、选版 WAV、实际角色、版本与审核证据。其他项目可复用 [selection.py](../production_cycle/selection.py) 的源件核验，不能复用凡人批准范围。

放行代表资格时，授权与独审分别用原生来源核对。组内 `scope_id` 由单集 Issue、台本、冻结稿、角色、首件、代表句、声线、原音、候选和逐槽文本摘要产生。组批准及独审各自的原评论只读绑定，不从任务正文自动生成授权。独审记录须对应同版实读数、原词、声线、接话、代表性及准确 WAV。原首件使用其他声线或保留例外时，须明确同组范围。授权尚缺或核验结果不一致时不回落到首件自动通过。具体契约见凡人仓 `skills/qwen-tts-skill/references/dialogue-pace.md`，正例由隔离测试覆盖。

本批尚无生产执行授权。未来放行需逐组核项目的有效许可、是否存在撤回及最新选版，沿真实授权更新固定引用，复查原生合同及允许声线。只有解除相应组的停新保护并在正式领取锁内按同一证据复核、原生已就绪、额度与窗口均满足时，才可进入原执行通道。当前 11-07、11-08 的原生领取入口未放宽，单次手工采用不会使余槽可领。

## 发布、回退与证据

从 multica-4-dot 根目录，先验证两仓同版源码及项目规则。在 Win 以内容摘要部署只读读取器，保留原 pace-v1，随后在 Mac 原目录暂存。切换前查在途、活动锁、待送及执行票。按原 Skill ID 和逐次修订号同步改动的四个附件并复核挂载。

```sh
py=../decision-service/.venv/bin/python
"$py" -IB deployment/fanren-audio/install_roles.py stage
"$py" -IB deployment/fanren-audio/install_roles.py verify
"$py" -IB deployment/production_cycle/rehearse.py
"$py" -IB deployment/production_cycle/install.py stage
"$py" -IB deployment/production_cycle/install.py audit
# 候选发行的 entry.py audio role-check 两卡，确认范围、无冲突及无在途后执行
"$py" -IB deployment/production_cycle/install.py enable
"$py" -IB deployment/production_cycle/install.py verify
"$py" -IB deployment/fanren-audio/install_guard.py verify
```

回退先停新并确认在途及两处待送为零，保留原卡回件、采用目录和旧认领。使用 `install.py restore-previous` 恢复 fb6e5e8b…，用 audit 读回。旧版不能读取新选版，回退后须维持停录，不自动恢复旧单。不要撤销原桥保护或改写 Win 原目录。Skill 如需回退，按回退前最新修订逐件还原原四附件，遇并发改动先合并。Win 读取器没有后台进程和写入命令，Mac 版本选择对应目录。

本次 Mac 发行 `8c77d2c52882bc3f76c7bfa80f052a42345b8e49c6324144eb4115bb9b275d54`，Win 读取器 `1d057b34dd0f32d2c29f859dd06e0a43389cea1ab3ea2851abf8b483f6b3ebe0`，qwen-tts-skill 修订 38。

## 2026-12-13 实卡验收

两个负责人 Run 在原登记线程分别串行执行 inspect、recheck 和 role-check，六次均退出 0。独立读取两卡正式文件和受管角色范围，候选与启用后 JSON 逐项一致。原声源结果不变，新的采用状态均为 adopted_existing，待送与后继均为零。

| 原件 | 已采用版本 | 角色范围与原生状态 | 可领 |
|---|---|---|---:|
| [122 负责人回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26db6-6a09-7610-8c33-70d78909ea49) | P005 r2-trim-tempo110，41ba2b03…，原音 pending | 青元子 d5d8f483…，8 槽待原生首件采用 | 0 |
| [123 负责人回执](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26db6-409e-7c1b-a657-4b6f4aeadb34) | P005 手工停顿版，fdcefec5…，原音 not_met | 虚灵 08d4cd64…，7 槽待原生合同 | 0 |
| 同卡青元子 | P016 仍用原音 2a9cd30a…，fresh1 只作试听 | ea43ddb6…，1 槽待代表句及参数核对 | 0 |

[122 试听反馈](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26da7-d0d8-71f4-8112-b42a542e0910)和[123 试听反馈](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26da7-d28f-74eb-b62e-58077a3fe96f)按三个指定版本的整体认可保留，未替代逐项签认。P016 的 1.30 倍专项不改。两集各 45/53，Win 单集目录 WAV 数量分别维持 122、81，16 槽无新增认领。回退、重复处理、错版与生效放行只作隔离验证。没有用生产生成验证放行。

复验覆盖 multica-4-dot 的 production_cycle、fanren-audio、fanren-cover 三套共 103 项，另有 19 项音频登记和 8 项封面登记检查。fanren-work 全仓 185 项通过、177 个子测通过，1 项要求另一个本机私批候选服务的测试跳过。
