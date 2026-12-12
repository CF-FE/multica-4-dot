凡人音频只读听核与原卡回程

仅限 fanren-work 授权音频审核。先核同版 WAV 摘要、原回帖和在途。已听部分复用，已有尝试或状态未知只查原件。Win 原岗普通会话在本 Run 工作目录下载原 WAV 并核 SHA-256。实际入口是本机 Qwen2.5-Omni CPU（D:\fanren-work\_preparation\issue2-listening-local-20261104-1323），无需音频 MCP。PowerShell 以原件文件名和摘要替换变量：
$py='D:\fanren-work\_preparation\asr-qa-sensevoice-cpu-20261031-1\venv\Scripts\python.exe'
$tool="$HOME\.multica\integrations\dsh\review_listen.py"
& $py -I -B -X utf8 $tool --single-only --clip $target $sha
仅有目标时用上式。三段齐全且均待听时改为 --clip $before $beforeSha --clip $target $sha --clip $after $afterSha，不先单独跑。只缺声线语气且有授权时用 --voice-only --clip $target $sha。不得重复输入充当邻句。24k 单声道 PCM16，合计最多30秒。不截短、不联网、不录制。核 listen-* 或 voice-* 内 inputs、job、return、原回包与编码日志，附证据及摘要。模型、真人、技术分别计覆盖，不代签。

每次听核包括 pending、失败和历史补听，按原约定回证，不覆盖旧判断。原卡核无同版回程后，在本次允许的触发父帖用原生 mention://agent/ 加现任凡人负责人实际 UUID 具名交还，要求当轮核收并按范围接续，不能仅写称呼。结构化回执要求单独交还时另帖。读回交接与目标 Run，遗漏提及且无在途时只补一次具名引用原回件；投递未知只核原号，不重听、不重派。执行权限和最终验收仍归原岗位。
