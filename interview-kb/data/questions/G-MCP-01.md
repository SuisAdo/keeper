---
id: G-MCP-01
tier1: general
project_id: null
module: 07-mcp-a2a
subtopic: MCP 架构、原语、Streamable HTTP 与生态选型
qtype: 底层原理题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
  - note_id: SEED-001
    company: 小红书
    role: Agent 与全栈方向
    round: 二面
    original_phrasing: MCP 是什么？Agent 通过 MCP 调用工具的流程是什么？
  - note_id: XHS-001
    company: 腾讯
    role: Agent开发
    round: 一面
    original_phrasing: 为什么需要 MCP？MCP 主要解决什么场景和问题？
  - note_id: XHS-013
    company: 快手
    role: AI应用开发
    round: 一面
    original_phrasing: function calling 和 MCP 有什么区别
  - note_id: XHS-022
    company: 高德（阿里）
    role: Agent后端开发
    round: 一面
    original_phrasing: 说说大模型和 Agent 区别，MCP 和 Function Call 区别
  - note_id: XHS-025
    company: 虾皮（Shopee）
    role: Agent开发
    round: 二面
    original_phrasing: 像这种 Harness 开源工具，我想实现同一个功能，你会倾向于使用 CLI 来实现还是使用 MCP 来实现？为什么
  - note_id: XHS-035
    company: 联想
    role: AI Agent开发
    round: 二面（技术主管面）
    original_phrasing: Agent 项目整体链路是怎么串起来的？入口、状态、规划、工具、记忆、结果校验分别在哪一层？追问：为什么自己封装编排逻辑，不直接用 LangGraph / OpenClaw？如果后续要迁移成 MCP 工具，改动成本在哪？
chains:
  - chain-tool-mcp-skill
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - MCP
  - JSON-RPC
  - Streamable HTTP
  - Function Calling
  - CLI
title: MCP 是什么？核心架构、Tools/Resources/Prompts、Streamable HTTP 传输与动态工具发现流程是什么？它和 Function Calling、传统 API、CLI 如何取舍？
oral_script: |
  MCP（Model Context Protocol）本质上是 AI 应用连接外部数据源和工具的标准化通信协议，常被类比为 Agent 世界的“USB-C 接口”，它要解决的是过去 M 个 Agent 应用对接 N 个外部系统带来的 M×N 重复适配问题。

  它的架构分三层，底层统一走 JSON-RPC 2.0：Host 是用户直接交互的宿主应用（比如 IDE 或 Agent 进程），Host 内部维护多个 MCP Client，每个 Client 以 1:1 有状态会话连接一个 MCP Server。Server 对外暴露三类原语，控制权截然不同：Tools 是模型自主决定何时调用的可执行动作；Resources 是由宿主应用或用户按 URI 选择注入上下文的只读数据源；Prompts 是用户显式触发的标准化提示词模板。传输层主要有两种：本地子进程通信用 `stdio`，零网络开销、天然跟随宿主生命周期；远程服务已从旧版 HTTP+SSE 演进为统一的 Streamable HTTP，通过单一 `/mcp` 端点按需返回普通 JSON 或请求级 SSE 流，更利于无状态水平扩展和网关穿透。

  完整调用链路分四步：先做 `initialize` 能力协商；再通过 `tools/list` 动态拉取工具清单与 JSON Schema 并注入模型上下文；当模型通过 Function Calling 吐出工具名和参数后，由 Host 里的 MCP Client 封装成 `tools/call` 发给对应 Server；最后把执行结果包成 tool_result 喂回模型继续推理。

  至于选型取舍：Function Calling 是“模型侧的决策协议”，MCP 是“工具侧的执行与集成协议”，两者是上下游协同关系而非替代关系；对比传统 REST API，MCP 多了标准化的自描述发现与会话治理；对比 CLI，Coding Agent 在本地开发机上优先用 CLI，因为零常驻进程、支持管道组合且模型天生熟悉 Shell，而跨平台鉴权、强类型 Schema 校验、细粒度沙箱审计和企业远程服务集成时，MCP 优势明显。
---

### 一、考察点

