# 01. Agent 基础与整体架构

## G-FND-01. Agent 的核心模块有哪些？Agent 与普通 Chatbot / LLM 应用、固定 Workflow 的本质区别是什么？

- **来源类型**：`真实面经归纳题` | **题型**：`基础概念题` | **难度**：`基础` | **独立面经频次**：`13` 篇（字节跳动, 快手, 携程, 月之暗面（Kimi）, 美团, 联想, 蚂蚁集团, 通义千问（阿里）, 阿里云）
- **Keeper 源码定位**：`keeper/agent/loop/main.py`、`keeper/orchestrator/router.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 如果用一句话讲清本质区别：**普通 Chatbot 是“单轮或线性多轮文本生成”，固定 Workflow 是“代码写死执行路径的确定性编排”，而 Agent 是“以大模型为决策中枢、在外部环境反馈驱动下自主决定下一步动作并闭环推进直到达成目标的系统”**。

一个生产级 Agent 通常由六大核心模块构成：
第一是 **LLM 推理与规划中枢**，负责理解目标、拆解步骤并根据环境反馈动态调整策略；
第二是 **上下文工程与记忆系统（Context + Memory）**，短期维护当前任务的观察与历史，长期沉淀跨会话的偏好、事实和流程经验；
第三是 **工具执行层（Tools / MCP / Skills）**，赋予模型读文件、查数据库、调业务 API、跑终端命令的“手脚”；
第四是 **感知与环境反馈（Observation）**，把报错堆栈、查询结果、单测输出结构化回灌给模型形成闭环；
第五是 **确定性护栏与运行时（Agent Harness）**，负责状态机持久化、步数/预算限制、读写并发安全、死循环熔断与权限审批；
第六是 **评测与可观测性（Eval + Trace）**，因为 Agent 输出是非确定性的，必须用全链路轨迹和离线基准衡量效果与成本。

很多面试官会追问“Chatbot 也能接记忆和知识库，那差别到底在哪？”关键在于**控制权是否交给模型动态迭代**：Chatbot 最多做一次固定 RAG 检索再生成回答，执行路径是单向的；Workflow 虽然可以串多个 LLM 节点和工具，但分支拓扑由工程师预先写死；只有当任务需要“先试探→看报错或真实环境结果→自己换策略再试”的开放式循环时，才是真正的 Agent。这也是为什么需要单独设立 Agent 开发岗——传统后端写的是确定性状态转移，而 Agent 工程的核心挑战是用确定性的 Runtime 边界、上下文治理和评测闭环，去约束概率模型的非确定性行为。

### 一、考察点

1. **概念精准度**：能否跳出“LLM + Prompt + Tools”的教科书背诵，一句话点出 **控制流归属（代码写死 vs 模型在环境反馈下动态闭环）** 这一本质分水岭。
2. **系统模块完整度**：除了经典的“规划 + 记忆 + 工具”，是否具备**生产工程视角**，主动补齐 Harness（状态机/熔断/权限）、Context Engineering 和 Eval/Trace 三大工程底座。
3. **工程范式认知**：能否讲清 Agent 开发与传统后端开发的根本差异（确定性逻辑 vs 概率决策 + 确定性护栏），以及什么场景下**不该**硬上自治 Agent。

---

### 二、核心概念与设计动机

早期的 LLM 应用大多停留在 **Prompt Pipeline** 阶段：输入文本 → 拼接固定模板（或做一次向量检索）→ 模型输出文本。这种模式在“写文案、翻译、单轮知识问答”上足够好用，但在软件研发、运维排障、跨系统业务办理等真实场景下立刻失灵，原因有三点：

1. **信息无法在开始时一次性给全**：排障前你不知道哪条日志报错，修 Bug 前你不知道调用链在哪个文件，必须“先查一步，看结果再决定下一步查什么”。
2. **现实世界有副作用与不确定性**：调用第三方接口可能超时、参数可能缺字段、单元测试可能报新错误，必须依赖**执行后的真实反馈（Observation）**修正计划。
3. **单一线性流水线无法覆盖长尾分支**：如果把所有异常分支全用 `if-else` 或固定 DAG 写死，维护成本会指数爆炸。

因此，工程界演化出以 **感知（Perceive）→ 规划/决策（Plan/Reason）→ 行动（Act）→ 观察（Observe）** 为核心的 Agent 闭环，并在外围套上一层确定性的工程运行时（Harness），把“开放探索”与“生产可控”结合起来。

---

### 三、底层实现原理

从控制流与架构层次来看，一个生产级 Agent 并非“一个循环调大模型”，而是由 **控制面（Harness / Orchestrator）** 与 **认知面（LLM + Context + Memory）**、**执行面（Tools / Sandbox）** 共同组成的双层反馈系统：

```mermaid
flowchart TB
    User["用户输入 / 外部事件"] --> Ingress["接入与会话层 (Channel / Session)"]
    Ingress --> Harness["确定性运行时 Harness (状态机 / 预算 / 权限 / 熔断)"]

    subgraph Cognitive["认知决策层 (概率计算)"]
        Ctx["Context Engineering (预算组装 / 压缩 / 缓存前缀)"]
        LLM["LLM 推理与规划中枢"]
        Mem["Memory 记忆系统 (工作记忆 / 长期记忆)"]
        Mem <--> Ctx
        Ctx --> LLM
    end

    subgraph Action["执行与环境层 (确定性副作用)"]
        Router["工具注册表 & 权限校验"]
        Tools["Tools / MCP / CLI / Sandbox"]
        Env["外部世界 (代码库 / DB / 业务 API)"]
        Router --> Tools --> Env
    end

    Harness --> Ctx
    LLM -- "1. 输出 tool_calls" --> Harness
    Harness -- "2. 权限/并发/熔断检查" --> Router
    Env -- "3. Observation 观察结果" --> Harness
    Harness -- "4. 截断并回灌上下文" --> Ctx
    LLM -- "5. 无 tool_calls (达成目标)" --> Harness
    Harness --> Output["最终交付物 / 审批卡片"]
    Harness -. "全链路 Span / 指标" .-> Obs["Eval & Observability"]
