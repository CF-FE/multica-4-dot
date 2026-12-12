# 通用生产接续验收记录

2026-12-12，北京时间。对应[四期规划](production-continuation-plan.md)和[部署、接入与回退手册](../deployment/production_cycle/README.md)。本轮发布接续工具，原登记、执行和验收结论不变。

## 现场切换

11:39:43 切换前检查，11:41:44 复核。工作区 e25be43b-82b6-419d-9085-bb5c5700b1af，凡人项目 be3d81b3-9bbd-4b58-98f6-6180911cea96。CLOU-120、121、122、123、125、164、165、166 在两次检查均无活动 Run。共享排程最后一条为 123 归窗，原 Job PID 13972 退出 0，已领 1/1。本轮未创建 Run、发帖、领窗、请求模型、改写登记或制作素材。

| 项目 | 原值 | 现场读回 |
| --- | --- | --- |
| mac-work 的 production/active | a45231ba32abd12ba15242e28e3b7eaa5b28c4e1b17b71b8c5f527bd6c7356a0 | 36d11d99bbeb61b1b37a46a1ba5410ccb793565c5c151c8e961b5f259c160840 |
| 封面补证 | cover-evidence-v1 | cover-evidence-v2，原逐登记锁保留在 v1，公共证据文件摘要 f160ab2ffd70a97a906bf6c405e43247a22c17331e09799c82128d20069e41b7 |
| qwen-tts-skill | b0d5f029-f129-4a87-a692-84d73d677595，r30 | r31 放共享依赖、r32 换只读入口、r33 更新说明。每次按前一修订写入并核对正文与全部附件，最终共 32 项含正文。凡人负责人原挂载 enabled |
| 路由与后继 | 音频 15、封面 1 | 全部 16 条逐笔相同。登记待送 0/295、结果待送 0/28，封面槽 0 |
| Win 原单槽认领 | 10 | 10，按 registration_id、segment 排序后整行列表 repr 的 SHA-256 均为 3db80ce978b2601b3fbfb8f37a72746df508486a8b9614cfd05c5a75ff4c91bf |

Mac 的 source.sqlite3 两次文件摘要均为 b3228b37132323a98bdabcbfe022c9b328b9170b2737389acf282157f7a092ce，cover/slots.sqlite3 均为 38960de0ecdd3aff75fae221ff7ee0474ac86496c06f0c6d4a3c01a6dd265e64。额外核对逻辑行、回执和原生 Run，防止只凭文件摘要推断业务。12 条登记有本地已确认观察，4 条缺终局登记结果及观察。该统计仅描述本地回执覆盖，不能据此推导 4 笔生产待办。

正常启动器 run pending 返回空，cover-cycle status 仍启用原项目，audio-cycle 与 cover-evidence 的帮助入口可加载。直接从原 Skill 下载到临时目录运行，122、123 的回程与统筹命令逐字段相同。未另外触发岗位 Run，尚待下一次自然 Run 检验实际挂载目录。

## 原件和判定

