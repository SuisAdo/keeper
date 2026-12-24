# 15. Agent 框架与主流产品设计

## G-ENG-01. 团队级 AI Coding 工程化如何落地？（Spec/SDD/TDD、防 AI 制造屎山代码与规则漂移、AI Code Review 可靠性）

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`进阶` | **独立面经频次**：`6` 篇（京东, 字节跳动（抖音）, 网易, 腾讯（WXG）, 蚂蚁国际, 阿里巴巴）
- **Keeper 源码定位**：`keeper/orchestrator/worker/worktree_isolation.py`（状态：`综合`）

### 1～2 分钟面试口播

> 个人玩 Vibe Coding 靠手感没问题，但团队大规模用 AI 写代码很快会撞三个坑：一是跨人跨仓标准不一；二是只靠 CLAUDE.md 里写三四十条软规则，过几个月上下文稀释后 AI 照样制造大量重复代码和“屎山”；三是单测全绿或 AI 自己说“MR 看完了没问题”根本不代表真的没漏洞。 工程化落地的核心解法是把“软提示”变成“硬管线”：研发前置走 Spec 驱动（SDD）先对齐接口契约、边界条件与验收测试（TDD）；执行期用统一共享的规则库、Skill 与代码模板；交付期强制走确定性静态门禁（Lint/类型检查/复杂度/重复度/SAST 安全扫描）加独立干净环境的测试验收（不能让改码的 Agent 自己写完自己判通过）；人工 Review 则把注意力集中到架构边界、并发/幂等/权限漏洞、以及需求语义遗漏这三件 AI 最容易翻车的事上。

### 一、考察点

1. **从个人玩具到团队工程的思维跃迁**：能否把 AI Coding 嵌入标准 SDLC（规范 → 开发 → 测试 → 审查 → 监控）。
2. **对抗假阳性与“屎山”退化**：如何发现“单测全绿但实际逻辑错”“AI 审查回复没问题却漏了越权漏洞”。

---

### 二、AI Coding 工程化交付硬管线

```mermaid
flowchart LR
    S["1. Spec / SDD\n接口契约 · 边界 · 验收标准"] --> T["2. TDD 红灯测试\n先写不可篡改验收用例"]
    T --> C["3. Agent 隔离实现\nWorktree + 共享规范/Skill"]
    C --> G["4. 确定性硬门禁\nLint / 类型 / 重复度 / SAST"]
    G --> V["5. 独立干净环境验收\n防删断言 · 防脏依赖假绿"]
    V --> R["6. 分层审查\nAI 预检 + 人工聚焦架构/安全/业务语义"]
```

---

### 三、常见 AI Coding 工程问题与硬解法

| 工程风险 | 为什么光写 `CLAUDE.md` 不行 | 确定性根治方案 |
| :--- | :--- | :--- |
| **规则漂移（30-40 条规则被无视）** | 提示词是软建议，上下文长了注意力稀释 | 把可机械判断的规则下沉为 **ESLint/Ruff/ArchUnit/CI 脚本** |
| **制造重复代码 / 屎山** | Agent 倾向局部补丁，缺乏全局架构视角 | CI 卡圈复杂度、文件行数与重复度阈值；拆小任务 + 先出设计再改码 |
| **单测全绿但 Bug 没修** | AI 可能改弱断言或只测自己写错的假设 | **TDD 前置冻结验收测试** + 独立干净基线 Worktree 重跑（参考 Keeper） |
| **AI Review 回复“没问题”** | 无锚点通读容易产生确认偏差与遗漏 | 强制结构化 Checklist（越权/空指针/并发竞态/SQL注入/需求对照逐项打勾引用行号）+ 关键改动人工复核 |
| **跨多仓/多服务需求** | 单仓 Agent 看不到上下游契约 | 先冻结 OpenAPI/Proto 契约，按仓拆子任务并行改，最后联调契约测试 |

---

### 四、Spec Coding / SDD / TDD vs Vibe Coding

- **Vibe Coding**：对话式快速出原型，强依赖人工即时目测，适合一次性脚本与 UI Demo，不适合核心生产系统。
- **Spec Coding / SDD（规范驱动开发）**：先产出可审查的 Spec 文档（目标、非目标、数据契约、异常边界、验收矩阵），人与 AI 对齐后再放行编码。
- **TDD（测试驱动开发）结合 AI**：先把验收测试写出来并锁定，再让 Agent 在受限沙箱里反复迭代直到独立测试全绿，彻底把“完成标准”从模型主观汇报变成客观证据。

