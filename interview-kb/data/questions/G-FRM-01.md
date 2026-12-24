---
id: G-FRM-01
tier1: general
project_id: null
module: 15-frameworks-products
subtopic: LangChain、LangGraph、Spring AI Alibaba Graph、自研编排与 Dify 选型
qtype: 技术对比题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-003
    company: 小红书
    role: Agent开发
    round: 二面
    original_phrasing: 为什么用OpenManus这个框架？
  - note_id: XHS-008
    company: 腾讯
    role: Agent开发
    round: 一面
    original_phrasing: 介绍项目架构。为什么组合使用 LangChain 和 LangGraph？技术选型依据是什么？
  - note_id: XHS-009
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: 你有没有用现成 Agent 框架，比如 LangGraph？
  - note_id: XHS-010
    company: 美团
    role: Agent开发
    round: 一面/二面/三面
    original_phrasing: 【二面】如果让你设计一个通用 Agent Runtime，兼容多个模型厂商，你会怎么抽象？
  - note_id: XHS-013
    company: 快手
    role: AI应用开发
    round: 一面
    original_phrasing: 能不能讲一下 langgraph 里核心的一些概念，简单介绍一下你对于 langgraph 的理解
  - note_id: XHS-017
    company: 百度
    role: Agent Harness
    round: 一面/二面/三面
    original_phrasing: Agent 怎么搭建？框架还是自研？为什么
  - note_id: XHS-024
    company: 小红书
    role: 日常研发偏后端（Coding Agent + 后端）
    round: 一面
    original_phrasing: 介绍一下 Coding Agent 项目，为什么要做这个平台？是从零开发的吗？项目有真实用户吗？为什么不直接使用 Dify 这类 Workflow 平台？
  - note_id: XHS-026
    company: 拼多多
    role: AI Agent研发
    round: 一面
    original_phrasing: 为什么用 LangGraph 不用 LangChain，LangGraph 和 AutoGen、CrewAI 的区别是什么
  - note_id: XHS-028
    company: 滴滴
    role: Agent开发
    round: 一面/二面
    original_phrasing: LangChain 和 LangGraph 的区别与使用
  - note_id: XHS-029
    company: 小米
    role: 全栈开发（Agent方向）
    round: 未知
    original_phrasing: 你了解哪些 Agent 开发框架？自研框架和开源框架的差异是什么？你怎么理解 Agent 中的 Harness？它和 Agent 框架有什么区别？
  - note_id: XHS-032
    company: 携程
    role: Agent开发
    round: 一面
    original_phrasing: LangChain 和 LangGraph 的差别、各自优势
  - note_id: XHS-041
    company: 理想汽车
    role: Agent开发
    round: 一面
    original_phrasing: 如何选择是用框架开发还是手搓代码
chains:
  - chain-java-agent-backend
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - LangGraph
  - Spring AI Alibaba Graph
  - Dify
  - 自研编排
  - 框架选型
