# 架构与职责

```mermaid
flowchart TD
    A["原决定与授权证据"] --> B["实际执行入口"]
    B --> C{"可信动作分类"}
    C -->|"L0 / L1"| D["按原生权限办理"]
    C -->|"L2 / L3"| E["Authorization Guard"]
    C -->|"未知或策略冲突"| X["停止该动作"]
    E --> F["Multica API 核身份范围与原件"]
    E --> G["项目适配器核证据与用途"]
    E --> H["PostgreSQL 主库"]
    I["原生评论变更"] -->|"触发器"| J["基线与变更记录"]
    J --> H
    H --> K["重验、消费、登记、回执"]
    E -->|"证据不足或状态不明"| X
```

- **统一策略**　[policy.py](../policy.py) 定义动作最低等级，[protocol.py](../protocol.py) 校验绑定和请求。调用方提交范围标识，不自行选择等级或加载代码。
- **服务端判定**　[authority.py](../authority.py) 处理请求，[native.py](../native.py) 访问 Multica 与主库。[fanren.py](../fanren.py) 和 [P023 规则](../p023_representative_policy.py) 核对同版原件、作者、审核与采用证据。
- **执行入口**　[guard.py](../guard.py) 是 P023 客户端入口，[client.py](../client.py) 负责身份检查、HTTPS 及回执核对。服务端使用 [release_guard 独立 Schema](../install.sql)，与 Multica 共用 PostgreSQL。短票只保存摘要。

| 等级 | 动作示例 | 当前处理 |
| --- | --- | --- |
| L0 | 阅读 Issue | 沿原生读取权限 |
| L1 | 登记决定、隔离测试、请求停止 | 沿原有职责和权限，记录决定不会自动授予执行权 |
| L2 | 代表轮登记、录音领用 | 受保护，当前仅为代表轮登记提供业务适配 |
| L3 | 发布、扩大权限、对外承诺 | 要求更严格的审批与独审。当前没有配置可执行的 L3 动作 |

等级表不会自动拦截任意 CLI、SSH 或人工操作。只有把实际副作用收敛到受控入口，才能对该动作声明强制验权。

## 一次执行如何完成

下图展示 [登记客户端](../guard.py) 内部的两步协议。负责人只调用一次 `--register`，无需手动传递短票。

```mermaid
sequenceDiagram
    participant R as 负责人当前 Run
    participant G as Guard
    participant P as PostgreSQL
    R->>G: prepare，提交执行号及原件引用
    G->>P: 核身份、范围、证据版本与额度
    alt 证据不完整、已撤销或超额
        G-->>R: blocked，返回原因
    else 满足条件
        G-->>R: prepared，返回版本和短票
        R->>G: consume，沿同一执行号提交原票
        G->>P: 在事务内锁定并重验
        alt 授权有效且凭据未消费
            P-->>G: 消费并写入资格登记和执行回执
            G-->>R: registered
        else 已变化、过期或重放
            G-->>R: 拒绝或返回错误
        end
    end
    opt 响应丢失或执行结果未知
        R->>G: receipt，查询原执行号
        G-->>R: 已登记、未消费、过期、已失效或未知
    end
```

**授权、短票和回执分别管理。** 原授权决定可做什么、可做几次。短票仅供一次执行，过期后先重验已有授权。回执回答某次动作是否已经提交。换班、换 Run 或网络超时都不能成为重复扣额的理由。登记与消费可以在同一数据库事务完成；外部录音或发布另需执行端幂等及结果对账。

[返回 Authorization Guard](../README.md)