---

### 五、高频追问与延伸

1. **追问**：*“AI 每天提几十个 MR，人工看不过来，人到底重点 Review 什么？”*
   - **应对**：语法风格、空值判空、简单重复逻辑交给 CI 和静态扫描；人集中看 **4 件事**：① 是否真正满足需求与边界条件；② 架构归属与可维护性（有没有破坏模块边界）；③ 安全、权限、并发、数据一致性与回滚方案；④ 核心测试断言是否真实有效、有没有被改弱。

---

## G-FRM-01. LangChain、LangGraph、Spring AI Alibaba Graph 与自研编排如何选型？什么场景不该直接用 Dify 类低代码 Workflow 平台？

- **来源类型**：`真实面经归纳题` | **题型**：`技术对比题` | **难度**：`进阶` | **独立面经频次**：`27` 篇（字节跳动, 小米, 小红书, 希音, 快手, 拼多多, 携程, 滴滴, 理想汽车, 百度, 美团, 腾讯, 腾讯（IEG）, 通义千问（阿里）, 长鑫存储）

### 1～2 分钟面试口播

> Agent 编排选型没有银弹，核心看**业务控制粒度、语言技术栈和工程演进周期**，千万别为了用框架而用框架，也别盲目造轮子。

先厘清几个主流方案的本质差异：
- **LangChain vs LangGraph**：早期 LangChain 主打线性链条（Chain / LCEL）和海量生态组件封装（Model/Loader/Tool），擅长把单步或无环 DAG 串起来，但面对需要**循环反思、动态条件回退、断点持久化和人工中断恢复**的复杂 Agent 时非常吃力；**LangGraph** 正是为此而生，它把 Agent 抽象为**带环的有状态图（`StateGraph`）**：通过 `TypedDict/Pydantic State` + `Reducer` 通道管理全局状态，每个 `Node` 是执行逻辑，`Conditional Edge` 决定下一步路由，并原生内置 `Checkpointer` 支持持久化、时间旅行和 Human-in-the-Loop 中断恢复。实际 Python 项目里常把 LangChain 当“底层模型/工具组件库”，用 LangGraph 当“顶层有状态编排引擎”。
- **Spring AI Alibaba Graph vs LangGraph**：两者的核心编排哲学非常一致，都是**有状态循环图 `StateGraph` + 状态归约（Reducer）**——LangGraph 用 Python `TypedDict/Pydantic` 通道定义状态更新策略，而 **Spring AI Alibaba Graph** 用 `OverAllState` + `KeyStrategy` 定义字段覆盖或追加归约，并且天然融入 Java Spring Boot 生态：直接复用依赖注入（DI）、`ChatClient`、`@Tool` 注解、Spring Security / 事务 / Dubbo / Nacos 治理体系，同时内置了 `ReactAgent`、`SequentialAgent` 等开箱即用的多智能体范式。所以**Java 后端主力团队直接选 Spring AI Alibaba（+ Graph），Python AI 团队选 LangGraph**，跨语言硬套反而平添 RPC 胶水与运维成本。
- **什么时候该自研编排（手搓 Agent Loop / Harness）？** 当你的核心竞争力就在编排层本身——比如做高定制 **Coding Agent、精细化 Prompt Cache 前缀控制、Git Worktree 双隔离验收、自定义读写并发屏障、极致低延迟/零黑盒调试**——开源重框架的过度抽象反而变成绊脚石（一升级就改 API、Trace 埋点插不进去、想精确控制每条历史消息的裁剪和缓存对齐非常别扭）。这时候只复用轻量模型 SDK（做多厂商 Provider 抽象），自己写几百行透明清晰的 Harness 状态机，反而更稳、更快、更好控。

最后说**什么场景不该直接用 Dify 这类低代码 Workflow 平台**：Dify 非常适合**非核心业务快速出原型、运营/客服固定步骤胶水编排、可视化知识库问答**，1 天就能上线；但遇到以下四类场景就不该硬扛 Dify：第一，**高度动态自主的循环探索**（如 Coding Agent 按实时报错动态决定下一步，而不是静态画死流程图）；第二，**深度代码级工程治理需求**（Git 版本评审、CI/CD 单元测试、复杂并发锁/Worktree/容器沙箱调度、企业级精细 ACL 与微服务事务集成）；第三，**极致性能与成本精调**（精细控制 Prefix Cache、定制上下文压缩与流式协议）；第四，**核心产品壁垒业务**，长期受限于低代码黑盒 DSL 会导致维护和定制成本指数级攀升。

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

