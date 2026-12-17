# CLOU-99 历史来源隔离核查

在 win-work 原 Python 环境使用 `python -IB audit.py D:/fanren-workspace`，离线单测使用 `python -IB test_audit.py`。过程仅把源文件当字节证据，从不导入旧脚本、加载模型、领取槽位或改动回执。报告中的 `switch_allowed` 固定为 false。本工具只核历史来源和执行号，不能替代音频、签认、交付回程的完整验真。

## 现场证据与边界

- 在单集 `clou*/tools/*.py` 288 个直接子文件中，以两个 CLOU-99 原件摘要为起点反向遍历 64 位十六进制引用，13 个直接消费者、114 个含起点的传递相关脚本，分布于 27 个目录。内容相同的副本按文件分别统计。此扫描不发现动态拼接、二进制或目录外的未知依赖。
- 额外核对 bridge 监督器、各角色包 role_scopes.json 和同层工具 JSON，25 个文件引用上述集合。当前监督器固定 dialogue_continuation 摘要，cdc29186 和 c62ed591 角色包均校验 CLOU-122、123 的 continue_episode.py。旧包存在引用不等于仍在运行。
- 6 组共 18 个历史请求均通过来源、Run 与槽位操作号核对。原读取器以当前 __file__ 计算 adapter_sha256，且部分上层入口将脚本路径重新指向自身。改变执行文件会冲击历史原件重读。不得修改旧 request.json 或用旧摘要冒充新脚本。
- 共享 Qwen 环境中 qwen3_tts_model.py 原始摘要 e1da450732857c1f5fe3e36ebab85db2f6dc6a48caaff6973f463384e30275e4，在环境根与下一层 12 个 JSON 清单中有引用。修改共享包将影响环境核验，在 generate_custom_voice 才拦截也晚于占额和模型加载。

## 切换前置条件

两处旧写者保留为未接入。先将历史来源独立存为不可直接执行的只读证据，用新读者核原请求、全部制品与回程。新运行包须独立校验其实际摘要，隔离验证 53 件整集、角色续办和旧请求同号对账，再由具备授权的受控执行身份独占模型加载和资源写入。旧读写混用入口没有等价替代前禁止直接更换摘要、修改共享 Python、恢复归档执行或据此放行生产。

Win 的隔离目录负例中，目标账号虽出现拒绝建目录的 ACL，实际 Python mkdir 仍成功。已清理实验文件，未向历史目录应用该方案。不能把 ACL 文本当作已阻断，也不能替换或篡改正式请求的摘要来消除依赖。

## 2026-12-18 迁移前逐入口追踪

在获准的 Win 原环境运行以下只读命令。参数必须是待查角色写者包的完整目录名。只读包缺 role_cast.py 会拒绝，不得把只读包当作写者验收。

```powershell
& $ttsPython -IB preflight.py D:/fanren-workspace cdc291867ca9733e458d2aab86a99a5c418da9607e3b16ec9de03fa679570f9c
```

迁移前保留输出中的历史请求逐件摘要、角色脚本与清单摘要、各入口最短依赖路径和对应文件指纹。先核包名是否确实匹配当前派发，再查路径。空路径只表明未找到明文摘要链。切换时沿原清单核 18 个请求的原始字节，任何差异都要先核原件。该检查不改受信摘要、不执行旧代码，也不能证明运行时不会动态加载其他脚本。

- Win 只读实测 cdc29186 的 role_cast.py 摘要前缀 7dfffc4562，18 个请求通过来源与操作号核对。CLOU-122 与 123 的 continue_episode.py 分别经 117、116、112、106、105 的 cast_compat 与 continue_episode、104 到 CLOU-99 的 casting_proposals.py，最短路径各 9 个文件。c62ed591 仅有读取、装配与配置文件，未发现 role_cast.py。
- audio-speed-bridge/audio_speed_supervisor.py 第 115 行固定加载 dialogue_continuation.py，再取其 base 指向 casting_proposals.py，随后改写 base.__file__。旧脚本 CLI 和生成函数同文件。删除 CLI 会破坏现有摘要，且仍可直接调用生成函数。只移出 dialogue_continuation.py 也会使监督器失效。
- 下一步先迁移监督器和角色入口的运行依赖，将历史摘要只用于旧证据字节，运行包按新摘要独立验证。完成上节切换前置后才可移出旧写者。当前两个入口仍未退役。