| 原件 | 实测 | 证明边界 |
| --- | --- | --- |
| [121](http://10.207.56.3:3000/cloud-work/issues/CLOU-121) | P023 整轮原登记 0f51a3e4-77ec-5590-bd18-56c44f7f3269 保持原路由和 Win 认领 | 未重录、未补回账 |
| [122 直接交接](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a267f3-761d-7056-af78-e9e5ede39c0f) | 负责人 Run 01a267f3-7635-7da4-a3c7-db9c0b40cf9c 和[原回帖](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a267f6-e29d-79d4-8849-98d719149120) 匹配 | 证明收到回件，未推导业务采用 |
| [122 封面证据](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a26485-065e-7adc-a416-6da97ce8cbda) | 原登记 eda0ab31-d0d0-5c58-851f-da7f88e2fb8f，原 r1 不变。模拟 r2 丢 ACK，连续恢复两次均止于 r5 not_met，有效新增修订序列 2、3、4、5 | 原素材和线程只读，写入只到临时库和模拟服务，没有线上补办或选稿 |
| [123 原审核](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a2682f-65b6-79b0-be59-ae5a03c0f403) | 由实际时间重建 10:58:45 未交接、11:00:00 在途。沿[补帖](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26830-9391-75b9-9482-557195f817c8)找到 Run 01a26830-93ae-7d03-8ddd-de8149932f0f 和[负责人回复](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26833-b175-725a-98ac-b321100448b3) | 新入口 inspect-result 核原登记 54b8ff25-14fc-5069-8931-35a2cf1d19df 的 r5、观察 r1 均为 not_met，待送 0。业务未达标，回账已确认 |
| [125 结案原件](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a267e1-514b-7647-affd-94327897aad6) | 只读核回原 Run 和原回复。用旧观察及重新下载的两份原 WAV 检查范围、原执行、独审、摘要和有效帧。r7 为 6834 基点，r6 为 7548 基点，按 7500 下限命中 8294fa9e-a603-5c9d-a2e7-70e61167beb4 | 返回 listening_required 代表复测时的分支。原卡 done，不重复听核、签认或改变历史退件 |

原件重放使用 [replay_originals.py](../deployment/production_cycle/replay_originals.py) 和 [replay_evidence.py](../deployment/fanren-cover/replay_evidence.py)。既有观察按当时的本地回执重建，不能用作当前授权。临时下载目录先解析真实路径，保留 WAV 链接检查。

## 隔离验收和继承

- 接续库 27、音频 19、封面 23、审核 Python 12 及 Node 11、登记器 19 和 8、凡人项目 172，共 291 项通过。凡人私聊核证回环候选缺独立环境，1 项跳过。子测试、复跑和独立包内重复用例不另计。
- 隔离验证了双领竞争、未知受理只查账、待送阻断、旧版认领新版交付、退回紧邻发行再启用、三版音频模拟丢 ACK。决策恢复使用模拟模型与内存传输。未在现网制造故障。
- 独立库重复构建摘要 a00cebf197ff59eb3ff626aae2097974269525f4eaea4077b7d36da51d8c98f8，解包后 20 项契约用例通过。目录探针读回凡人、协作路由隔离验证 89b40951-f5ce-4e55-9764-93e1fc6b42b3 和 Multica 运行时验证 475b0f30-b363-428f-85ac-d95fc12fa1ee。两验证项目共用负责人 47bd6ead-eec5-4ab1-a3be-f13d9d8efd2d。使用真实目录和模拟场景，3 个同项目组合通过，6 个跨项目组合均拒绝。验证项目未启用生产。
- 第二个有授权的真实业务项目仍缺自然首件及下一版。该阶段须按规划核生产写者、有效授权、原子领用、跨版恢复和真实验收，再统计配置次数和节省调用。未作自然样本达标率推断。视频继续 TODO。

## 回退

先停新、保留已领交件和对账。按[引擎手册](../deployment/production_cycle/README.md)用同版源码 rollback 并 audit 核 a45231ba。封面补证独立使用 install_evidence.py rollback，verify 核 v1。Skill 按实时修订逐项恢复 r30 对应的说明、旧入口，最后移除本轮新增依赖，保留并发的无关改动。回退前后核原号、待送与 Win 认领。禁止恢复旧数据库或清空动作标记。

## 停顿修复发行与验证

2026-12-12 北京时间 14:13 在 mac-work 切换，14:16 复核。详情见[音频接入与回退](../deployment/fanren-audio/README.md#停顿修复与自动转听)。本节记录后续增量，前节保留原时点。

- 原共享发行 36d11d99bbeb61b1b37a46a1ba5410ccb793565c5c151c8e961b5f259c160840 已保留。当前 production/active 为 fb6e5e8bfe057c891ba16abbff61c91eaabf37b06990da231561f4722d5b2d3d。Mac 受管回调摘要 1950f10306433f8843daefc6e6dd080f390fc9570c743a2e7641caa60992ecc9。原安装器、共享命令和 Win 执行账保留。独立通用库导出摘要 97075e13e948d8edcdc076823344e25ceb633ea8ac935fbe0e0b5c3cadf11add。
- 原 qwen-tts-skill 的 references/v2-audio-continuation.md 从 r33 更新至 r34，摘要 712d90f413e683a0247db08a0cd3d0a3ee9d4b2802b8ebd72ef1fbfdb2684f79。原 ID 及负责人挂载仍有效，正文及附件合计 32 项已读回。
- 切换前后 CLOU-120、121、122、123、125、164、165、166 均无活动 Run 和启用唤醒。15 笔音频、1 笔封面路由与唯一后继无差异。Mac 源账摘要 f75016d4ebf9aff436f57e3022f251662b3f835c26ef1b09e7e9f4c7c51c54ae，封面槽库仍为 38960de0 开头的原摘要。登记 295、结果 29，待送 0/0，封面槽 0。Win 10 条认领前后仍为 3db80ce9 开头的原摘要。没有为测试重新生产、续额或改写项目原件。
- 当前接续范围沿原部署的 11-07 P005 与 11-10 P028 受管绑定。未扩大 121、123 原票范围，也未激活历史退件。已有认领先对账，证据不全保留待核。

| 现役入口的只读回放 | 结果 |
| --- | --- |
| [123 P005 fresh1](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a26823-8638-79c5-883f-237b6b4d4b29) | 原音 fbfb4a7a，七处近静音共缩短 117120 帧。有效 14.22 → 9.34 秒，按稿 39 字估算 63.8971% → 97.2823%。保留的 226560 帧与原件逐样本一致。副本 3ca7352d9e8a740747b858730c299b775ca212583bc3296bc630cc695759dba9，切点及实测文件 f7e8a64e561f34516bd2a1426503a7dd3504e4b1f2b5ff1df0a59de52b531e43。分支 listening_required |
| [122 P005 r2](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a263dc-3f9a-7516-9f18-5a8a904761f7) | 用原件与原峰值检测口径复测 53.46%，无足够安全余量，no_safe_repair，不生成 WAV、不授权重录 |
| [122 P035 B](http://10.207.56.3:3000/cloud-work/issues/CLOU-122#comment-01a25d36-ba19-71a3-a002-0c582e164877) | 82.20%，review_original，保留原候选不修 |
| 125 r7、r6 | recheck 沿原历史链复用已达标 r6，无新修复，未重派已结案听核 |

**证据边界**　123 历史专票没有新路径所需的结构化 speed_standard 和 speed_measurement，原件回放显式提供其历史检测口径，未给线上补造输入。此前公子试听及 [OMP 原核收](http://10.207.56.3:3000/cloud-work/issues/CLOU-123#comment-01a268ce-b672-76d3-8710-5efd79dff446) 涉及 fdcefec5 手工副本（96.15%），不同于本次自动副本。后者只完成技术验收，未送重复独审或采用。下一笔已授权且符合结构化条件的自然退件仍需核真实评论、双附件摘要、指定审核 Run、回件和最终采用范围。自动转听后回件缺失或副本退回只核账，不据此自动重录。

**隔离验证**　将已安装的接续代码、123 原 WAV 和隔离登记、原生接口夹具组合，模拟原帖受理后丢 ACK，后续再调用两次只查原号。共一次模拟评论、一个模拟审核 Run，附件与正式预演副本一致，续录计划、登记、模型调用均为零。另验旧版认领新版交件、待送阻断、切回相邻版并再次启用、双类受管票直调拒绝、策略或 Run 改变和进程异常退出后凭据失效。

**可复验命令**　从仓库根执行。两次原件回放均只读生产。安装测试和异常模拟使用隔离目录。

```sh
py=../decision-service/.venv/bin/python
"$py" -IB deployment/production_cycle/install.py verify
"$py" -IB deployment/fanren-audio/install_guard.py verify
"$py" -IB deployment/production_cycle/replay_pause.py
"$py" -IB deployment/production_cycle/replay_originals.py
"$py" -IB deployment/production_cycle/rehearse.py
"$py" -IB deployment/fanren-audio/replay_cycle.py
"$py" -B -m unittest discover -s deployment/fanren-audio
"$py" -B -m unittest discover -s deployment/production_cycle
```

本轮接续库 32、音频 33、封面 23、审核 Python 12、审核 Node 11、登记器 19+8、凡人仓 172，共 310 项通过。另 1 项需要专用隔离审批回环端点，跳过。重复运行及独立包的 25 项不另计。