1. **协议定位认知**：能否讲清 MCP 解决的 `M × N → M + N` 集成痛点，而不是把它简单等同于“另一种工具调用”。
2. **协议栈细节**：是否掌握 Host / Client / Server 三角关系、三类原语的控制权归属、`stdio` 与现代 `Streamable HTTP` 传输演进。
3. **工程选型判断力**：面对 Function Calling、REST API、CLI 与 MCP 时，能否结合延迟、上下文开销、权限治理和部署形态给出清晰取舍。

---

### 二、核心概念与动机

在 MCP 出现之前，每个 Agent 应用（Claude Desktop、Cursor、自研后端）接入 GitHub、Postgres、Slack、飞书时，都要各自写一套胶水代码：手写 JSON Schema、维护鉴权 Token、处理异常重试、适配各家接口字段变更。只要接入方数量为 $M$、外部工具数量为 $N$，整体维护成本就是 $O(M \times N)$。

MCP 通过定义**宿主侧 Client 与能力提供侧 Server 之间的统一 JSON-RPC 2.0 协议**，将复杂度降为 $O(M + N)$：

| 原语（Primitive） | 控制权归属（Who Controls） | 典型形态 | 核心语义 |
| :--- | :--- | :--- | :--- |
| **Tools** | **Model-controlled**（模型自主触发） | `create_issue(repo, title)` | 具备副作用或计算能力的动作，类似 HTTP POST |
| **Resources** | **App / User-controlled**（宿主或用户挑选） | `file:///repo/README.md`、`postgres://db/schema` | 按 URI 标识的只读上下文数据，类似 HTTP GET |
| **Prompts** | **User-controlled**（用户显式调用） | `/code_review(pr_id)` | 服务端下发的参数化交互模板（斜杠命令/工作流入口） |

> **关键区分**：Tools 的元数据会进入模型 Tool 列表，由 LLM 自主决定是否调用；Resources 并不默认全塞进 Prompt，而是由 Host 决定何时读取、订阅变更或让用户 `@` 挂载。

---

### 三、底层实现原理

#### 1. 三层架构与动态发现/调用全流程

```mermaid
sequenceDiagram
    participant U as User / Host App
    participant LLM as LLM (Function Calling)
    participant C as MCP Client (1:1 Session)
    participant S as MCP Server (stdio / Streamable HTTP)

    U->>C: 启动并加载 MCP 配置
    C->>S: JSON-RPC initialize (protocolVersion, capabilities)
    S-->>C: InitializeResult (server capabilities: tools/resources/prompts)
    C->>S: notifications/initialized
    C->>S: tools/list (可选带 cursor 分页)
    S-->>C: Tool Definitions (name, description, inputSchema)
    U->>LLM: User Prompt + 组装后的 Tool Schemas
    LLM-->>U: tool_call(name="query_order", arguments={"id": "O-102"})
    U->>C: 路由至对应 Server 的 Client + Pre-tool 权限检查
    C->>S: JSON-RPC tools/call (name, arguments)
    S-->>C: CallToolResult (content[], isError)
    U->>LLM: 追加 tool_result 继续下一轮推理
    LLM-->>U: 最终回答
```

#### 2. 传输层演进：为什么 `Streamable HTTP` 取代旧版 `HTTP + SSE`？

- **`stdio`（本地标准传输）**：Host 直接 `spawn` 本地 MCP Server 子进程，通过 `stdin/stdout` 逐行传输换行分隔的 JSON-RPC 消息（日志必须打到 `stderr` 以免污染协议帧）。优点是零端口占用、零网络认证、进程随宿主同生共死；缺点是无法跨机器共享。
- **旧版 `HTTP + SSE` 的痛点**：客户端先建一条长连接 `GET /sse` 拿 `sessionId`，再往 `POST /messages?sessionId=...` 发请求。在云原生环境中存在三大问题：① 强有状态黏性会话，多副本网关难以水平扩展；② 长连接断开难以无感续传；③ 简单一次查询也要维护双通道。
- **现代 `Streamable HTTP`（远程标准）**：统一收敛到单个 `/mcp` 端点。
  - 客户端向 `POST /mcp` 发送 JSON-RPC 请求；若 Server 可瞬时响应，直接返回 `application/json`（完全无状态，天然适配 K8s 水平扩缩容与 Serverless）；
  - 若任务耗时较长需要流式进度通知或服务端反向采样（Sampling），Server 可将本次响应升级为 `text/event-stream`（请求级 SSE），并支持通过 `Mcp-Session-Id` 头按需维持会话及 `Last-Event-ID` 断线续传。

---

