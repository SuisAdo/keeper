# 07. MCP 与 Agent 通信协议

## G-MCP-01. MCP 是什么？核心架构、Tools/Resources/Prompts、Streamable HTTP 传输与动态工具发现流程是什么？它和 Function Calling、传统 API、CLI 如何取舍？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`进阶` | **独立面经频次**：`15` 篇（字节跳动, 小米（miclaw）, 小红书, 快手, 百度, 联想, 腾讯, 腾讯（IEG）, 虾皮（Shopee）, 蚂蚁国际, 通义千问（阿里）, 阿里巴巴（淘天）, 高德（阿里））

### 1～2 分钟面试口播

> MCP（Model Context Protocol）本质上是 AI 应用连接外部数据源和工具的标准化通信协议，常被类比为 Agent 世界的“USB-C 接口”，它要解决的是过去 M 个 Agent 应用对接 N 个外部系统带来的 M×N 重复适配问题。

它的架构分三层，底层统一走 JSON-RPC 2.0：Host 是用户直接交互的宿主应用（比如 IDE 或 Agent 进程），Host 内部维护多个 MCP Client，每个 Client 以 1:1 有状态会话连接一个 MCP Server。Server 对外暴露三类原语，控制权截然不同：Tools 是模型自主决定何时调用的可执行动作；Resources 是由宿主应用或用户按 URI 选择注入上下文的只读数据源；Prompts 是用户显式触发的标准化提示词模板。传输层主要有两种：本地子进程通信用 `stdio`，零网络开销、天然跟随宿主生命周期；远程服务已从旧版 HTTP+SSE 演进为统一的 Streamable HTTP，通过单一 `/mcp` 端点按需返回普通 JSON 或请求级 SSE 流，更利于无状态水平扩展和网关穿透。

完整调用链路分四步：先做 `initialize` 能力协商；再通过 `tools/list` 动态拉取工具清单与 JSON Schema 并注入模型上下文；当模型通过 Function Calling 吐出工具名和参数后，由 Host 里的 MCP Client 封装成 `tools/call` 发给对应 Server；最后把执行结果包成 tool_result 喂回模型继续推理。

至于选型取舍：Function Calling 是“模型侧的决策协议”，MCP 是“工具侧的执行与集成协议”，两者是上下游协同关系而非替代关系；对比传统 REST API，MCP 多了标准化的自描述发现与会话治理；对比 CLI，Coding Agent 在本地开发机上优先用 CLI，因为零常驻进程、支持管道组合且模型天生熟悉 Shell，而跨平台鉴权、强类型 Schema 校验、细粒度沙箱审计和企业远程服务集成时，MCP 优势明显。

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

---

## G-MCP-02. Google A2A（Agent2Agent）协议的核心机制（Agent Card 与 Task 生命周期）是什么？它与 MCP 如何分工协同？

- **来源类型**：`真实面经原题` | **题型**：`技术对比题` | **难度**：`进阶` | **独立面经频次**：`1` 篇（阿里云）

### 1～2 分钟面试口播

> A2A（Agent2Agent）是由 Google 发起、现已捐献给 Linux 基金会旗下 Agentic AI Foundation 的开放通信协议，专门解决“不同框架、不同团队、甚至不同企业部署的独立 Agent 之间如何跨边界发现与协作”的问题。

它的核心设计可以概括为“三件套”：第一是服务发现机制 **Agent Card**，每个远端 Agent 在标准路径 `/.well-known/agent-card.json` 暴露一份 JSON 能力名片，声明自己是谁、支持哪些技能（skills）、接受什么输入输出模态、支持哪些鉴权方式和流式推送能力，类似于 Agent 世界的 OpenAPI + 服务注册元数据；第二是面向长耗时任务的有状态 **Task 生命周期**，客户端通过 HTTP + JSON-RPC 提交任务，服务端按 `Submitted → Working/In Progress → Input Required → Completed / Failed / Canceled` 推进状态，并通过 SSE 流式推送进度事件或 Webhook 异步回调；第三是结构化交付物 **Artifact** 和多轮消息 **Message/Part**，支持文本、文件、结构化表单等多种模态，且无需暴露对端 Agent 的内部 Prompt、记忆或私有工具实现。