title: LangChain、LangGraph、Spring AI Alibaba Graph 与自研编排如何选型？什么场景不该直接用 Dify 类低代码 Workflow 平台？
oral_script: |
  Agent 编排选型没有银弹，核心看**业务控制粒度、语言技术栈和工程演进周期**，千万别为了用框架而用框架，也别盲目造轮子。

  先厘清几个主流方案的本质差异：
  - **LangChain vs LangGraph**：早期 LangChain 主打线性链条（Chain / LCEL）和海量生态组件封装（Model/Loader/Tool），擅长把单步或无环 DAG 串起来，但面对需要**循环反思、动态条件回退、断点持久化和人工中断恢复**的复杂 Agent 时非常吃力；**LangGraph** 正是为此而生，它把 Agent 抽象为**带环的有状态图（`StateGraph`）**：通过 `TypedDict/Pydantic State` + `Reducer` 通道管理全局状态，每个 `Node` 是执行逻辑，`Conditional Edge` 决定下一步路由，并原生内置 `Checkpointer` 支持持久化、时间旅行和 Human-in-the-Loop 中断恢复。实际 Python 项目里常把 LangChain 当“底层模型/工具组件库”，用 LangGraph 当“顶层有状态编排引擎”。
  - **Spring AI Alibaba Graph vs LangGraph**：两者的核心编排哲学非常一致，都是**有状态循环图 `StateGraph` + 状态归约（Reducer）**——LangGraph 用 Python `TypedDict/Pydantic` 通道定义状态更新策略，而 **Spring AI Alibaba Graph** 用 `OverAllState` + `KeyStrategy` 定义字段覆盖或追加归约，并且天然融入 Java Spring Boot 生态：直接复用依赖注入（DI）、`ChatClient`、`@Tool` 注解、Spring Security / 事务 / Dubbo / Nacos 治理体系，同时内置了 `ReactAgent`、`SequentialAgent` 等开箱即用的多智能体范式。所以**Java 后端主力团队直接选 Spring AI Alibaba（+ Graph），Python AI 团队选 LangGraph**，跨语言硬套反而平添 RPC 胶水与运维成本。
  - **什么时候该自研编排（手搓 Agent Loop / Harness）？** 当你的核心竞争力就在编排层本身——比如做高定制 **Coding Agent、精细化 Prompt Cache 前缀控制、Git Worktree 双隔离验收、自定义读写并发屏障、极致低延迟/零黑盒调试**——开源重框架的过度抽象反而变成绊脚石（一升级就改 API、Trace 埋点插不进去、想精确控制每条历史消息的裁剪和缓存对齐非常别扭）。这时候只复用轻量模型 SDK（做多厂商 Provider 抽象），自己写几百行透明清晰的 Harness 状态机，反而更稳、更快、更好控。

  最后说**什么场景不该直接用 Dify 这类低代码 Workflow 平台**：Dify 非常适合**非核心业务快速出原型、运营/客服固定步骤胶水编排、可视化知识库问答**，1 天就能上线；但遇到以下四类场景就不该硬扛 Dify：第一，**高度动态自主的循环探索**（如 Coding Agent 按实时报错动态决定下一步，而不是静态画死流程图）；第二，**深度代码级工程治理需求**（Git 版本评审、CI/CD 单元测试、复杂并发锁/Worktree/容器沙箱调度、企业级精细 ACL 与微服务事务集成）；第三，**极致性能与成本精调**（精细控制 Prefix Cache、定制上下文压缩与流式协议）；第四，**核心产品壁垒业务**，长期受限于低代码黑盒 DSL 会导致维护和定制成本指数级攀升。
---

### 一、考察点

1. **框架本质穿透力**：不只是背名字，而是能准确说出 LangGraph（`StateGraph + Reducer + Checkpointer`）、Spring AI Alibaba Graph（`OverAllState + KeyStrategy + Spring Boot/@Tool`）的底层状态机模型。
2. **Java vs Python 技术栈决策**：针对 Java + Agent 岗位，能否结合企业现有微服务生态给出理性的技术选型依据。
3. **“框架 vs 自研 vs 低代码”工程边界感**：既能客观肯定 Dify/LangGraph 的提效价值，又能一针见血指出其在复杂 Harness、动态自治、测试与性能精细控制上的硬伤。

---

### 二、核心概念与动机

很多面试官追问“为什么自己写不直接用 LangGraph/Dify？”或者“为什么用 LangGraph 不用 LangChain？”，核心是在考察你是否理解 **控制权（Control）与开发效率（Velocity）的光谱**：
- **低代码画布（Dify / Coze / n8n）**：最高搭建效率，最低代码级控制力；
- **声明式多角色框架（CrewAI / AutoGen）**：通过角色扮演和对话群聊快速起多 Agent 原型，但控制流偏黑盒、线上确定性和成本难精确把控；
- **图状态机编排框架（LangGraph / Spring AI Alibaba Graph）**：把 Agent 建模为确定性图结构 + 受控循环 + 持久化 Checkpoint，在灵活性与可控性之间取得良好平衡；
- **自研轻量化 Harness + 统一 Model Adapter**：最高控制力（每一字节 Prompt、缓存对齐、并发控制、沙箱与观测全部透明），适合将 Agent 运行时本身作为核心产品的团队。

---

### 三、底层实现原理

#### 1. `StateGraph` 有状态循环编排统一模型（LangGraph & Spring AI Alibaba Graph 共性底层）

```mermaid
stateDiagram-v2
    [*] --> PlanOrModel: "初始化 State (OverAllState / TypedDict)"
    PlanOrModel --> RouteEdge: "LLM 推理输出并经 Reducer 合并进 State"

    state RouteEdge <<choice>>
    RouteEdge --> ToolNode: "含 tool_calls 且未超预算"
    RouteEdge --> HitlInterrupt: "命中高危动作 -> Checkpoint 持久化挂起"
    RouteEdge --> EndNode: "无 tool_calls -> 生成最终答案"

    HitlInterrupt --> ToolNode: "人工审批通过 -> 加载 Checkpoint 恢复"
    HitlInterrupt --> PlanOrModel: "人工驳回/修改意见 -> 重规划"

    ToolNode --> PlanOrModel: "工具结果经 Reducer 追加进 messages, 循环回边"
    EndNode --> [*]
```

#### 2. LangGraph 与 Spring AI Alibaba Graph 核心概念逐项映射