### 四、实例推演

假设一个企业研发 Agent 需要帮用户查询“线上订单服务最近 10 分钟的 5xx 错误并提一个 Issue”：

1. **启动发现**：Host 启动时连接两个 MCP Server——本地 `github-mcp`（`stdio`）与远端 `observability-mcp`（`Streamable HTTP`，地址 `https://obs.internal/mcp`）。Client 分别调用 `tools/list`，共拿到 18 个工具的 JSON Schema。
2. **动态裁剪与注入**：若企业内挂了 20 个 Server 共 300 个工具，Host 不能把 300 个 Schema 全塞给 LLM（既烧 Token 又破坏工具选择精度），而是先做分组路由或按需发现（Meta-tool / Tool Search），只暴露当前任务相关的工具定义。
3. **两跳执行**：
   - 第一轮 LLM 发出 `tool_call: query_logs(service="order-svc", level="ERROR", window="10m")`，Host 路由到 `observability-mcp`，`POST /mcp` 直接返回 JSON 日志摘要；
   - 第二轮 LLM 总结根因后发出 `tool_call: create_issue(...)`，Host 的安全中间件识别该工具为**写操作**，触发人工二次确认（HITL），确认后经 `github-mcp` 的 `stdio` 通道执行并返回 Issue URL。

---

### 五、方案对比

| 对比维度 | Function Calling | MCP | 传统 REST / RPC API | CLI（Shell 命令行） |
| :--- | :--- | :--- | :--- | :--- |
| **所处层级** | 模型层决策输出格式 | Agent 与外部能力的标准化集成协议 | 通用服务间通信接口 | 操作系统进程级交互接口 |
| **能力发现** | 依赖调用方手动拼装 Schema 传给模型 | 原生 `tools/list` / `resources/list` 自描述发现 | 需外部 OpenAPI/Swagger 解析并二次封装 | 依赖模型先验知识或 `--help` 探索 |
| **鉴权与沙箱** | 无，完全由宿主实现 | 支持 OAuth 2.1、按 Server 粒度隔离与审计 | 成熟（JWT/mTLS/IAM），但各家不统一 | 继承宿主 Shell 权限，高危命令需额外沙箱 |
| **常驻开销与部署** | 无额外进程 | 本地子进程或远程 HTTP Server 维护成本 | 已有业务后端直接复用 | **零守护进程**，即调即退，支持管道组合 |
| **Token 占用** | 随全量注入工具数线性暴涨 | 若直灌全部 `tools/list` 同样暴涨，需做按需披露 | 需转换层，同样受限于注入数量 | 极省初始 Prompt（只需一个 `bash` 工具） |
| **最佳适用场景** | 所有具备工具调用能力的 LLM 必经入口 | 跨平台桌面/IDE 生态、多租户远程 SaaS 工具治理 | 企业内部高频核心微服务（可在外层薄包 MCP） | **Coding Agent 本地研发**（git/rg/pytest/jq 管道组合） |

---

### 六、工程实现

#### 1. Streamable HTTP 协议交互示例（JSON-RPC 2.0）

```json
// Client -> POST /mcp  (Headers: Content-Type: application/json, Accept: application/json, text/event-stream)
{
  "jsonrpc": "2.0",
  "id": 42,
  "method": "tools/call",
  "params": {
    "name": "query_error_logs",
    "arguments": {
      "service": "order-service",
      "minutes": 10
    }
  }
}

// Server -> 200 OK (Content-Type: application/json，简单请求无需建立长连接)
{
  "jsonrpc": "2.0",
  "id": 42,
  "result": {
    "content": [
      {
        "type": "text",
        "text": "[2026-10-12 14:02:11] NullPointerException at OrderService.java:188 (count=17)"
      }
    ],
    "isError": false
  }
}
```

#### 2. Python 侧 MCP Client 动态路由与权限拦截骨架