面试里最关键的是讲清它和 MCP 的分工：两者完全不是竞争关系，而是**正交互补**。**MCP 是纵向的“Agent-to-Tool”协议**，像 USB-C 一样把单个 Agent 连接到数据库、API、代码仓库等确定性工具和资源；**A2A 是横向的“Agent-to-Agent”协议**，让具备自主规划和长任务能力的对等 Agent 之间互相委派任务。比如企业里的“主调度 Agent”通过 A2A 把“订单异常排查”委派给“运维诊断 Agent”，而“运维诊断 Agent”内部再通过 MCP 去查日志库和监控系统，最后把诊断报告作为 Artifact 经 A2A 返回。

### 一、考察点

1. **前沿协议视野**：是否了解 2025–2026 年主流 Agent 互操作协议生态（MCP 与 A2A 的定位边界），而非停留在单一框架内部调用。
2. **协议设计拆解**：能否讲清楚 Agent Card 发现机制、Task 异步长任务状态机、流式 SSE / Push Notification 与 Artifact 交付模型。
3. **架构分层思维**：在实际企业多 Agent 平台里，何时该用进程内编排、何时用 MCP、何时引入 A2A。

---

### 二、核心概念与动机

随着企业内部不同部门各自用不同技术栈构建专业 Agent（例如研发部用 Python/LangGraph 做了“故障排查 Agent”，财务部用 Java/Spring AI 做了“报销审批 Agent”，客服部用自研框架做了“工单分诊 Agent”），跨团队协作面临三个难题：

1. **黑盒自治性**：一个专业 Agent 内部有自己的多轮规划、私有知识库、专属 Prompt 与合规审批流，不能也不愿把内部工具全部裸露给外部（否则违背最小权限与封装原则）。
2. **长耗时与多轮澄清**：传统同步 RPC 或单次 Tool Call 默认几秒内返回，但把“做一份竞品尽调报告”或“排障并提交修复方案”委派给另一个 Agent，可能需要运行几分钟，中途还可能反问调用方补充信息（`Input Required`）。
3. **异构框架互操作**：A2A 以标准 HTTP + JSON-RPC 2.0 + SSE 为底座，让客户端 Agent（Client Agent）与远端自治 Agent（Remote Agent）在不共享代码库、不共享内存、不共享框架的前提下完成任务委派。

---

### 三、底层实现原理

#### 1. 纵向 MCP 与横向 A2A 协同架构

```mermaid
flowchart LR
    U["用户 / 前端门户"] --> C["总控 Client Agent"]
    C -- "A2A: GET /.well-known/agent-card.json" --> R1["运维诊断 Agent (Python)"]
    C -- "A2A: JSON-RPC tasks/sendSubscribe + SSE" --> R2["代码修复 Agent (Java/Spring AI)"]

    subgraph VerticalMCP["纵向能力接入 (MCP: Agent-to-Tool)"]
      R1 -- "MCP (Streamable HTTP)" --> M1["日志监控 MCP Server"]
      R1 -- "MCP (Streamable HTTP)" --> M2["CMDB 资产 MCP Server"]
      R2 -- "MCP (stdio)" --> M3["Git / CI MCP Server"]
    end
```

#### 2. A2A 有状态 `Task` 生命周期状态机

```mermaid
stateDiagram-v2
    [*] --> Submitted: "tasks/send 或 sendSubscribe"
    Submitted --> Working: "Remote Agent 开始执行"
    Working --> InputRequired: "信息不足/需人工审批"
    InputRequired --> Working: "Client 补充 Message"
    Working --> Completed: "产出最终 Artifact"
    Working --> Failed: "执行出错/超时"
    Working --> Canceled: "Client 调用 tasks/cancel"
    InputRequired --> Canceled: "用户主动取消"
    Completed --> [*]
    Failed --> [*]
    Canceled --> [*]
```

