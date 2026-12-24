---
id: G-FND-02
tier1: general
project_id: null
module: 01-foundation
subtopic: 端到端数据流与模块职责边界
qtype: 底层原理题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-002
  company: 美团
  role: Agent开发
  round: 一面
  original_phrasing: "选取一个真实问题单，完整描述从Agent接收输入，走完全流程，到产出最终结果的整条链路？"
- note_id: XHS-003
  company: 小红书
  role: Agent开发
  round: 二面
  original_phrasing: "介绍实习 Agent 从输入到返回结果的完整流程。"
- note_id: XHS-006
  company: 字节跳动
  role: Agent开发
  round: 一面
  original_phrasing: "从用户提交任务到输出最终结果，完整执行链路是什么？模型、Runtime 和工具分别负责哪些环节？"
- note_id: XHS-037
  company: 月之暗面（Kimi）
  role: Agent开发
  round: 一面
  original_phrasing: "你说闭环，闭环里谁来决定下一步做什么？规划、记忆、工具调用、执行这几块分别干什么？我不听职责，我说的是它们之间的数据流怎么走？"
chains: []
keeper_status: 已实现
keeper_refs:
- path: keeper/agent/loop/main.py
  note: 主循环编排上下文、模型与工具
- path: keeper/context_engine/assembler.py
  note: 两阶段上下文组装与后置整理
- path: keeper/agent/tools/registry.py
  note: 工具分发、并发控制与结果回灌
tags:
- 端到端链路
- 数据流
- 职责边界
- Agent Runtime
- 状态管理
title: "从用户输入到最终输出，大模型、Agent Runtime、规划/记忆/工具之间的数据流与职责边界如何划分？"
oral_script: |-
  这道题面试官最看重的是**别只背模块名词，要把“控制权谁拿、状态谁存、数据怎么流转”讲成一条闭环链路**。核心原则是：**大模型是无状态的纯决策函数，Agent Runtime 掌握全局控制权与状态真相，记忆和工具都是由 Runtime 统一调度的外部数据与能力提供者**。

  从用户输入到最终输出，完整数据流分六个阶段流转：
  第一，**接入与会话装载**：Runtime 接收用户请求，生成 `trace_id` / `turn_id`，从持久化存储加载当前会话的 `messages` 历史、任务状态机与权限作用域；
  第二，**记忆召回与上下文组装**：Runtime 并行拉取静态系统提示、工具 Schema、跨会话长期记忆（只读注入）和当前工作状态，按 Token 预算拼装成标准请求体 `PromptPayload`，同时保持前缀稳定以吃满 Prompt Cache；
  第三，**模型推理产出决策**：Runtime 把组装好的 `messages + tools` 发给无状态的 LLM，模型结合目标与当前观察，决定是**直接输出最终回答**，还是返回带 `tool_call_id` 的结构化 `tool_calls`；
  第四，**规划校验与工具执行**：Runtime 接管控制权，把 `assistant(tool_calls)` 写入状态，并对每个调用做 Schema 参数校验、权限白名单/人工审批检查和读写并发切批（只读并行、写/外部副作用串行），再去真正执行工具；
  第五，**观察回灌与状态落盘**：工具返回原始结果或异常，Runtime 统一做脱敏、头尾截断，封装为匹配 `tool_call_id` 的 `tool` 消息追加到会话状态并持久化 Checkpoint，然后回到第二步进入下一轮推理；
  第六，**收敛输出与异步沉淀**：当模型不再请求工具或触发护栏上限时，Runtime 流式返回最终答案，并在请求结束后**异步**触发记忆提取、摘要归档与 Trace 指标落库，绝不阻塞主链路延迟。

  边界划清后你会发现：**LLM 绝不直接持有数据库连接、不直接改写记忆、不直接执行代码；所有状态变更、并发安全、失败重试和权限隔离，全部收口在 Runtime 层**。
---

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