```

核心运转机制如下：
1. **模型只产出决策意图，不直接拥有执行权**：LLM 输出结构化 `tool_calls` 或最终文本，真正执行工具、校验白名单、限制超时和截断输出的是外层 Runtime。
2. **闭环收敛条件由双重约束决定**：正向收敛是模型判断任务完成（不再发出 `tool_calls`）；反向兜底是 Runtime 的 `max_steps`、Token 预算、死循环检测或外部人工取消信号。
3. **与 Chatbot / Workflow 的控制流差异**：
   - **Chatbot**：`Input -> LLM -> Output`（无环境行动闭环）。
   - **Workflow**：`Input -> Node A -> (硬编码条件) -> Node B -> Output`（路径编译期确定）。
   - **Agent**：`Input -> while(!done) { action = LLM(state); obs = Exec(action); state += obs } -> Output`（路径运行期由模型基于 `obs` 动态生成）。

---

### 四、具体业务实例推演

以企业常见的 **“线上订单超时告警自动排查”** 为例，对比三种范式的真实行为差异：

- **普通 Chatbot（+ 简单 RAG）**：运维把告警文本贴进去，它去向量库搜历史 SOP 文档，给出一份“可能原因 1/2/3，建议你去查数据库慢查询和 Redis 监控”的文字建议。它**不会真的去查监控、也不验证猜测**。
- **固定 Workflow（DAG 编排）**：工程师写死 4 个节点：① 拉近 10 分钟报错日志 → ② 查 MySQL 慢查询 → ③ 查下游支付接口状态 → ④ 汇总发钉钉。如果这次故障根因其实是“K8s 节点 DNS 抖动导致连接池耗尽”，固定 Workflow 根本没有查 DNS/Pod 状态的分支，只能给出片面结论。
- **自治 Agent（含 Harness 护栏）**：
  - **Step 1**：模型看到 `SocketTimeoutException`，先调用只读工具 `query_error_logs(service="order", window="10m")`；
  - **Step 2**：观察到大量 `UnknownHostException` 与连接池等待超时，模型动态调整方向，放弃查 SQL，转而调用 `inspect_k8s_pod_events(namespace="prod-order")` 和 `check_coredns_metrics()`；
  - **Step 3**：确认是 CoreDNS 某节点 OOM 导致解析超时，同时命中 Harness 规则（禁止自动重启线上集群），输出根因证据链 + 挂起审批卡片，等运维确认后再执行变更。

> **工程落地结合（Keeper 示例）**：在 Keeper 中，外层通过只读 `OrchestratorRouter`（`keeper/orchestrator/router.py`）和受步数/熔断/读写并发护栏约束的主循环（`keeper/agent/loop/main.py`）实现“该确定时用状态机，该探索时给 Agent 自主闭环”。

---

### 五、方案对比与设计取舍

| 维度 | 普通 Chatbot / RAG 应用 | 固定 Workflow（DAG） | 自治 Agent（含 Harness） |
| :--- | :--- | :--- | :--- |
| **控制流归属** | 单向问答，无多步行动 | 工程师在代码/画布中写死 | 模型在运行期根据环境反馈动态决策 |
| **状态与反馈** | 仅维护对话历史 | 节点间按固定 Schema 传参 | 持续观察工具报错/结果并动态修正计划 |
| **确定性与延迟** | 高确定、低延迟（1 次 LLM） | 高确定、中延迟（固定 N 次） | 低确定、延迟波动大（可能多轮试错） |
| **成本可控性** | 极高 | 高 | 中低，必须靠预算/步数/缓存强治理 |
| **调试与评测难度** | 简单（测问答准确率） | 中等（单节点单测 + 链路回放） | 高（需轨迹 Trace + 结果/过程双评测） |
| **典型适用场景** | 客服问答、文档总结、文案润色 | 固定审批流、标准报表生成、ETL | Coding Agent、复杂排障、跨系统多步办理 |

**设计取舍原则（面试高频得分点）**：
- **能用确定性代码解决的绝不用 LLM，能用固定 Workflow 解决的绝不用开放 Agent**。
- 生产系统最常见的是 **Hybrid 混合架构（Workflow 套 Agent）**：宏观业务阶段（如“需求澄清 → 编码实现 → 独立验收 → 人工发布”）用确定性状态机锁死，微观探索阶段（如“定位 Bug、写代码、跑单测修复”）交给自治 Agent 自由发挥。

---

### 六、工程实现

下面用 Java 给出一个清晰的生产级 Agent 分层骨架，体现“确定性 Harness 控制循环 + 概率 LLM 决策 + 工具权限/观察回灌”的职责划分：

```java
public class AgentRuntime {
    private final LlmClient llmClient;
    private final ContextAssembler contextAssembler;
    private final ToolExecutor toolExecutor;
    private final LoopGuard loopGuard; // 步数、预算、死循环护栏