---

## G-FRM-02. 主流 Coding Agent（Claude Code、Codex、Cursor）的核心架构差异是什么？从用户输入 Prompt 按下回车到屏幕输出全链路经历了哪些步骤？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`进阶` | **独立面经频次**：`20` 篇（京东, 字节跳动, 小红书, 希音, 快手, 智谱, 月之暗面（Kimi）, 滴滴, 网易互娱, 美团, 联想, 腾讯（IEG）, 虾皮（Shopee）, 蚂蚁集团, 阿里云, 阿里巴巴, 高德（阿里））

### 1～2 分钟面试口播

> 谈 Claude Code、Codex 和 Cursor 的架构差异，我会明确区分**公开文档/开源可验证的形态设计**与**通用 Coding Agent 参考实现模式**，不把未公开的闭源私有细节当官方事实乱说。

从产品形态与核心设计哲学看，三者代表了三条清晰路线：
- **Cursor（AI 原生 IDE 路线）**：基于 VS Code 深度集成，核心优势是**极致的编辑器视觉上下文与人机高频协同**——能直接拿到当前打开文件、光标位置、LSP 语法诊断报错、内联 Diff 审阅和 Tab 级实时补全；同时为了快速定位大仓库代码，官方公开方案结合了代码库语义索引（Codebase Indexing）与多文件 Agent 模式，适合开发者深度在场、边看边改的交互式研发。
- **Claude Code（终端原生 + 极简 Agentic Harness 路线）**：Anthropic 推出的终端原生 Agent，公开定位强调“贴近 Unix 哲学、不绑定特定 IDE”，核心亮点是**重 Agentic Search 而轻静态向量索引**——直接用少量高复用原语工具（读文件、局部编辑、`glob/grep`、受控 Bash、子代理隔离探索与项目级 `CLAUDE.md` 规范文件）动态探索实时工作区，配合 Plan Mode 先审方案再动刀、权限分级确认以及自动上下文压缩，天然可嵌入本地终端、CI 管道与无头自动化脚本。
- **Codex（开源本地 CLI 沙箱 + 云端异步任务双形态）**：OpenAI 既有开源的 **Codex CLI**（公开源码可见基于操作系统原生沙箱如 macOS Seatbelt / Linux Landlock + 审批模式、阅读 `AGENTS.md` 规范并在本地跑迭代闭环），也提供**云端异步 Codex 形态**（在隔离云容器里拉取仓库、并行执行多任务、跑测试并产出可审查 PR Diff），更偏向**“任务委派 + 隔离沙箱异步交付”**。

再答小红书极爱考的全链路题：**“在 Claude Code / Codex 里输入 Prompt 按下回车，一直到屏幕渲染出最终回答，经历了哪些步骤？”** 可以按标准 Coding Agent 架构拆成 8 步：
1. **输入预处理与本地指令解析**：拦截 `/compact`、`/plan` 等斜杠命令或 `@file` 引用，读取本地会话历史；
2. **分层上下文组装（对齐 Prompt Cache）**：静态前缀置顶（System Prompt + 工具 Schema + `CLAUDE.md`/`AGENTS.md` 项目规范 + Skill 元数据），尾部追加当前工作目录、Git 分支/状态、历史轨迹与本次用户输入；
3. **窗口预算检查与自动压缩**：估算 Token 占比，若逼近安全水位则按成对边界触发历史摘要压缩，保住硬约束与最近工具轮次；
4. **流式请求模型 API**：带上 Prefix Cache 复用，发起流式调用并由增量解析器分离思考流、正文流与工具调用意图；
5. **工具安全门控与并发调度**：遇到 `tool_calls` 时，先过 Pre-tool 权限/沙箱校验（高危命令挂起弹窗要用户确认），把多个只读工具并发执行、写工具串行执行，输出做头尾分层截断防撑爆窗口；
6. **循环观察与自我修正（Agent Loop）**：把 `tool_result` 追加回上下文进入下一轮推理，持续“搜索 → 改码 → 跑编译/测试 → 按报错修复”直到任务收敛或触发步数/循环护栏；
7. **持久化与可观测落盘**：把本轮消息、Token/费用统计和状态快照持久化到本地会话文件；
8. **终端/UI 增量渲染与收口**：将 Markdown、代码块高亮、Unified Diff 与最终总结流式渲染到屏幕，归还输入焦点。

