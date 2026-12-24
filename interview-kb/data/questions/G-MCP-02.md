---
id: G-MCP-02
tier1: general
project_id: null
module: 07-mcp-a2a
subtopic: Google A2A 协议核心机制与 MCP 协同分工
qtype: 技术对比题
difficulty: 进阶
source_type: 真实面经原题
source_refs:
  - note_id: XHS-012
    company: 阿里云
    role: Agent开发
    round: 一面
    original_phrasing: 为什么没有采用 a2a 协议？如何看待它提供的 agent 发现能力？
chains:
  - chain-tool-mcp-skill
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - A2A
  - MCP
  - Agent Card
  - Multi-Agent协议
  - 跨系统协同
title: Google A2A（Agent2Agent）协议的核心机制（Agent Card 与 Task 生命周期）是什么？它与 MCP 如何分工协同？
oral_script: |
  A2A（Agent2Agent）是由 Google 发起、现已捐献给 Linux 基金会旗下 Agentic AI Foundation 的开放通信协议，专门解决“不同框架、不同团队、甚至不同企业部署的独立 Agent 之间如何跨边界发现与协作”的问题。

  它的核心设计可以概括为“三件套”：第一是服务发现机制 **Agent Card**，每个远端 Agent 在标准路径 `/.well-known/agent-card.json` 暴露一份 JSON 能力名片，声明自己是谁、支持哪些技能（skills）、接受什么输入输出模态、支持哪些鉴权方式和流式推送能力，类似于 Agent 世界的 OpenAPI + 服务注册元数据；第二是面向长耗时任务的有状态 **Task 生命周期**，客户端通过 HTTP + JSON-RPC 提交任务，服务端按 `Submitted → Working/In Progress → Input Required → Completed / Failed / Canceled` 推进状态，并通过 SSE 流式推送进度事件或 Webhook 异步回调；第三是结构化交付物 **Artifact** 和多轮消息 **Message/Part**，支持文本、文件、结构化表单等多种模态，且无需暴露对端 Agent 的内部 Prompt、记忆或私有工具实现。

  面试里最关键的是讲清它和 MCP 的分工：两者完全不是竞争关系，而是**正交互补**。**MCP 是纵向的“Agent-to-Tool”协议**，像 USB-C 一样把单个 Agent 连接到数据库、API、代码仓库等确定性工具和资源；**A2A 是横向的“Agent-to-Agent”协议**，让具备自主规划和长任务能力的对等 Agent 之间互相委派任务。比如企业里的“主调度 Agent”通过 A2A 把“订单异常排查”委派给“运维诊断 Agent”，而“运维诊断 Agent”内部再通过 MCP 去查日志库和监控系统，最后把诊断报告作为 Artifact 经 A2A 返回。
---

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