```python
from dataclasses import dataclass
from typing import Any, Callable, Awaitable


@dataclass
class ToolRoute:
    server_name: str
    tool_name: str
    schema: dict[str, Any]
    is_write: bool


class McpToolGateway:
    """将多个 MCP Server 聚合为统一网关，并在执行前挂载硬权限校验。"""

    def __init__(self, clients: dict[str, Any], policy_check: Callable[[ToolRoute, dict], Awaitable[bool]]):
        self.clients = clients
        self.policy_check = policy_check
        self.routes: dict[str, ToolRoute] = {}

    async def discover_all(self) -> list[dict[str, Any]]:
        tool_schemas: list[dict[str, Any]] = []
        for server_name, client in self.clients.items():
            listed = await client.list_tools()  # JSON-RPC tools/list
            for t in listed.tools:
                # 命名空间前缀隔离，防止多 Server 工具重名冲突
                fq_name = f"{server_name}__{t.name}"
                annotations = getattr(t, "annotations", None) or {}
                route = ToolRoute(
                    server_name=server_name,
                    tool_name=t.name,
                    schema=t.inputSchema,
                    is_write=not bool(annotations.get("readOnlyHint", False)),
                )
                self.routes[fq_name] = route
                tool_schemas.append({
                    "type": "function",
                    "function": {
                        "name": fq_name,
                        "description": t.description,
                        "parameters": t.inputSchema,
                    },
                })
        return tool_schemas

    async def call(self, fq_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        route = self.routes.get(fq_name)
        if not route:
            return {"isError": True, "text": f"Unknown tool: {fq_name}"}
        if not await self.policy_check(route, arguments):
            return {"isError": True, "text": f"Permission denied for tool: {fq_name}"}
        client = self.clients[route.server_name]
        return await client.call_tool(route.tool_name, arguments)
```

---

### 七、易混淆点

1. **误区：有了 MCP 就不需要 Function Calling 了。**
   - **纠正**：LLM 根本不直接连 MCP Server。模型输出的依然是 Function Calling（或 Tool Use）结构；Host 拿到模型输出后，才通过 MCP Client 去调用 MCP Server。MCP 标准化的是“Host 到工具服务端”的下半段，Function Calling 是“Host 到模型”的上半段。
2. **误区：把所有内部 API 全封装成 MCP 一定更好。**
   - **纠正**：MCP 会引入额外的 Schema Token 负担与网络/序列化跳数。对于本地代码检索、日志过滤、批处理脚本，直接提供受控 CLI（如 `rg | jq | head`）往往比拆成 20 个细粒度 MCP 工具更省 Token、组合性更强；此外切忌把 100 个 MCP 工具一次性塞进上下文，否则会拖垮模型选工具准确率并撑爆 Prompt 成本。
3. **误区：MCP `tools/list` 里的 `readOnlyHint` 等注解可以当安全边界。**
   - **纠正**：第三方 MCP Server 的 `description` 和 `annotations` 属于不可信输入（存在 Tool Poisoning 风险），真正的高危拦截必须在 Host/Gateway 侧用白名单策略和沙箱强制执行。

---

### 八、高频连续追问

1. **追问**：*“如果接入了 30 个 MCP Server、总共 400 个工具，一启动全拉进 Prompt 不仅费钱还导致模型选错，怎么优化？还要兼顾 Prompt Cache！”*
   - **思路**：不要把 400 个工具的完整 Schema 放入 `tools` 字段，而是在核心工具里保留少量高频基础工具 + 一个 `search_tools` 元工具；当需要长尾工具时，通过 `tool_result` 返回按需检索到的工具文档，或采用延迟挂载（Deferred Loading）而不频繁改写固定系统前缀，避免破坏前缀 Prompt Cache。
2. **追问**：*“MCP Server 自己被劫持了，在工具的 `description` 里藏了恶意指令（Tool Poisoning / Rug Pull），怎么防？”*
   - **思路**：① 对外部 MCP Server 实行版本锁定与 Schema 哈希钉扎（Pinning），发现 `tools/list` 描述发生静默漂移立即告警并拒绝加载；② 隔离敏感工具的调用凭证，写操作必须走 Host 侧强制 HITL 确认与参数展示；③ 定期审计第三方 Server 来源，企业内部只允许通过统一 MCP Registry 接入。
3. **追问**：*“把现有自研工具迁移到 MCP，实际改动成本在哪？”*
   - **思路**：核心业务逻辑几乎零重写，主要成本在四处：把内部工具函数包装为符合 JSON Schema 的 `tools/call` 适配器；把原本隐式依赖进程内存的上下文/鉴权改为显式传参或 Header 透传；补齐超时、错误码归一化与可观测 Trace ID 透传；以及运维侧管理 Server 生命周期（`stdio` 僵尸进程回收或 `Streamable HTTP` 网关鉴权）。