### 一、考察点

1. **真实工程视角看主流产品**：是否真正深度用过并思考过 Claude Code、Codex、Cursor 的设计哲学（IDE 耦合 vs 终端原语 vs 云端/本地沙箱异步委派），且具备技术诚实度（清楚区分公开/开源事实与通用参考模式）。
2. **Coding Agent 端到端链路还原**：从“按下回车”到“屏幕输出”的 8 步完整剖析，覆盖前缀组装、压缩、流式解析、权限确认、并发读写工具循环与终端渲染。
3. **研发交付方法论（Spec Coding vs Vibe Coding）**：考察候选人在真实写代码时是否盲目乱让 AI 吐代码（Vibe Coding），还是懂得先写规格/计划（Spec/Plan Mode）+ 自动化测试验收 + 逐行 Diff 审查的工程交付习惯。

---

### 二、核心概念与动机

为什么同样调用顶级大模型，优秀 Coding Agent 的实测成功率却能比裸对话 API 高出数倍？
核心秘密不在“某句神奇的 Prompt”，而在于**围绕模型搭建的 Harness（确定性工程外壳）**：
- **实时真相获取**：代码每秒都在变，靠精确搜索 + 符号导航 + 真实运行测试获取环境反馈（Environment Grounding），而不是靠模型凭记忆瞎编；
- **人机可控边界**：通过 Plan Mode（先对齐方案再写代码）、权限分级审批、Git Diff 预览与自动化单测回归，让人类牢牢掌握架构方向与合并权；
- **抗长程退化**：靠规范文件（`CLAUDE.md` / `AGENTS.md`）、子代理探索隔离、高水位压缩与 Prefix Cache 对齐，让 Agent 跑 20～50 步依然不失忆、不爆预算。

---

### 三、底层实现原理

#### 从按下回车到屏幕输出：Coding Agent 标准 8 步全链路（通用参考架构）

```mermaid
flowchart TB
    S1["1. 输入解析<br/>拦截 /命令、展开 @文件引用、校验会话状态"] --> S2["2. 缓存友好上下文组装<br/>[静态前缀: System + Tools + CLAUDE.md/AGENTS.md]<br/>+ [Append-Only 历史] + [动态尾挂: cwd/git状态/User Prompt]"]
    S2 --> S3{"3. 上下文预算检查<br/>是否逼近压缩水位?"}
    S3 -- "是" --> COMP["成对安全摘要压缩<br/>(保留目标约束 + 最近轮次)"]
    S3 -- "否" --> S4
    COMP --> S4["4. 流式调用 LLM API (复用 Prefix Cache)<br/>增量拆分 Thinking / ToolCalls / Content"]

    S4 --> S5{"5. 是否包含 tool_calls?"}
    S5 -- "是" --> PERM["Pre-tool 权限 & 沙箱门控<br/>只读放行 / 高危写或命令弹窗 HITL 确认"]
    PERM --> EXEC["工具调度器<br/>只读并发批处理 / 写工具串行 + 输出分层截断"]
    EXEC --> LOOP["追加 tool_result -> 死循环/预算检查 -> 回到 Step 3"]
    LOOP --> S3

    S5 -- "否 (收敛完成)" --> S7["7. 持久化会话快照 & Token/成本统计落盘"]
    S7 --> S8["8. TUI / IDE 渲染引擎<br/>流式 Markdown 高亮 + Unified Diff 展示 + 归还焦点"]
```

---

### 四、实例推演

#### Spec Coding（规格驱动）vs Vibe Coding（直觉驱动）实战交付对比

面试官常问：“你平时用 AI Coding 怎么交付？如何确保质量？”