| 核心机制 | LangGraph (Python) | Spring AI Alibaba Graph (Java) | 工程作用 |
| :--- | :--- | :--- | :--- |
| **图定义** | `StateGraph(AgentState)` | `StateGraph(KeyStrategyFactory)` | 声明节点、边与条件循环拓扑 |
| **共享状态与归约（Reducer）** | `TypedDict / Pydantic` + `Annotated[list, add_messages]` | `OverAllState` + `KeyStrategy`（如 `AppendStrategy` / `ReplaceStrategy`） | 定义并发或多轮节点写回状态时是覆盖还是追加合并 |
| **模型与工具接入** | LangChain `ChatModel` + `@tool` | Spring AI `ChatClient` + `@Tool` + Spring DI Bean | 复用生态适配器与企业内部 Service Bean |
| **内置高阶范式** | Prebuilt `create_react_agent` / Supervisor | 内置 `ReactAgent`、`SequentialAgent`、`ParallelAgent` | 降低常见单/多 Agent 模式样板代码 |
| **中断与持久化** | `Checkpointer`（Memory/Postgres/SQLite）+ `interrupt()` | `CheckpointSaver` + `CompileConfig` 中断恢复配置 | 支撑长任务断点续跑与 Human-in-the-Loop |

#### 3. 兼容多模型厂商的通用 Agent Runtime 怎么抽象？（美团高频追问）
无论是自研还是二次封装，底层的 `ModelProvider` 抽象至少要隔离五件事：
1. **统一规范化消息 IR（Canonical Messages）**：屏蔽 OpenAI / Anthropic / Gemini / DeepSeek 在 `system` 位置、`tool_call_id`、多模态块和 `reasoning_content` 上的差异；
2. **统一流式事件协议**：把各家异构 SSE Chunk 归一化为 `ThinkingDelta`、`ToolCallDelta`、`ContentDelta`、`UsageEvent`、`FinishEvent`；
3. **统一 Tool Schema 编译器**：同一份工具定义可按目标厂商规则编译为 strict JSON Schema 或兼容子集；
4. **统一能力矩阵（Capability Registry）**：声明每个模型是否支持 Structured Outputs、Prompt Cache 显式标记、并行工具调用、最大上下文窗口及单价；
5. **统一容错与观测拦截器**：集中处理重试、超时、限流、降级切换与 OTel Span 埋点。

---

### 四、实例推演

#### 三个典型真实业务的选型决策树

1. **场景 A：市场/运营部 3 天内要上线一个“飞书知识库问答 + 固定日报生成机器人”**
   - **选型**：**Dify / Coze**。
   - **理由**：流程固定（触发 → 查知识库 → 调模板总结 → 推群），零复杂动态循环、无需代码沙箱，业务方甚至可以自己拖拉拽改 Prompt，投入产出比最高。
2. **场景 B：传统 Java 大厂交易/供应链团队（Spring Cloud + Dubbo + MySQL），要落地“多步骤智能客服理赔 + 人工审批恢复”**
   - **选型**：**Spring AI Alibaba（+ Graph）**。
   - **理由**：团队清一色 Java 栈，可直接 `@Tool` 注入现有订单/风控微服务 Bean、复用 Spring Security/Seata/Sentinel/OTel，用 `StateGraph` 管好理赔审批状态机与中断恢复，避免为了一个 Agent 硬养一套独立 Python 运维体系。
3. **场景 C：构建公司核心研发效能产品——高并发 Coding Agent（需 Git Worktree 双隔离、极致 Prompt Cache 对齐、自定义读写并发工具池、秒级循环熔断）**
   - **选型**：**轻量化自研 Harness + 统一 Model Adapter（复用底层原生 SDK）**。
   - **理由**：核心壁垒就在上下文工程、缓存命中率、工具沙箱与并发调度；套重框架反而每处都要绕过框架内部封装做魔改，不如手写清晰可控的 500～1000 行核心编排状态机，可测试性、可观测性与升级自由度拉满。

---

### 五、方案对比

| 维度 | LangChain | LangGraph | Spring AI Alibaba Graph | 自研编排（Harness） | Dify 等低代码平台 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **定位** | LLM 组件与线性链工具箱 | Python 有状态循环图编排 | Java/Spring 生态有状态图编排 | 极致可控定制运行时 | 可视化低代码工作流平台 |
| **动态循环与长状态** | 弱 | **强**（原生图循环+Checkpoint） | **强**（原生 `StateGraph`） | **极强**（完全自主定制） | 弱（偏静态 DAG，复杂循环难维护） |
| **Prompt Cache / 上下文微调** | 中 | 中（需注意封装开销） | 中 | **极强**（字节级透明控制） | 极弱（黑盒拼接） |
| **工程研发规范（Git/CI/单测）** | 强 | 强 | **极强**（无缝融入 Java 企业工程） | **极强** | 弱（DSL JSON Diff 难 Review、难写单测） |
| **接入企业存量微服务** | 中（Python 胶水） | 中（Python 胶水） | **极强**（原生 Spring DI/RPC） | 取决于语言栈 | 弱（只能走 HTTP 节点外调，难控复杂事务与精细 ACL） |
| **上手速度** | 快 | 中 | 中（Java 开发者极快） | 慢（需自行打磨基建） | **极快**（小时级出原型） |