- **Agent Card（`/.well-known/agent-card.json`）**：公开或受鉴权保护的能力描述文档，包含 `name`、`url`、`version`、`capabilities`（是否支持 `streaming` / `pushNotifications`）、`authentication`（OAuth2 / API Key / mTLS）与 `skills[]`。
- **Task / Message / Artifact 三层数据模型**：
  - `Task`：带唯一 `id` 与 `contextId` 的有状态作业实体，可跨多轮交互持续追踪；
  - `Message`：对话交互轮次，内部由多模态 `Part`（`TextPart`、`FilePart`、`DataPart`）组成；
  - `Artifact`：Remote Agent 产出的结构化交付物（如诊断报告 JSON、补丁文件、图表），与过程性状态通知清晰分离。

---

### 四、实例推演

以“跨部门线上客诉处理”为例：

1. **能力发现**：客服编排平台的 `Orchestrator Agent` 定期拉取内部网关登记的 `/.well-known/agent-card.json`，发现 `OrderAuditAgent` 具备 `refund_eligibility_check` 技能且支持 `streaming: true`。
2. **发起长任务**：收到用户投诉“扣款两次且发货延迟”后，`Orchestrator Agent` 通过 A2A 发起 `tasks/sendSubscribe`（携带 `taskId` 与订单号），建立 SSE 订阅。
3. **对端自主执行（MCP）**：`OrderAuditAgent` 状态切为 `Working`，内部自主调用自己的支付对账 MCP Server 和物流查询 MCP Server（调用方完全不可见内部凭证和 SQL 细节），期间通过 SSE 回推状态摘要。
4. **中途反问（Input Required）**：对账发现存在两笔同名交易，`OrderAuditAgent` 返回 `state: input-required` 并附带需确认的交易后四位；`Orchestrator Agent` 向用户确认后，沿同一 `taskId` 补发 `Message` 恢复执行。
5. **交付结果（Artifact）**：`OrderAuditAgent` 状态变为 `Completed`，返回包含核销依据与建议赔付额度的 `DataPart` Artifact，供上层流程继续推进。

---

### 五、方案对比

| 对比维度 | MCP（Model Context Protocol） | A2A（Agent2Agent Protocol） | 框架内多 Agent（如 LangGraph / AutoGen） |
| :--- | :--- | :--- | :--- |
| **交互方向** | **纵向**：Agent ↔ 工具 / 数据源 / 提示词模板 | **横向**：对等自治 Agent ↔ 自治 Agent | **进程内**：同一编排图内的节点 / 子代理 |
| **被调方特征** | 确定性函数或数据源，通常无自主长链路规划 | 黑盒自治智能体，拥有独立 LLM、记忆与规划循环 | 共享宿主进程与状态对象（StateGraph） |
| **封装边界** | 暴露细粒度 Tool Schema 与参数 | 只暴露高层次 Skill 与 Artifact，隐藏内部 Prompt/工具 | 共享内部上下文与代码依赖，强耦合 |
| **任务时长与交互** | 偏向单次请求-响应（支持进度通知） | 原生面向长耗时任务、多轮 `Input Required` 与异步推送 | 依赖框架 Checkpoint 机制实现中断恢复 |
| **典型适用场景** | 给 Agent 挂载数据库、文件系统、GitHub、外部 API | 跨部门/跨公司/跨技术栈的分布式 Agent 协同 | 单一业务团队内部紧密协作的多步骤工作流 |

---

### 六、工程实现

#### 1. `/.well-known/agent-card.json` 标准名片示例

```json
{
  "name": "SRE-Incident-Diagnostician",
  "description": "负责线上服务异常定位、日志聚合与根因分析报告生成",
  "url": "https://sre-agent.internal/a2a",
  "version": "1.2.0",
  "capabilities": {
    "streaming": true,
    "pushNotifications": true
  },
  "defaultInputModes": ["text/plain", "application/json"],
  "defaultOutputModes": ["text/plain", "application/json"],
  "securitySchemes": {
    "oauth2": {
      "type": "oauth2",
      "flows": { "clientCredentials": { "tokenUrl": "https://auth.internal/oauth/token", "scopes": { "sre:diagnose": "允许发起故障诊断任务" } } }
    }
  },
  "skills": [
    {
      "id": "root-cause-analysis",
      "name": "线上故障根因诊断",
      "description": "根据服务名与时间窗口分析 5xx 飙升原因，输出结构化 RCA 报告",
      "tags": ["sre", "observability", "rca"]
    }
  ]
}
```