| 维度 | Vibe Coding（直觉随性流） | **Spec Coding + Plan Mode（工程规格流 — 推荐回答）** |
| :--- | :--- | :--- |
| **开场动作** | 直接丢一句模糊需求：“帮我写个订单导出模块”，让 AI 一口气狂改 15 个文件 | 先在 **Plan Mode** 或文档里明确写清 **Spec**：接口契约、数据结构、边界条件、不在范围内的改动、验收测试清单 |
| **上下文供给** | 不限范围任由 AI 乱扫全仓，很快上下文爆炸失忆 | 显式指明入口文件、现有同类代码范例与项目规范（`AGENTS.md`/`CLAUDE.md`），先用只读子代理摸清调用链 |
| **变更节奏** | 一次性大改几千行，报错后反复贴日志让 AI 盲修 | **小步闭环（Small Diff）**：每实现一个小模块立刻跑编译、Lint、单测，绿灯后再推下一步 |
| **最终验收标准** | “看起来能跑了就提交” | ① 自动化门控全绿（单测 + 边界/异常用例 + 类型/静态检查）；② **人工逐行 Review Git Diff**（查隐蔽安全、并发、边界和无用冗余改动）；③ 确认无回归后再提交 PR |

---

### 五、方案对比

#### Claude Code vs Codex vs Cursor 核心架构维度对比

> **事实边界声明**：下表严格基于各产品公开文档、开源仓库（如 Codex CLI）及公开可观测交互行为整理；不臆测未公开的闭源服务端私有实现细节。

| 对比维度 | **Cursor** | **Claude Code** | **Codex（CLI + Cloud 双形态）** |
| :--- | :--- | :--- | :--- |
| **宿主形态** | AI 原生 IDE（深度定制 VS Code 桌面编辑器） | 终端原生 CLI（同时延伸至 IDE 扩展/CI 无头模式） | 开源本地终端 CLI（Rust/TS 演进）+ 云端隔离容器异步工作台 |
| **核心优势场景** | 人在场高频互动：Tab 实时补全、内联 Diff 审阅、LSP 诊断联动 | 复杂跨文件探索、深度终端工程闭环、脚本化/自动化管道集成 | 强沙箱边界的本地执行 + 多任务云端并行异步委派与 PR 交付 |
| **代码库感知方式** | 公开支持代码库语义索引（Codebase Indexing）+ 编辑器实时状态 + 工具检索 | 偏向 **Agentic Search**（按需 `glob/grep/read` 动态探索实时文件，避免索引滞后） | 本地 CLI 偏向工作区工具/命令探索；云端任务在预拉取仓库镜像的容器内检索执行 |
| **规范注入机制** | `.cursor/rules` 等项目规则文件 | `CLAUDE.md` 层级规范文件 + Skills/Hooks | `AGENTS.md` 层级规范文件 |
| **隔离与安全机制** | 编辑器内权限提示 + 命令确认/工作区限制 | 分级权限模式（默认确认 / 计划只读 / 自动编辑）+ Hooks 拦截 | 本地 CLI 结合 OS 原生沙箱（Seatbelt/Landlock 等）与审批策略；云端任务天然运行在隔离容器（默认断外网） |
| **人机协作节奏** | 同步紧耦合（开发者逐块 Accept/Reject） | 同步半自治（Plan 对齐 → 连续多步自测自修 → 人工审 Diff） | 本地同步 + 云端高度异步（发多个 Task 后台并行跑，统一审 PR） |

---

### 六、工程实现

#### Python：最小透明 Coding Agent 回车到输出的参考主循环骨架（参考模式示意）

```python
from typing import Any


async def run_coding_turn(
    session: Any,
    user_input: str,
    llm_client: Any,
    tool_gateway: Any,
    renderer: Any,
    max_steps: int = 25,
) -> None:
    """Coding Agent 单次用户输入（回车到屏幕输出）的典型参考实现骨架。"""
    # Step 1: 拦截本地斜杠命令（如 /compact, /plan, /clear）
    if user_input.startswith("/"):
        await session.handle_slash_command(user_input, renderer)
        return

    session.append_user_message(user_input)

    for step in range(max_steps):
        # Step 2 & 3: 预算检查 + 缓存友好组装（静态前缀不动，动态 cwd/git 放尾部）
        if session.needs_compaction():
            await session.compact_preserving_constraints()
        payload = session.build_cache_aligned_payload()

        # Step 4: 流式推理并实时增量渲染思考/正文，收集 tool_calls
        assistant_msg = await llm_client.stream_chat(
            payload,
            on_thinking_delta=renderer.render_thinking,
            on_text_delta=renderer.render_markdown_delta,
        )
        session.append_assistant_message(assistant_msg)

        # Step 5: 若无工具调用，任务收敛
        if not assistant_msg.tool_calls:
            session.persist_snapshot()
            renderer.finish_turn(usage=assistant_msg.usage)
            return

        # Step 6: 读写分组调度（只读并发 + 写工具串行 + Pre-tool 权限门控 + 输出截断）
        results = await tool_gateway.execute_batch_with_guard(
            assistant_msg.tool_calls,
            ask_user_approval=renderer.prompt_approval,
        )
        for tc_id, obs_text in results:
            session.append_tool_result(tc_id, obs_text)

        if session.detect_loop_or_budget_exceeded():
            renderer.render_warning("已触发循环或预算保护，停止自动执行并保留当前现场。")
            session.persist_snapshot()
            return
```

