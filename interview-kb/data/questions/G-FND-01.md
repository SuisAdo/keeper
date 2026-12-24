---
id: G-FND-01
tier1: general
project_id: null
module: 01-foundation
subtopic: Agent 核心组成与本质边界
qtype: 基础概念题
difficulty: 基础
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-010
  company: 美团
  role: Agent开发
  round: 一面/二面/三面
  original_phrasing: "【一面】解释一下什么是 Agent 应用，C 端 Agent 应该包含哪些模块？当前 Agent 系统最大的工程挑战是什么？"
- note_id: XHS-014
  company: 快手
  role: Agent岗
  round: 一面
  original_phrasing: "这个项目对你最有挑战的部分；传统后端和 LLM 应用开发的区别"
- note_id: XHS-015
  company: 快手
  role: Agent研发
  round: 一面
  original_phrasing: "什么样的 Agent 算一个好用的 Agent？"
- note_id: XHS-034
  company: 携程
  role: Agent开发
  round: 二面
  original_phrasing: "Agent 开发与传统服务端或后端开发有什么区别？你觉得为什么需要单独设立 Agent 开发岗位？"
- note_id: XHS-036
  company: 联想
  role: AI全栈
  round: 一面
  original_phrasing: "实习经历（OPPO 相册编辑 Agent 项目）中，工作是做 Agent 本身还是支撑 Agent 的 Infra？"
- note_id: XHS-037
  company: 月之暗面（Kimi）
  role: Agent开发
  round: 一面
  original_phrasing: "一个完整 Agent 系统有哪些核心模块？哪些是 Chatbot 也能有的？本质区别到底在哪（一句话说）？"
chains: []
keeper_status: 已实现
keeper_refs:
- path: keeper/agent/loop/main.py
  note: Keeper 感知-规划-执行-反馈闭环主循环
- path: keeper/orchestrator/router.py
  note: 只读路由与状态机控制层
tags:
- Agent定义
- 核心模块
- Chatbot vs Agent
- Workflow vs Agent
- 工程范式
title: "Agent 的核心模块有哪些？Agent 与普通 Chatbot / LLM 应用、固定 Workflow 的本质区别是什么？"
oral_script: |-
  如果用一句话讲清本质区别：**普通 Chatbot 是“单轮或线性多轮文本生成”，固定 Workflow 是“代码写死执行路径的确定性编排”，而 Agent 是“以大模型为决策中枢、在外部环境反馈驱动下自主决定下一步动作并闭环推进直到达成目标的系统”**。

  一个生产级 Agent 通常由六大核心模块构成：
  第一是 **LLM 推理与规划中枢**，负责理解目标、拆解步骤并根据环境反馈动态调整策略；
  第二是 **上下文工程与记忆系统（Context + Memory）**，短期维护当前任务的观察与历史，长期沉淀跨会话的偏好、事实和流程经验；
  第三是 **工具执行层（Tools / MCP / Skills）**，赋予模型读文件、查数据库、调业务 API、跑终端命令的“手脚”；
  第四是 **感知与环境反馈（Observation）**，把报错堆栈、查询结果、单测输出结构化回灌给模型形成闭环；
  第五是 **确定性护栏与运行时（Agent Harness）**，负责状态机持久化、步数/预算限制、读写并发安全、死循环熔断与权限审批；
  第六是 **评测与可观测性（Eval + Trace）**，因为 Agent 输出是非确定性的，必须用全链路轨迹和离线基准衡量效果与成本。

  很多面试官会追问“Chatbot 也能接记忆和知识库，那差别到底在哪？”关键在于**控制权是否交给模型动态迭代**：Chatbot 最多做一次固定 RAG 检索再生成回答，执行路径是单向的；Workflow 虽然可以串多个 LLM 节点和工具，但分支拓扑由工程师预先写死；只有当任务需要“先试探→看报错或真实环境结果→自己换策略再试”的开放式循环时，才是真正的 Agent。这也是为什么需要单独设立 Agent 开发岗——传统后端写的是确定性状态转移，而 Agent 工程的核心挑战是用确定性的 Runtime 边界、上下文治理和评测闭环，去约束概率模型的非确定性行为。
---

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