#### 2. Java (Spring WebFlux) A2A 客户端任务委派与流式消费骨架

```java
public class A2aClient {
    private final WebClient webClient;

    public A2aClient(WebClient webClient) {
        this.webClient = webClient;
    }

    // 1. 发现远端 Agent 能力名片
    public Mono<AgentCard> fetchAgentCard(String baseUrl) {
        return webClient.get()
                .uri(baseUrl + "/.well-known/agent-card.json")
                .retrieve()
                .bodyToMono(AgentCard.class);
    }

    // 2. 发起可订阅任务，流式接收状态推进与 Artifact
    public Flux<A2aTaskEvent> sendTaskSubscribe(String endpoint, String taskId, String userText) {
        Map<String, Object> rpcBody = Map.of(
                "jsonrpc", "2.0",
                "id", taskId,
                "method", "tasks/sendSubscribe",
                "params", Map.of(
                        "id", taskId,
                        "message", Map.of(
                                "role", "user",
                                "parts", List.of(Map.of("type", "text", "text", userText))
                        )
                )
        );
        return webClient.post()
                .uri(endpoint)
                .contentType(MediaType.APPLICATION_JSON)
                .accept(MediaType.TEXT_EVENT_STREAM)
                .bodyValue(rpcBody)
                .retrieve()
                .bodyToFlux(A2aTaskEvent.class);
    }
}
```

---

### 七、易混淆点

1. **误区：把另一个 Agent 包装成一个 MCP Tool 不就行了吗，为什么还需要 A2A？**
   - **纠正**：简单同步子代理确实可以套一层 MCP Tool；但一旦涉及**长耗时异步执行、任务状态查询/取消、执行中途反问调用方补充信息（`Input Required`）、多模态 Artifact 产出、跨组织能力发现与身份委派**，强行塞进单次同步 `tools/call` 会导致超时挂死、状态丢失和上下文黑盒耦合。A2A 正是把这些多轮长任务协作契约标准化。
2. **误区：有了 A2A 之后，系统内部所有子 Agent 都要走 HTTP A2A 通信。**
   - **纠正**：过早分布式化是工程大忌。同一服务内部紧密配合的 Planner / Coder / Reviewer 节点，走进程内函数调用或共享状态机延迟最低、调试最容易；只有当存在**跨团队边界、跨语言/框架、跨安全域或独立扩缩容**诉求时，才值得引入 A2A 协议边界。

---

### 八、高频连续追问

1. **追问**：*“A2A 场景下，如果远端 Agent 调用链出现 A → B → C → A 的循环委派，或者某个远端 Agent 持续烧 Token 不收敛，怎么防？”*
   - **思路**：在 A2A 请求头/元数据中强制透传 `trace_id`、`hop_count`（最大跳数，如 ≤ 4）、`visited_agents[]`（环路检测）以及剩余时间/成本预算（`deadline_ms`、`max_cost_budget`）；任何一跳超出预算或检测到自身已在 `visited_agents` 中，直接拒绝委派并快速返回失败状态。
2. **追问**：*“跨企业或跨部门通过 A2A 协作时，身份认证怎么防止‘越权代理（Confused Deputy）’？”*
   - **思路**：不能只做 Agent 服务账号之间的静态 API Key 认证（否则低权限用户可能借高权限 Agent 越权查数据），应采用 OAuth 2.0 Token Exchange（RFC 8693）或窄作用域（Scoped）短期令牌，将终端用户的最小权限声明带入下游 Agent，由下游 Agent 在访问自身 MCP 资源前重新校验用户级 ACL。

---