    public AgentResult run(AgentTask task) {
        AgentState state = AgentState.init(task);
        while (!loopGuard.shouldStop(state)) {
            // 1. Context Engineering：按预算组装前缀、工作记忆与历史
            PromptPayload payload = contextAssembler.assemble(state);

            // 2. LLM 认知决策：返回思考内容 + 0..N 个 tool_calls
            LlmResponse resp = llmClient.chat(payload);
            state.appendAssistantMessage(resp);

            // 3. 正向收敛：无工具调用即输出最终结果
            if (resp.getToolCalls().isEmpty()) {
                return AgentResult.success(resp.getContent(), state.metrics());
            }

            // 4. 确定性护栏校验：白名单、权限审批、参数校验、读写并发切批
            List<ToolObservation> observations = toolExecutor.executeWithGuard(
                resp.getToolCalls(), state.permissionScope()
            );

            // 5. 观察结果截断后写回状态，供下一轮闭环决策
            state.appendToolObservations(observations);
            loopGuard.recordStep(resp.getToolCalls(), observations);
        }
        return synthesizeFallback(state); // 触达上限时兜底汇总，不静默崩溃
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **误区一：“给 Chatbot 加上 RAG 和短期记忆就是 Agent”**
   - **纠偏**：RAG 只是增强了输入信息，只要执行流是“固定检索一次 → 生成回答”而没有基于环境结果的多轮自主决策与行动，它依然是增强型 Chatbot。
2. **误区二：“Agent 开发 = 写 Prompt 调 API，不如传统后端有技术含量”**
   - **纠偏**：Demo 级 Agent 确实只要 50 行代码，但生产级 Agent 面临**非确定性状态管理、长上下文退化与缓存失效、多工具并发副作用、异步中断与断点恢复、Prompt 注入隔离、无标准答案的评测回归**等全新的工程难题，这是传统确定性 CRUD 后端没有的维度。
3. **误区三：“把所有能力塞进一个全自主 Agent 越通用越好”**
   - **纠偏**：自由度越高，Token 消耗越大、幻觉漂移风险越高。好用的 Agent 不是“最自由的”，而是**在明确边界内任务完成率高、延迟稳定、失败可解释且可控**的。

---

### 八、连续追问与延伸

1. **追问 1**：你提到 Agent 是“感知-规划-执行-反馈”的闭环，那在一个真实请求里，LLM、Runtime、记忆、工具之间的**数据流**具体是怎么走的？谁维护状态？（→ 详见 `G-FND-02`）
2. **追问 2**：既然强调外层“确定性护栏”，业界常说的 **Agent Harness** 到底指什么？它和 LangGraph 这种框架有什么区别？（→ 详见 `G-HRN-01`）
3. **追问 3**：面对一个具体业务需求，你如何在 ReAct、Plan-and-Execute 和确定性 Workflow 之间做架构选型？（→ 详见 `G-PLN-01`）

---

## G-FND-02. 从用户输入到最终输出，大模型、Agent Runtime、规划/记忆/工具之间的数据流与职责边界如何划分？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`进阶` | **独立面经频次**：`11` 篇（字节跳动, 字节跳动（剪映 CapCut）, 字节跳动（剪映）, 小红书, 快手, 月之暗面（Kimi）, 百度, 美团）
- **Keeper 源码定位**：`keeper/agent/loop/main.py`、`keeper/context_engine/assembler.py`、`keeper/agent/tools/registry.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这道题面试官最看重的是**别只背模块名词，要把“控制权谁拿、状态谁存、数据怎么流转”讲成一条闭环链路**。核心原则是：**大模型是无状态的纯决策函数，Agent Runtime 掌握全局控制权与状态真相，记忆和工具都是由 Runtime 统一调度的外部数据与能力提供者**。

从用户输入到最终输出，完整数据流分六个阶段流转：
第一，**接入与会话装载**：Runtime 接收用户请求，生成 `trace_id` / `turn_id`，从持久化存储加载当前会话的 `messages` 历史、任务状态机与权限作用域；
第二，**记忆召回与上下文组装**：Runtime 并行拉取静态系统提示、工具 Schema、跨会话长期记忆（只读注入）和当前工作状态，按 Token 预算拼装成标准请求体 `PromptPayload`，同时保持前缀稳定以吃满 Prompt Cache；
第三，**模型推理产出决策**：Runtime 把组装好的 `messages + tools` 发给无状态的 LLM，模型结合目标与当前观察，决定是**直接输出最终回答**，还是返回带 `tool_call_id` 的结构化 `tool_calls`；
第四，**规划校验与工具执行**：Runtime 接管控制权，把 `assistant(tool_calls)` 写入状态，并对每个调用做 Schema 参数校验、权限白名单/人工审批检查和读写并发切批（只读并行、写/外部副作用串行），再去真正执行工具；
第五，**观察回灌与状态落盘**：工具返回原始结果或异常，Runtime 统一做脱敏、头尾截断，封装为匹配 `tool_call_id` 的 `tool` 消息追加到会话状态并持久化 Checkpoint，然后回到第二步进入下一轮推理；
第六，**收敛输出与异步沉淀**：当模型不再请求工具或触发护栏上限时，Runtime 流式返回最终答案，并在请求结束后**异步**触发记忆提取、摘要归档与 Trace 指标落库，绝不阻塞主链路延迟。

边界划清后你会发现：**LLM 绝不直接持有数据库连接、不直接改写记忆、不直接执行代码；所有状态变更、并发安全、失败重试和权限隔离，全部收口在 Runtime 层**。

### 一、考察点

1. **无状态模型 vs 有状态运行时**：是否清楚 LLM 本身是无状态函数 `f(Prompt) -> Token/ToolCalls`，真正维护多轮状态、管理生命周期的是 Agent Runtime。
2. **数据流具象化能力**：能否说清每一跳传递的**数据结构**（如 `UserEvent` → `SessionState` → `PromptPayload` → `AssistantMessage(tool_calls)` → `ToolObservation(tool_call_id)` → `Checkpoint`），而不是空泛地复述模块职责。
3. **同步主链路 vs 异步旁路意识**：能否区分哪些必须在主链路同步完成（组装、权限校验、成对写回），哪些应该下沉到异步旁路（长期记忆提炼、归档整理、Trace 上报）。

---

### 二、核心概念与设计动机

很多初学者写 Agent 时容易把“规划、记忆、工具、模型”揉成一团：比如让工具自己去改全局对话列表、让记忆检索在主线程同步调三次大模型、或者直接把模型返回的 JSON 丢给 `eval()` 执行。一旦进入生产环境，就会立刻爆发三大问题：

1. **状态失真与难以回放**：如果多个组件都可以随意修改 `messages`，出 Bug 时根本无法还原第 N 步喂给模型的精确输入。
2. **权限越界与耦合爆炸**：如果把记忆读写、工具执行直接耦合在提示词或模型回调里，切换模型厂商或收紧租户权限时处处漏风。
3. **延迟失控**：把记忆总结、日志落盘全塞在同步闭环里，每步多出几秒延迟，长任务整体耗时翻倍。

因此，现代 Agent 架构普遍采用 **“单一控制平面（Runtime）+ 无状态推理引擎（LLM）+ 标准化数据通道”** 的设计：所有数据流都经过 Runtime 编排与审计，形成可追踪、可中断、可恢复的确定性管道。

---

### 三、底层实现原理

下面的时序图精确展示了一次多步 Agent 请求在 **Runtime、Memory、Context Assembler、LLM、Tools/Sandbox、State Store** 之间的完整数据流：

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户/渠道
    participant RT as Agent Runtime (控制中枢)
    participant DB as State Store / Checkpoint
    participant MEM as Memory & Context Engine
    participant LLM as 无状态 LLM
    participant TOOL as Tool Registry & Sandbox

    U->>RT: Submit(session_id, user_input)
    RT->>DB: Load SessionState & ActiveConstraints
    DB-->>RT: history[], constraints, permissions

    loop 直到无 tool_calls 或触发 Guard 上限
        RT->>MEM: Assemble(history, constraints, budget)
        MEM-->>RT: PromptPayload(stable_prefix, tools, messages)
        RT->>LLM: ChatCompletion(PromptPayload)
        LLM-->>RT: AssistantMsg(thought, tool_calls[])
        RT->>DB: Append AssistantMsg (保证成对起点)

        alt tool_calls 为空 (任务收敛)
            RT-->>U: Stream Final Answer
        else 存在 tool_calls
            RT->>TOOL: Validate & Dispatch(tool_calls, permissions)
            Note over TOOL: Schema校验 -> 权限检查 -> 只读并行/写串行
            TOOL-->>RT: ToolResult[](tool_call_id, status, truncated_output)
            RT->>DB: Append ToolMsgs & Save Checkpoint
        end
    end

    RT--)MEM: Async after_turn (记忆提炼 / 历史归档)
    RT--)DB: Async Flush Trace & Token Ledger
```

各核心角色的数据输入/输出契约如下：
- **Agent Runtime（控制平面）**：输入 `InboundEvent`，输出 `OutboundStream` 与 `Checkpoint`。掌控循环调度、预算检查、权限拦截、并发策略、超时重试与取消传播。
- **规划模块（Planning，逻辑层）**：可以是隐式规划（由 LLM 在 `thought` 中完成），也可以是显式规划（LLM 输出 `PlanStep[]` JSON 交由 Runtime 维护进度表与依赖拓扑）。**规划本身是数据，驱动规划执行的是 Runtime**。
- **记忆与上下文模块（Memory & Context）**：**读路径**向 Context Assembler 提供相关长期记忆与工作摘要；**写路径**在 `after_turn` 异步消费最新对话增量，绝不直接篡改正在执行中的上下文前缀。
- **大模型（LLM）**：纯函数计算节点。输入标准化 `PromptPayload`，输出 `content` 与 `tool_calls`。
- **工具层（Tools / MCP）**：受限副作用执行器。输入经校验的 `ToolInvocation(id, name, args, scope)`，输出带 `tool_call_id` 和错误分类的 `ToolExecution`，自身不感知整个会话历史。

---

### 四、具体业务实例推演

以 **“用户反馈：帮我查一下订单 #9021 为什么没发货，如果卡在风控审核且无高风险标签，帮我催办一下”** 为例，走一遍真实数据流：

1. **Step 0（接入装载）**：Runtime 收到请求，分配 `run_id=r_108`，从 DB 加载用户权限 `role=cs_agent`（允许查订单、允许发起催办工单，禁止直接取消订单）及近 5 轮会话历史。
2. **Step 1（上下文组装）**：`ContextAssembler` 拼装静态 System Prompt + 允许的工具集 `[get_order, get_risk_detail, create_urge_ticket]` + 长期记忆中检索到的规则“VIP 订单催办需标注 SLA 2 小时”。
3. **Step 2（首次推理）**：LLM 判断信息不足，返回 `tool_calls: [{id: "c1", name: "get_order", args: {"order_id": "9021"}}]`。
4. **Step 3（只读执行与回灌）**：Runtime 校验 `order_id` 格式合法、工具属性为 `READ_ONLY`，调用订单服务返回 `{status: "HOLD_RISK", user_tier: "VIP"}`，封装为 `role=tool, tool_call_id="c1"` 写回历史并落 Checkpoint。
5. **Step 4（二次推理与分支探索）**：LLM 看到 `HOLD_RISK`，继续调用 `get_risk_detail(order_id="9021")`，观察到 `{risk_level: "LOW", reason: "新地址首次下单"}`。
6. **Step 5（写操作执行与护栏）**：LLM 决定调用 `create_urge_ticket(order_id="9021", sla_hours=2, reason="低风险新地址")`。Runtime 识别该工具为 `WRITE/EXTERNAL`，自动加幂等键 `idempotency_key="r_108_c3"` 并强制串行执行，返回工单号 `TK-5512`。
7. **Step 6（收敛与异步旁路）**：LLM 汇总原因与工单号返回给用户；主链路结束后，异步任务记录轨迹与 Token 账单。

> **Keeper 工程对照**：Keeper 严格执行了这条边界——`ContextAssembler`（`keeper/context_engine/assembler.py`）区分同步 `assemble()` 与后置 `after_turn()`，`ToolRegistry`（`keeper/agent/tools/registry.py`）负责按工具副作用切批执行，`AgentLoop`（`keeper/agent/loop/main.py`）统筹主循环并保持 LLM 调用完全无状态。

---

### 五、方案对比与设计取舍

在“谁来持有状态、谁来串联模块”的设计上，工程界存在三种常见数据流架构：

| 架构模式 | 数据流特征 | 优点 | 缺点与隐患 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- |
| **Runtime 中心化编排（推荐）** | 所有数据经 Runtime 统一装配、校验、写回与落盘 | 状态单一真相源、易回放排障、权限与缓存控制极强 | Runtime 自身需做好模块化抽象，避免变臃肿 | 生产级 Coding / 业务 Agent |
| **事件总线驱动（Event-Driven）** | 规划/记忆/工具通过 MQ/Bus 异步发事件触发下一跳 | 天然支持多 Agent 解耦、长任务跨进程伸缩 | 链路追踪复杂、同步低延迟交互编排麻烦 | 异步后台工单、多 Agent 协作平台 |
| **Tool 内部嵌套调用（反模式）** | 工具内部自己再去改全局历史或隐式调 LLM | 写 Demo 快 | 隐式副作用不可控、极易破坏 `tool_call` 配对和缓存前缀 | 仅限一次性实验原型 |

---

### 六、工程实现

下面用 Java 定义清晰的数据流 DTO 与 Runtime 核心流转边界，确保模块间只通过不可变数据契约通信：

```java
// 1. 标准化数据流契约（模块间不共享可变全局状态）
public record TurnInput(String sessionId, String runId, String userText, PermissionScope scope) {}
public record PromptPayload(String stableSystemPrompt, List<ToolSchema> tools, List<ChatMessage> messages) {}
public record ToolInvocation(String callId, String toolName, JsonNode args, String idempotencyKey) {}
public record ToolObservation(String callId, String toolName, boolean success, String content, String errorCode) {}

// 2. Runtime 单轮步进核心逻辑
public StepOutcome executeSingleStep(SessionState state, PermissionScope scope) {
    // 阶段 A：只读组装（不触发同步耗时记忆提炼）
    PromptPayload payload = contextAssembler.assemble(state.history(), state.workingMemory(), scope);

    // 阶段 B：无状态模型推理
    LlmReply reply = llmClient.complete(payload);
    state.append(ChatMessage.assistant(reply.text(), reply.toolCalls()));

    if (reply.toolCalls().isEmpty()) {
        return StepOutcome.finished(reply.text());
    }

    // 阶段 C：工具权限校验 + 副作用切批执行 + 统一截断
    List<ToolInvocation> invocations = toolPlanner.bindIdempotencyKeys(state.runId(), reply.toolCalls());
    List<ToolObservation> obsList = toolRegistry.executeBatched(invocations, scope);

    // 阶段 D：按原始 callId 顺序成对写回并持久化 Checkpoint
    for (ToolObservation obs : obsList) {
        state.append(ChatMessage.tool(obs.callId(), obs.toolName(), outputTruncator.truncate(obs.content())));
    }
    checkpointStore.save(state.snapshot());
    return StepOutcome.continueLoop();
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：把“规划模块”误认为必须单独加一个 Planner 模型**
   - **真相**：规划是一种能力与数据结构，不一定需要拆成独立 LLM。对于 3-8 步探索型任务，单模型在主循环内边做边规划（隐式规划）往往比拆 Planner + Executor 更省延迟和 Token；只有步骤明确、跨系统依赖复杂时才引入显式 `Plan` 状态表。
2. **避坑二：同步在主链路里写长期记忆**
   - **真相**：记忆提取通常需要额外 LLM 调用 + 冲突消解 + 向量写入，耗时 1-3 秒。必须放在 `after_turn` 异步执行，否则每轮对话都会卡顿，且提取失败不该影响用户正常拿到回答。
3. **避坑三：工具抛异常直接中断循环或吞掉 `tool_call_id`**
   - **真相**：工具执行失败（超时、400、文件不存在）属于**合法的环境观察（Observation）**，必须包装成带有明确错误码的 `tool` 消息按原 `tool_call_id` 回灌给模型，让模型决定重试、换参数还是向用户澄清。

---

### 八、连续追问与延伸

1. **追问 1**：如果在步骤 B 模型返回了 5 个 `tool_calls`，Runtime 是串行执行还是并发执行？遇到既有读文件又有改文件怎么办？（→ 详见 `K-16`、`G-TOL-01`）
2. **追问 2**：阶段 A 每次都要把历史塞进 `PromptPayload`，随着轮次增多窗口爆了怎么办？如何既压下来又不破坏前缀缓存？（→ 详见 `G-CTX-01`、`G-CTX-03`）
3. **追问 3**：如果跑到第 4 步机器重启了，阶段 D 保存的 `Checkpoint` 里应该存哪些字段，恢复时怎么防止第 3 步的写操作重复执行？（→ 详见 `G-HRN-02`）

---
