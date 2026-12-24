---
id: KC-02-mcp-vs-a2a
title: MCP vs Function Calling vs Skill vs A2A 协议全景对比速查卡
summary: 厘清 Agent 能力扩展（Function Calling / MCP / Skill）与跨 Agent 协作（A2A）的分层职责、协议传输机制、安全边界及生产选型决策矩阵。
---

### 一、四层能力抽象的本质定位

在生产级 Agent 系统中，**Function Calling、MCP、Skill、A2A 并非互斥替代关系，而是分属不同抽象层的互补机制**：

```mermaid
flowchart TB
    subgraph MultiAgent["跨系统协同层（Agent ↔ Agent）"]
        A2A["A2A Protocol<br/>Agent Card 发现 / Task 生命周期 / Artifact 交付"]
    end
    subgraph Cognitive["认知与方法论层（How to Work）"]
        Skill["Skill 技能包<br/>SOP 指令 + 脚手架脚本 + 渐进式披露"]
    end
    subgraph Integration["标准连接层（Agent ↔ Tool/Data）"]
        MCP["MCP Protocol<br/>Host / Client / Server · Tools / Resources / Prompts"]
    end
    subgraph Primitive["模型原语层（LLM ↔ Runtime）"]
        FC["Function Calling / Tool Use<br/>模型输出结构化 tool_call JSON"]
    end

    A2A -->|"内部 Agent 各自按 SOP 执行"| Skill
    Skill -->|"编排调用具体外部能力"| MCP
    MCP -->|"向模型暴露工具 Schema"| FC
```

### 二、核心维度横向对比表

| 对比维度 | Function Calling（原语） | MCP（Model Context Protocol） | Skill（技能/SOP 包） | A2A（Agent2Agent Protocol） |
| :--- | :--- | :--- | :--- | :--- |
| **解决的核心问题** | 让 LLM 以结构化 JSON 表达“调用哪个本地/远程函数” | 消除 `M` 个 Agent 与 `N` 个工具的 `M × N` 胶水适配（变成 `M + N`） | 把领域 SOP、代码模板、检验清单封装为可按需加载的轻量方法论，不爆上下文 | 让不同框架、不同团队、不同权限域的独立 Agent 互相发现、委派长任务并异步回传 |
| **交互双方** | LLM ↔ 本进程 Agent Runtime | MCP Host/Client ↔ MCP Server（工具/数据源） | Agent Runtime ↔ 受控目录/平台 Skill 资产 | Client Agent ↔ Remote Agent（均具备自主推理能力） |
| **底层传输** | 模型厂商 HTTP API 的 `tools` / `tool_calls` 字段 | `stdio`（本地子进程）、`Streamable HTTP`（远程服务，取代旧 HTTP+SSE） | 文件系统（`SKILL.md` + scripts）或企业 Skill Registry API | HTTPS + JSON-RPC 2.0 + SSE 流式状态推送 + Webhook 回调 |
| **状态与时长** | 无状态单步同步调用（通常秒级） | 有会话能力协商（`initialize`），工具调用多为短/中耗时 | 跨多轮指导整个任务执行阶段 | 原生面向**长任务（Task）**：`submitted → working → input-required → completed/failed` |
| **上下文与透明度** | 暴露全部参数 Schema | 暴露 Tools、Resources（只读数据）、Prompts（模板） | **渐进式披露**：启动仅注入名称+摘要，命中后再按需读全文 | **不透明黑盒（Opaque）**：只暴露 `Agent Card`（能力声明与鉴权），不泄露内部 Prompt/记忆/私有工具 |
| **适用边界** | 进程内强耦合核心工具（如 `read_file`、`bash`） | 跨团队复用外部系统连接器（GitHub、Jira、DB、飞书） | 领域最佳实践复用、代码规范、排障手册、审阅清单 | 跨部门/跨组织多 Agent 委托（如运维 Agent 委托发布 Agent / 安全审计 Agent） |

### 三、关键协议工程细节与踩坑点

1. **MCP 协议能力三件套（控制权归属不同）**：
   - **Tools（模型控制）**：LLM 自主决定何时调用，带副作用，必须经 Pre-tool 鉴权与超时隔离。
   - **Resources（应用控制）**：类似只读 REST URI（如 `file://`、`db://schema`），由宿主决定何时注入上下文。
   - **Prompts（用户控制）**：由用户通过 `/slash` 显式触发的标准化模板。
2. **MCP 传输层演进（为何从旧 SSE 升级为 Streamable HTTP）**：
   - 本地开发首选 `stdio`（零端口暴露、随父进程同生共死）；远程生产环境采用 **Streamable HTTP**（单一 `/mcp` 端点，支持无状态短响应或按需升级 SSE 流、支持 `Mcp-Session-Id` 断线重连，解决了旧双端点 SSE 在 K8s 负载均衡与网关超时的痛点）。
3. **MCP vs 直接 CLI / 进程内工具的取舍**：
   - 高频极简本地操作（如 `rg`、`git diff`）：直接 CLI 或进程内函数延迟更低、零 JSON-RPC 序列化开销，且模型对常见 CLI 语法先验极强。
   - 跨语言生态、强鉴权隔离、企业多团队共享连接器：用 MCP 标准化，避免每个 Agent 重复维护 OAuth/Token 刷新与协议解析。
4. **A2A 与 MCP 协同范式**：
   - **纵向用 MCP**：单个专家 Agent 通过 MCP 连接自己的垂直数据源与原子工具（如监控库、GitLab）。
   - **横向用 A2A**：协调 Agent 通过读取远端 `/.well-known/agent.json`（Agent Card）发现专家 Agent，用 `tasks/sendSubscribe` 发起异步委派并接收结构化 `Artifact`，实现权限域隔离与跨框架解耦。
