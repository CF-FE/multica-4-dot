# 独立模型判断

Python 3.10 及以上。仓库根目录可调用 `from raw_judge import JudgeConfig, judge`，也可用 `python3 -B -m raw_judge` 读取 UTF-8 JSON 文件或标准输入。库和 CLI 共用同一请求与回件校验。判断结果供原主责复核。

## 复跑本机模拟端点

```sh
rtk proxy python3 -B -m unittest discover -s tests -p 'test_raw_judge.py' -v
```

测试以 CLOU-48 的两次补交为例，使用摘录和预设回件。模拟端点监听临时回环端口，捕获实际出站请求。同一案例经 Python 函数、CLI 文件和 CLI 标准输入执行，核对结论、引用、请求摘要和用量一致。只给第二次补交时，模拟回件保留第一份输入缺失的诊断。

## CLI 零调用示例

下面的预算为零。预期标准输出中 `error.code` 为 `budget_exhausted`，`record.attempts` 为 `0`，进程退出码为 `2`。

```sh
rtk proxy python3 -B -m raw_judge - \
  --endpoint http://127.0.0.1:9/v1/chat/completions \
  --timeout-seconds 2 --max-output-tokens 128 --max-request-bytes 4096 \
  --remaining-requests 0 <<'JSON'
{
  "question": "第二次补交带来了什么此前没有的信息？",
  "as_of": "2026-11-21T12:23:41+08:00",
  "evidence": [
    {"id": "handoff-1", "text": "第一次补交给出了两份原回执内容。"},
    {"id": "handoff-2", "text": "第二次补交增加了 event_json 包装格式。"}
  ],
  "candidate_labels": ["新增格式", "原样重发"]
}
JSON
```

## 宿主配置

裸调复用 Decision Service 已配置的 OpenAI 供应端凭据。CLI 按 Decision Service 的优先级读宿主注入的 `DECISION_SERVICE_OPENAI_API_KEY` 或 `DECISION_SERVICE_OPENAI_API_KEY_FILE`。有进程内配置的宿主可把已解析的同一供应端凭据传给 `JudgeConfig.api_key`。案例、命令参数和日志只使用配置名。正式决定和反馈继续走 Decision Service 的既有身份与入口。

CLI 默认模型为 `gpt-6.2-sol`，推理强度为 `medium`。可通过 `--model` 和 `--reasoning-effort` 明确选择。指定其它模型时，CLI 仅在显式设置推理强度后发送该字段。Python 调用可用 `DEFAULT_MODEL` 和 `DEFAULT_REASONING_EFFORT` 设置对应字段。返回模型及支持情况以端点回包为准。

宿主负责按截止时点挑选已授权摘录、维护剩余请求数，并为凭据配置对应供应端的完整 HTTPS URL。本机模拟可用字面回环 HTTP 地址。模块检查请求额度、UTF-8 请求体字节数和输出 token 上限，每次调用最多发一次 POST。请求按 Chat Completions 发送 `max_completion_tokens`、`store: false` 和非流式请求，并在本地校验回件。 [Chat Completions 协议](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

命令行参数解析成功后，CLI 将一个 JSON 结果写到标准输出。`answered` 和 `insufficient_evidence` 均返回 `0`，案例、预算、传输和模型回件失败返回 `2`。记录包含案例摘要、提示版本、请求和回包模型、请求的推理强度、耗时、尝试次数、HTTP 状态、已报告的 token 用量及失败代码。缺少的用量和费用用 `null` 表示。超时时保留尝试计数，已送达服务端的请求可能继续执行。连接阶段使用套接字超时，系统 DNS 解析可能独立超时，超过配置时间完成建连时会在发送前停止。

本地模拟端点用于检验调用契约。Vultr 授权维护者可用受管入口执行合成测试并查询实际模型和用量。验证记录与回退步骤见[部署手册](../deployment/raw-judge/README.md)。