---

### 七、易混淆点

1. **误区：面试中被问到“某闭源 Coding Agent 泄漏源码”时，把网上道听途说的未证实细节当成官方架构背诵。**
   - **纠正**：切忌装懂瞎编！高情商且专业的答法是：**基于官方公开文档、开源参考实现（如 Codex CLI 等）及自身动手做 Coding Agent Harness 的一手实践**来拆解核心共性机制（Agentic Search、缓存对齐前缀、读写并发屏障、子代理隔离、压缩防丢约束、权限沙箱），坦诚标明哪些是公开行为、哪些是工程参考模式，面试官反而更认可你的技术严谨性。
2. **误区：用 AI 编程越快越好，代码全让模型写、自己不看直接提交。**
   - **纠正**：大厂面试官考“AI Coding 实战技巧”最看重**工程底线**：AI 极大加速了实现与探索，但**架构边界、安全风险、并发一致性、可维护性和最终线上稳定性永远由工程师本人兜底**。

---

### 八、高频连续追问

1. **追问**：*“如果让你给学弟学妹分享 3 个最实用的 AI 编程实战技巧，你会讲哪 3 条？”*
   - **思路**：① **先对齐 Plan/Spec 再写代码**——先让模型读清楚相关文件列出改动计划和边界条件，确认无误再动刀，杜绝一上来乱改十几个文件；② **给 AI 闭环验证工具而不是当人肉复制粘贴器**——把编译、Lint、定向单元测试直接交给它跑，让它根据真实报错自我迭代直到绿灯；③ **勤控上下文卫生（及时开新会话 / 压缩 / 小步提交）**——一个任务完成后立刻 `git diff` 逐行审查并提交，开启下一个无关任务前清理旧上下文，避免历史噪声拖垮模型精度。
2. **追问**：*“Cursor 做了代码库向量索引，为什么 Claude Code 更偏向直接用 `grep/glob` 做 Agentic Search？两者怎么取舍？”*
   - **思路**：向量索引适合“开发者连关键词和模块名都不知道、想用自然语言找大仓库业务入口”的场景，但存在索引同步延迟、代码频繁重构后召回旧切片、以及隐私上传顾虑；而 `grep/glob` + 文件读取属于实时精确检索，零索引延迟、天然贴合符号/调用链精准定位，随着长上下文和模型多步规划变强，**小到中型仓库直接 Agentic Search 更精准轻便，超大型千万行多仓场景可用轻量语义/符号索引做第一跳粗定位、再由 Agentic Search 精读确认**。

---

## G-FRM-03. LangGraph / 状态图式 Agent 框架的底层核心机制是什么？（State/Reducer/并行合并/Checkpoint/Rewind & Fork）

- **来源类型**：`真实面经原题` | **题型**：`底层原理题` | **难度**：`深入` | **独立面经频次**：`1` 篇（智谱）

### 1～2 分钟面试口播

> 像 LangGraph、Spring AI Alibaba Graph、Eino 这类新一代图式 Agent 运行时，核心都是把智能体执行抽象为“有向带环状态机（Pregel/BSP 模型）”。 三个最关键的底层机制：第一是强类型 State + Reducer——节点不直接传大段变量，而是返回局部增量更新，框架按每个字段绑定的 Reducer（覆盖、追加、按 ID 合并）归并；第二是并行扇出与确定性汇合——同一超步里多个并行子 Agent 各自产出的更新必须经 Reducer 归并或仲裁节点消解冲突，避免互相覆盖；第三是超步级 Checkpoint——每完成一个节点就把 State 快照连同 thread_id 与 checkpoint_id 持久化，不仅支持崩溃断点续跑和 Human-in-the-loop 中断等待，还天然支撑像时间旅行一样的 Rewind（回退重跑）与 Fork（从某一步分叉出新会话尝试不同方案）。

