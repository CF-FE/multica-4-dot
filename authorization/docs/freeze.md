# 台本冻结与制作输入核对

2026-12-18 只读核对。**正式冻结由项目负责人在 Multica 原卡写明决定并附冻结清单。** Windows 按轮工具读取已冻结输入。两个样本的原卡附件与 Win 制作目录逐字节摘要一致。直接评论与手工替换仍无法统一拦截。新增受管入口的验证范围见下。未新增冻结、签票、领用或制作。

## 原件与落点

- CLOU-117 从 [v1 退修](http://10.207.56.3:3000/cloud-work/issues/CLOU-117#comment-01a22ea3-cdae-7a53-8419-92f8dfc1d2a8) 到 [v2 独审](http://10.207.56.3:3000/cloud-work/issues/CLOU-117#comment-01a22eaa-60d4-7164-adf5-88a95f66e263)，随后[负责人冻结](http://10.207.56.3:3000/cloud-work/issues/CLOU-117#comment-01a22eac-a821-78dd-a7f6-bd0dcce0bd23) 27 轮供内部制作。原卡冻结帖 r1，Run `01a22eab-a68e-73e8-b4b0-8a65defa609d`。Win 的 [Kimi 交件](http://10.207.56.3:3000/cloud-work/issues/CLOU-117#comment-01a22eba-53d8-7160-b4b3-c2c4f21a822b) 在冻结之后。
- [CLOU-121 冻结原帖](http://10.207.56.3:3000/cloud-work/issues/CLOU-121#comment-01a23213-3b28-7a48-86b1-0d2f1dd0710d) 指定 v1 附件 `01a23189-58e5-769d-bbc4-4a1c8bbb8d6a`。这里只核决定位置，未重办 P023。
- [CLOU-125 冻结原帖](http://10.207.56.3:3000/cloud-work/issues/CLOU-125#comment-01a23212-6d9c-7c49-b17f-da1879db16ea) 对应 41 轮。送审候选摘要以 bcb3d6ae 开头，正式 TSV 以 102cf927 开头。核对时分别按候选和交付版本取证，二者不得互代。Win 工作根的同名 JSON 也与制作输入清单一致。

| Win 工作根下的文件 | 原附件 ID | SHA-256 |
| --- | --- | --- |
| clou117-1102/inputs/11-02-v2.tsv | 01a22ea5-af62-76ce-90ad-8978d68d18ed | 593d346a04c1f81bd550cf0f6012744b7864264019e61c55fbd14d441e2ddf20 |
| clou117-1102/inputs/11-02-freeze-v2.json | 01a22eac-a7d7-71e1-8008-35452fef2cf8 | 3db8990b560e3e67e6105fe368e0ead8863fd193dcf60b4b578463a22ad36f52 |
| clou125-1110/inputs/11-10-v2.tsv | 01a23212-6d55-759c-96a6-e9fb84293458 | 102cf927e43c5491edd5d4022fd2ff4b6704b9912f60f2e654884b3e6eefb962 |
| clou125-1110/inputs/11-10-freeze-v2.json | 01a23212-6ce4-72d1-bacd-04374897a743 | b97ab79a7235bd317df9dd50539fc21ab3e912368f3da59a8eec70f0eae4a175 |

## 下次核验

1. 经办在原有权身份下读回原卡、同版独审及之后的冻结帖，核工作区、项目、任务、作者、修订、有效范围和后续变更。仅凭文件名、工作根副本或审查通过不能决定冻结。以下用已获准的历史样本演示只读核对，附件下载到私有临时目录。

```bash
ws=e25be43b-82b6-419d-9085-bb5c5700b1af
multica --workspace-id "$ws" issue get CLOU-117
multica --workspace-id "$ws" --output json issue comment list CLOU-117 --full
dir=$(mktemp -d)
multica --workspace-id "$ws" attachment download 01a22eac-a7d7-71e1-8008-35452fef2cf8 -o "$dir"
multica --workspace-id "$ws" attachment download 01a22ea5-af62-76ce-90ad-8978d68d18ed -o "$dir"
shasum -a 256 "$dir"/*
```

2. Win 制作维护人检查工具实际读取的 inputs。在两集的 tools/first_pieces.py 和 tools/continue_episode.py 均找到冻结引用。按原始文件字节逐份比较，清单按 UTF-8 解析，核对每轮版本和范围。若不一致只暂停使用对应输入，沿原卡追溯原件，禁止覆盖历史证据。

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath 'D:\fanren-workspace\clou117-1102\inputs\11-02-freeze-v2.json','D:\fanren-workspace\clou117-1102\inputs\11-02-v2.tsv' | Format-List Path,Hash
```

3. **Todo**　负责人和制作维护人先明确正式版本的唯一生效点。若原卡仍允许直接发决定，须让所有制作入口只接受已核验的版本与冻结回执，并限制绕过入口直接替换正式输入。再用独立测试卡验证同版正例、错版、撤销、同号重试及手动替换拒绝，最后沿自然样本核收。在此之前，不能把单独的评论、摘要一致、测试绑定或下游领用验权算作已强制冻结。冻结不产生后续制作或发布权限。


## 受管冻结入口

[freeze_script.py](../../deployment/fanren-audio/freeze_script.py) 与 guard_writer.py 同目录安装。仅限可将同版正式输入固定为一件已上传原卡附件的场景。多件输入须先按原流程核实整份清单和逐件摘要。客户端只验证指定附件，不会自动核验清单所列其他文件。业务独审仍需核同版及用途。

使用原生 Run 注入的绝对路径 MULTICA_CLI_PATH，不搜索 PATH。取件沿原父帖所在完整线程。附件在另一分支时指定 `--attachment-comment` 原交件评论 UUID。检查写入路径时另读同卡可见的完整评论列表，核冲突、原题与直接答复，不输出无关正文。可见范围不完整时停止。

现任项目负责人在原生在办 Run 使用固定业务父帖 UUID、附件 UUID、附件原始 SHA-256 和短版本号。业务父帖参与执行号计算。独立授权根题、答复及新触发帖各有原号。评论触发时只有触发帖即业务父帖才可写，否则回到获准的无评论触发 direct Run。不得换父帖、换副本或重发原题来适配路由。

```bash
python3 -IB freeze_script.py plan --parent "$PARENT" --attachment "$FILE_ID" --sha "$SHA256" --version "$VERSION"
python3 -IB freeze_script.py check --parent "$PARENT" --attachment "$FILE_ID" --sha "$SHA256" --version "$VERSION"
python3 -IB freeze_script.py receipt --parent "$PARENT" --attachment "$FILE_ID" --sha "$SHA256" --version "$VERSION"
```

plan 输出动作清单。check 核回帖路径、同对象唯一原题、执行号、绑定数和独审引用是否存在，只作诊断。receipt 对已绑定的原号查账，先读已耗与原审核引用，取件失效或当前审核撤回不重做冻结。三者均不新建绑定、不签票。实际 bind 会写入授权绑定，prepare 会占票。只有原题已获直接明确答复、同版独审和实际资格均已核实，获权负责人才能用 freeze **实际消费并发布冻结评论**。

签票前、消费前及写帖前重核实际 Run、原题和直接答复关系、项目负责人、在办卡、原父帖、附件归属和下载摘要。受管接续同时保留原计划和独审校验。按原执行号作为幂等键，在原父帖下发布固定正文，回读执行号、批准和独审引用、原任务、作者、修订及内容。最后复查和发帖之间仍可能发生变更。丢响应、已耗无帖或有帖无回报都按原号对账，绝不靠换号重发。writer_returned 只证写者返回。当前 Run 不再可读时由具权主体沿原卡与 Guard 账核收。

隔离测试 `python3 -IB deployment/fanren-audio/test_freeze_script.py` 覆盖受管回调与同号复查、作者和对象错绑、附件改变、未知结果、撤权及改帖。原卡 CLOU-117 只读核过原生返回字段。未在真实负责人 Run 发帖，直接评论旁路与下游正式输入校验仍待验。


## 制作读取处的替换检查

2026-12-18 在 Win 只读比对 inputs 下九个文件的 SHA-256，均匹配各集 tools/first_pieces.py 固定值。以下列摘要前八位。未改动制作目录或运行模型。

| 集 | 现场摘要与读取校验 |
| --- | --- |
| CLOU-117 | v2 TSV 593d346a、冻结 JSON 3db8990b。第 52–56 行核清单、来源及原始字节 |
| CLOU-122 | v1 TSV 9e6617f8、轮次清单 41f2775a。第 49–60 行核两份摘要和每轮结构 |
| CLOU-123 | v2 TSV dc928ff3、制作 JSON ee4f0f6b。第 49–61 行核原附件、字节及轮次 |
| CLOU-125 | v2 候选 bcb3d6ae、正式 TSV 102cf927、冻结清单 b97ab79a。第 37–48 行分别核三份原件、41 轮文本一致性及冻结引用 |

[role_first](../../deployment/fanren-audio/role_first.py) 把版本及来源、冻结摘要写入槽位绑定，自身不读输入字节。[role_reader.inspect](../../deployment/fanren-audio/role_reader.py) 将受固定摘要约束的单集检查值及装配索引分别与配置比对。[role_cast.native_job](../../deployment/fanren-audio/role_cast.py) 重算实际轮次及片段、文字摘要和角色。[win_assembly.prepare](../../deployment/fanren-audio/win_assembly.py) 采用前再次对照原生检查、索引与配置。已有校验可在原脚本及可信配置不变时拒绝单份输入替换，不叠加另一套历史脚本规则。新增隔离测试对原生检查值、装配索引分别注入错版及错来源，四项均须拒绝。

仍缺对同时替换输入和可信配置、绕过制作入口、旧版撤销以及新冻结原帖与正式制作包关联的统一保障。正式启用新版本前，维护人应沿原执行号核负责人回帖、业务独审、原卡权限及 Guard 回执，按同一版本核对实际输入清单。旧样本不回填新许可。