---

### 六、工程实现

#### Java (Spring AI Alibaba Graph 思路)：`StateGraph` + `OverAllState` + `KeyStrategy` 编排示意

```java
// Spring AI Alibaba Graph 风格：显式声明状态归约策略与有环编排图
KeyStrategyFactory stateFactory = () -> {
    Map<String, KeyStrategy> strategies = new HashMap<>();
    strategies.put("messages", new AppendStrategy());   // 对话/工具轨迹按追加归约
    strategies.put("retry_count", new ReplaceStrategy()); // 计数器按覆盖归约
    strategies.put("plan_approved", new ReplaceStrategy());
    return strategies;
};

StateGraph graph = new StateGraph("order-agent-graph", stateFactory)
        .addNode("agent", node_async(state -> {
            // 直接复用 Spring Boot 注入的 ChatClient 与 @Tool Bean
            var reply = chatClient.prompt()
                    .messages(state.value("messages", List.of()))
                    .tools(orderQueryTools)
                    .call()
                    .chatResponse();
            return Map.of("messages", List.of(reply));
        }))
        .addNode("execute_tools", node_async(toolDispatcher::executePendingTools))
        .addEdge(StateGraph.START, "agent")
        // 条件路由边：决定继续调工具循环，还是收敛结束
        .addConditionalEdges(
                "agent",
                edge_async(state -> hasPendingToolCalls(state) ? "call_tool" : "finish"),
                Map.of("call_tool", "execute_tools", "finish", StateGraph.END)
        )
        .addEdge("execute_tools", "agent"); // 形成受控 ReAct 环路

CompiledGraph app = graph.compile(CompileConfig.builder()
        .saver(checkpointSaver) // 持久化 Checkpoint，支持中断恢复与 HITL
        .build());
```

---

### 七、易混淆点

1. **误区：把“Agent 框架”和“Agent Harness”混为一谈。**
   - **纠正**：框架（LangGraph / Spring AI）提供的是通用编程抽象与图编排原语；**Harness** 是面向真实生产场景搭建的**确定性控制外壳与执行环境**（包括上下文预算与缓存治理、工具读写并发锁、沙箱隔离、死循环 Watchdog、断点恢复与评测回归门控）。哪怕用了 LangGraph，没有扎实的 Harness 护栏依然无法稳定上线。
2. **误区：选了自研就意味着连 HTTP 客户端、模型协议、向量库客户端都要从零写。**
   - **纠正**：真正高明的“自研编排”是**编排控制流与 Harness 自研（透明可控、核心代码精简），底层原子能力直接复用成熟 SDK**（如官方 OpenAI/Anthropic SDK、Spring AI `ChatClient`、OTel SDK、标准 MCP SDK），避免重复造低价值轮子。

---

### 八、高频连续追问

1. **追问**：*“AutoGen、CrewAI 和 LangGraph 之间具体有什么本质区别？为什么现在大厂生产项目用 LangGraph 或自研的居多？”*
   - **思路**：AutoGen 偏向“多 Agent 自由对话协商（Conversational Multi-Agent）”，CrewAI 偏向“按人类角色/任务模板声明式协作（Role-based）”，两者快速做 Demo 很有表现力，但生产环境最怕不可控——角色自由聊天容易跑偏、Token 成本不可预测、难做细粒度状态持久化与异常回退；而 **LangGraph / Spring AI Alibaba Graph / 自研状态机**把确定性工程流与 LLM 自主决策边界划得极清，更符合大厂对稳定性、成本和可观测性的硬要求。
2. **追问**：*“如果团队前期用 Dify 跑通了业务验证，后来流量大了、需求复杂了想迁移出来，怎么平滑演进？”*
   - **思路**：不要一次性大爆炸重写，采用**绞杀者模式（Strangler Fig）**：先用离线评测集把 Dify 现有核心用例和基线效果固化下来；再把最容易遇到瓶颈的复杂节点（多库检索、鉴权、事务写操作）抽成独立微服务接口给 Dify 调；最后用 Spring AI / LangGraph / 自研编排接管顶层主循环，走灰度切流验证指标无退化后下线低代码编排。