### 一、考察点

1. **区别于“调用链 SDK”**：能否讲透状态图引擎的 Pregel 超步（Superstep）执行模型，而不是停留在“画了个流程图”。
2. **并发与冲突归并**：多个并行子 Agent 同时写回共享 State 字段时，如何保证不丢失、不乱序覆盖。
3. **时间旅行与扩展机制**：Checkpoint、Rewind/Fork 会话树结构，以及自定义 Middleware / Hooks 如何挂载到执行生命周期。

---

### 二、底层超步（Superstep）与分支会话模型

```mermaid
flowchart TD
    S0["Checkpoint #1\n(thread=t1, node=plan)"] --> P1["并行节点 A\n返回 {findings: [a1]}"]
    S0 --> P2["并行节点 B\n返回 {findings: [b1]}"]
    P1 --> RED["Reducer 归并\n(operator.add / 按 id upsert)"]
    P2 --> RED
    RED --> S1["Checkpoint #2\n(汇总写入共享 State)"]
    S1 -->|"Rewind 回退"| S0
    S0 -->|"Fork 新分支 t1-alt"| P3["重跑新策略节点"]
```

---

### 三、核心设计对比表

| 关键机制 | LangGraph (Python) | Spring AI Alibaba Graph (Java) | 工程避坑重点 |
| :--- | :--- | :--- | :--- |
| **共享状态定义** | `TypedDict` / Pydantic + `Annotated[list, reducer]` | `OverAllState` + `KeyStrategy` | 默认无 Reducer 会报错或直接覆写 |
| **并行冲突解决** | 同超步节点写同一无 Reducer 键抛并发更新异常 | 通过合并策略控制追加/替换 | 并行写不同字段，或使用幂等 `upsert` Reducer |
| **中断与恢复** | `Checkpointer`（Postgres/SQLite）+ `interrupt()` | `CheckpointSaver` 持久化快照 | 副作用工具必须带幂等键，防重放重复扣费/发信 |
| **Rewind & Fork** | 按 `(thread_id, checkpoint_id)` 追溯历史快照 | 同理，需注意不可逆外部副作用 | 树状会话结构记录 `parent_checkpoint_id` |
| **Hook / 中间件** | 节点包装器 / 流事件回调 | `NodeAction` 拦截器 / Spring AOP | 将鉴权、重试、Trace、脱敏统一沉到中间件层 |

---

### 四、最小 State + Reducer 示例（Python）

```python
from typing import Annotated, TypedDict

def merge_by_id(old: list[dict], new: list[dict]) -> list[dict]:
    table = {item["id"]: item for item in old}
    for item in new:
        table[item["id"]] = item  # 确定性按 id 覆盖，防并行丢写
    return list(table.values())

class AgentState(TypedDict):
    goal: str                                      # 默认覆盖
    findings: Annotated[list[dict], merge_by_id]   # 并行安全合并
    step_count: Annotated[int, lambda a, b: a + b] # 累加计数器
```

> **拓展说明**：关于部分面试（如智谱、阶跃星辰）问及的 `dsh` / `Pi extension API` / `codemode` 等较新社区开源框架内部实现细节，建议以官方文档和源码为准，面试时若未深读源码，应坦诚说明了解程度并用通用的“**事件总线 + Hooks 生命周期 + 隔离沙箱扩展**”架构思想作答，绝不猜测虚构内部实现。

---

### 五、高频追问与延伸

1. **追问**：*“如果两个并行子 Agent 对同一个关键结论给出矛盾值，Reducer 怎么处理？”*
   - **应对**：纯机械 Reducer 只适合做结构化集合合并（append/upsert）；语义冲突应显式保留双方的候选与证据出处（`candidates[]`），交给下游专门的 Critic / 仲裁节点或人工确认裁决，绝不能悄悄用“后写覆盖先写”。
2. **追问**：*“LangChain 管道符（LCEL）和 LangGraph 状态图的核心区别是什么？”*
   - **应对**：LCEL 主要是无环数据流管道（`a | b | c`），实现依赖重载 `__or__` 将上一个 Runnable 输出传给下一个；LangGraph 支持带环循环、持久化 Checkpointer、并行超步归并和人机中断恢复，适合复杂自主 Agent。

---
