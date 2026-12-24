# 03. Agent Harness 设计

## G-HRN-01. 怎么理解 Agent Harness？它与模型能力、Agent Framework（如 LangGraph）的关系和区别是什么？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`进阶` | **独立面经频次**：`14` 篇（华为, 字节跳动, 字节跳动（抖音）, 得物, 快手, 智谱, 理想汽车, 百度, 科大讯飞, 腾讯, 阶跃星辰, 阿里云）
- **Keeper 源码定位**：`keeper/agent/loop/main.py`、`keeper/agent/loop/recovery.py`、`keeper/orchestrator/watchdog.py`、`keeper/orchestrator/worker/worktree_isolation.py`（状态：`已实现`）

### 1～2 分钟面试口播

> **Agent Harness** 直译是“挽具/安全背带”，在 Agent 工程里指的是**包裹在大模型外部、决定模型如何感知环境、安全执行动作、持久化状态、并在出错时被纠正和兜底的那一整套确定性工程外壳**。

如果把大模型比作“高马力但偶尔会失控的引擎”，**Agent Harness 就是底盘、刹车、仪表盘和安全护栏**。同一个基础模型，裸调 API 往往只有 30% 的工程任务通过率，套上高质量 Harness（如 Claude Code、Codex 或 Keeper 的执行外壳）后通过率能直接拉到 70%~80%，原因在于 Harness 承担了五件模型本身干不了的事：
第一，**环境与上下文塑形**：精准组装稳定前缀、动态截断超大工具输出、管理预算与 Prompt Cache；
第二，**动作护栏与权限隔离**：在工具调用前后做白名单检查、沙箱/Worktree 隔离、读写并发控制与人工审批拦截；
第三，**可靠性与状态生命周期**：维护 Checkpoint 断点续跑、取消信号传播、空响应恢复与死循环 Watchdog 熔断；
第四，**硬验证反馈闭环**：把编译器、单测、Linter 的确定性结果喂回给模型，打破模型自我验收假阳性；
第五，**全链路评测与轨迹回放**：把每次推理和工具调用沉淀为可复现、可消融的评测基座（这也是评测语境下 Harness 一词的起源）。

至于它与 **Agent Framework（如 LangGraph、CrewAI、Spring AI）** 的区别：Framework 是**开发期的通用编程抽象层**（提供图状态机、节点封装、Callback 等乐高积木）；而 Harness 是**面向具体运行环境（如代码仓库、终端、浏览器）的完整运行时护栏与验证体系**——你可以用 LangGraph 去搭建一个 Harness，也可以像 Claude Code / Codex / Keeper 那样不用重框架、直接用轻量自研循环构建更贴合缓存和中断语义的 Harness。

### 一、考察点

1. **工程认知深度**：是否真正理解 2025-2026 年头部团队（Anthropic、OpenAI、DeepSeek、字节等）反复强调的“模型能力 × Harness 质量 = 真实 Agent 表现”，而不是停留在写 Prompt 层面。
2. **概念辨析能力**：能否清晰界定 **LLM（概率内核）**、**Tool/MCP（能力接口）**、**Framework（编排抽象库）** 与 **Harness（确定性控制与验证运行时）** 四者的关系。
3. **落地具象化**：能否举出 4-5 个具体的 Harness 工程机制（如沙箱隔离、成对裁剪、死循环检测、空响应恢复、独立验收），说明“提示词之外到底怎么开发 Agent”。

---

### 二、核心概念与设计动机

“Harness”最早源于软件测试（Test Harness：测试夹具，负责准备环境、喂入输入、捕获副作用并断言结果）。在 Agent 领域兴起，源于两个残酷的工程现实：

1. **单靠堆 Prompt 无法保证生产可靠性**：你在 System Prompt 里写十遍“绝对不要删库、不要陷入死循环、不要编造测试通过”，模型依然有 1%~5% 的概率违背指令；而 1% 的失败率在 10 步任务里会放大成近 10% 的故障率。
2. **模型与环境之间存在巨大的协议与状态鸿沟**：大模型只会吐 Token，不会管理文件锁、Git 分支、子进程僵尸回收、TCP 超时、断点快照和并发竞态。

因此，工程界把**“所有不能指望模型自觉、必须靠确定性代码硬保障的系统能力”**统称为 **Agent Harness**。

---

### 三、底层实现原理

从洋葱分层模型看，模型位于最内层，Framework 是可选的编排骨架，而 Harness 则是覆盖感知、执行、验证、恢复全生命周期的确定性控制壳：

```mermaid
flowchart TB
    subgraph Outer["Agent Harness（确定性运行时外壳与护栏）"]
        direction TB
        H1["1. 上下文塑形层：稳定前缀 / 预算压缩 / 输出头尾截断"]
        H2["2. 执行与安全护栏：权限白名单 / 读写并发切批 / Sandbox & Worktree"]
        H3["3. 可靠性控制面：Checkpoint 持久化 / Cancel 传播 / Watchdog 死循环熔断"]
        H4["4. 确定性验证闭环：单测 / 编译 / Lint / 独立基线验真"]
        H5["5. 可观测与评测夹具：Trajectory Trace / Benchmark 回放"]

        subgraph Mid["Agent Orchestration / Framework（可选编排抽象，如 LangGraph / 自研 Loop）"]
            Loop["状态流转 / 路由 / 多 Agent 调度"]
            subgraph Core["LLM Core（概率推理引擎）"]
                Model["无状态模型：输入 Context -> 输出 Thought / ToolCalls"]
            end
            Loop <--> Model
        end

        H1 --> Loop
        Loop <--> H2
        H3 -. "监控 / 恢复 / 中断" .-> Loop
        H2 --> H4
        H4 -- "真实报错回灌" --> H1
        H3 -.-> H5
    end
```

为什么说好的 Harness（包括 DeepSeek/Anthropic/Codex 等公开架构实践）能把模型能力放大数倍？核心在于三条底层原理：
1. **错误前置拦截 + 可消费反馈**：参数错、路径越界、命令超时都在 Harness 层拦截并转译成模型看得懂的纠错提示，把“系统崩溃”转化为“模型下轮自愈”。
2. **认知减负（Cognitive Offloading）**：把“记住历史约束、防止超出窗口、检查单测是否真过、切换分支防覆盖”这些机械负担从模型注意力里剥离出来，交给确定性状态机和账本维护，让模型把全部注意力集中在核心推理上。
3. **与模型进化正交（Model-Agnostic Leverage）**：当底层模型从弱变强时，臃肿的硬编码 Prompt 技巧往往失效，但**隔离沙箱、确定性验证器、Checkpoint 恢复、Trace 评测**这些 Harness 底座会持续复利。

---

### 四、具体业务实例推演

对比 **“裸调 LLM + 简单工具循环”** vs **“带完整 Harness 的 Coding Agent（如 Keeper）”** 处理同一任务：*“重构订单模块的折扣计算逻辑，并在多轮需求变更后提交通过测试的改动”*。

- **无 Harness 裸循环**：
  1. 模型直接在主工作目录改文件，另一个并发任务同时改了同一文件，代码直接互相覆盖；
  2. 跑全量测试吐出 8 万字日志，塞进上下文直接触发 API 400 超窗崩掉；
  3. 某步模型只输出了 `<thinking>` 没输出正文也没调工具，循环误以为“完成了”提前退出；
  4. 模型自己口头宣称“已修改并测试通过”，实际只跑了 mock 测试，合入主干直接线上报错。
- **有完整 Harness（以 Keeper 实装机制为例）**：
  1. **环境隔离**：`worktree_isolation.py` 为每个修码 Worker 分配独立 Git Worktree，验收时另起干净基线 Worktree 打 Patch 重跑测试，物理隔离并发写冲突与自验收假阳性；
  2. **异常自愈**：`recovery.py` 识别“仅输出思考未输出正文”的空响应，按有上限的恢复策略引导续写，不提前误退出；
  3. **偏航与死循环熔断**：`watchdog.py` 持续巡检任务活跃度与目标偏航，卡死或无限重复时硬中断告警；
  4. **上下文与工具护栏**：`shell.py` 强制头尾截断超长输出、`history_trimmer.py` 成对裁剪防 400、`registry.py` 按副作用切批实现只读并发/写串行。

---

### 五、方案对比与设计取舍

| 对比维度 | 基础大模型能力（LLM） | Agent Framework（如 LangGraph / Spring AI） | Agent Harness（运行时护栏与夹具） |
| :--- | :--- | :--- | :--- |
| **本质定位** | 概率推理与生成引擎 | 开发期编排抽象与组件库 | 面向真实任务的生产运行时与确定性外壳 |
| **核心产出** | Token 序列、结构化意图 | 图/链定义、节点回调、标准接口 | 安全执行环境、状态一致恢复、硬验证与评测闭环 |
| **是否可替换** | 可按成本/场景热切换模型 | 可选（可用框架，也可自研轻量循环） | **生产不可缺**，直接决定上线可靠度下限 |
| **关注焦点** | 推理深度、指令遵循、工具调用准确率 | 状态图语法、多模型适配、插件生态 | 沙箱/Worktree、缓存命中、截断防 400、熔断、断点续跑 |
| **演进方向** | 更强泛化、更长上下文、原生推理 | 更低样板代码、兼容 MCP/A2A 标准 | 更薄的启发式规则 + 更硬的确定性环境验证与观测 |

**架构取舍建议（“薄编排、厚护栏”）**：
- **别把业务推理逻辑硬编码进过重的框架胶水里**（随着模型变强，复杂的固定反思/规划套壳反而拖慢速度和破坏缓存）；
- **把工程投入重压在 Harness 硬底座上**：沙箱隔离、权限控制、确定性验收、Checkpoint 恢复、Trace 回放与 Benchmark 回归——这些能力永远不会因为新模型发布而过时。

---

### 六、工程实现

下面用 Java 展示一个可插拔的 **Harness 拦截链（Hook Pipeline）** 设计——类似 Claude Code / Keeper 的 `PreTool / PostTool / PostTurn` 护栏机制，把安全、预算、熔断与验证完全解耦在主循环之外：

```java
public interface AgentHarnessHook {
    default HookDecision beforeLlmCall(RunContext ctx, PromptPayload payload) { return HookDecision.allow(); }
    default HookDecision beforeToolCall(RunContext ctx, ToolInvocation call) { return HookDecision.allow(); }
    default ToolObservation afterToolCall(RunContext ctx, ToolInvocation call, ToolObservation obs) { return obs; }
    default VerifyResult beforeFinalDeliver(RunContext ctx, DraftAnswer draft) { return VerifyResult.pass(); }
}

// 组合护栏：按顺序叠加权限拦截、死循环检测、输出截断与独立验收
public class CompositeHarness {
    private final List<AgentHarnessHook> hooks;

    public ToolObservation guardedExecute(RunContext ctx, ToolInvocation call, ToolExecutor executor) {
        // 1. Pre-Tool 硬拦截（权限白名单 / 路径越界 / 高危命令人工审批）
        for (AgentHarnessHook hook : hooks) {
            HookDecision d = hook.beforeToolCall(ctx, call);
            if (!d.isAllowed()) {
                return ToolObservation.blocked(call.callId(), d.reasonForModel());
            }
        }
        // 2. 真实执行（带超时与沙箱隔离）
        ToolObservation obs = executor.executeInSandbox(call, ctx.cancelToken());
        // 3. Post-Tool 塑形（脱敏 / 头尾截断 / 死循环指纹记账）
        for (AgentHarnessHook hook : hooks) {
            obs = hook.afterToolCall(ctx, call, obs);
        }
        return obs;
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **误区一：“把 Harness 等同于 Prompt Engineering 或 LangGraph 框架”**
   - **纠偏**：Prompt 是对概率模型的“软建议”，Framework 是“写代码的脚手架”，Harness 是保证系统在最坏情况下也不会失控的“硬约束 + 真环境 + 硬验证”。
2. **误区二：“Harness 越复杂越好，加十几层 LLM 审批和反思节点”**
   - **纠偏**：那是“过度编排（Over-orchestration）”，不是好 Harness。优秀的 Harness 应该遵守 **Bitter Lesson 原则**：把能由强模型灵活处理的部分留给简洁的 Loop，把必须 100% 确定性的部分（权限、沙箱、单测、截断、Checkpoint、限额）用极简硬代码锁死。
3. **误区三：“只在开发完再补 Harness”**
   - **纠偏**：Trace 录制、权限隔离和评测夹具必须从 Day 1 搭建，否则后期连 Badcase 为什么失败都复现不出来。

---

### 八、连续追问与延伸

1. **追问 1**：Harness 里最硬核的一块是长任务状态持久化——如果任务跑一半进程崩了或用户关了页面，Checkpoint 怎么断点续跑并防状态不一致？（→ 详见 `G-HRN-02`）
2. **追问 2**：Harness 如何检测 Agent 陷入死循环，特别是“每次微调参数但本质在原地打转”的语义循环？（→ 详见 `G-SEC-01`）
3. **追问 3**：面对 LangGraph、Spring AI Alibaba 和自研 Harness，实际落地时如何做技术选型？（→ 详见 `G-FRM-01`）

---

## G-HRN-02. 长任务执行中途崩溃或用户关闭页面，如何通过 Checkpoint 实现断点续跑与恢复后的状态一致性保障？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`7` 篇（字节跳动（剪映 CapCut）, 小米, 小红书, 月之暗面（Kimi）, 百度, 美团, 阿里云）
- **Keeper 源码定位**：`keeper/agent/loop/checkpoint.py`、`keeper/orchestrator/store.py`、`keeper/orchestrator/watchdog.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这道题的核心难点不在“把消息存进数据库”，而在于**“区分前端断开与后端崩溃”、“保证状态落盘的原子性”以及“解决恢复后外部世界副作用已发生但本地没记账的状态不一致”**。

首先要把**两种中断拆开处理**：
第一类是**用户关页面/断网**。长任务绝对不能绑在前端 HTTP/SSE 连接生命周期上，必须把“任务执行”与“流式推送”解耦——后端 Worker 在后台继续跑，把每步事件追加到持久化事件流（Redis Stream / DB Event Log，带单调递增 `seq_id`）。用户重连后带 `last_seq_id` 拉取增量事件回看，任务完成则走站内信/飞书/短信异步通知。
第二类是**后端进程崩溃/重启**。我们在每个**稳定边界（Super-step / 回合边界）**落持久化 Checkpoint，内容包含五部分：`run_id` 与当前状态机节点、完整 `messages` 历史（严格满足 `assistant/tool` 成对）、显式规划进度与未决约束、工具调用账本（含 `tool_call_id` 与幂等键），以及文件/工作区版本引用（比如 Git commit SHA 或对象存储快照）。单机场景可用 SQLite WAL + 事务（像 Keeper 的 `store.py` 和 `checkpoint.py`），分布式集群则用 PostgreSQL/MySQL 存状态元数据 + Redis 租约锁 + OSS 存大产物。

最关键的是面试官必追问的：**“如果在工具刚执行完写操作（比如发了退款或改了文件）、Checkpoint 还没来得及写入时进程崩了，恢复后状态不一致怎么办？”**
工程上有四道防线：
1. **状态机两阶段记账（WAL / Intent Log）**：调任何有副作用的工具前，先把 `tool_call_id + idempotency_key + status=PENDING` 落盘，再调外部工具，成功后更新为 `SUCCEEDED`；
2. **下游幂等键防重放**：恢复扫描到 `PENDING` 的写调用，带着同一个 `idempotency_key` 向外部系统反查状态（Reconcile）或幂等重试，避免重复扣款/重复发工单；
3. **只读重算、写操作对账**：纯只读工具直接安全重跑；本地代码改动通过 Git Worktree / `CheckpointService` 的 commit SHA 校验工作区脏状态，不一致则 `git reset` 回退到上一个完整 Checkpoint 再续跑；
4. **单写者防脑裂**：重启拉起前用乐观锁版本号（`fencing_token`）或分布式租约，确保旧僵尸 Worker 不会和新恢复的 Worker 同时写同一任务。

### 一、考察点

1. **前后端解耦架构意识**：能否立刻反应出“关页面 ≠ 任务中止”，用异步任务执行 + `seq_id` 断点续传事件流解决回看与通知问题。
2. **Checkpoint 数据模型完整度**：是否清楚不能只存一段聊天记录，还必须存**状态机阶段、工作区快照、工具执行账本、预算计数和租约版本**。
3. **分布式一致性硬功底**：遇到“工具成功了但 Checkpoint 没写盘”这一经典崩溃窗口（Crash Window），能否给出 **Intent Log（预写意图日志）+ 幂等键 + 外部状态反查对账（Reconciliation）+ Fencing Token** 的完整后端级解法。

---

### 二、核心概念与设计动机

传统短请求 API 崩了只需客户端重试；但一个 Agent 长任务可能执行 5~30 分钟、调用几十次大模型和十几个外部工具、改写多个代码文件。如果缺乏 Checkpoint 与恢复机制，会带来灾难后果：

1. **重跑成本极高**：第 18 步崩溃后从第 1 步重跑，不仅浪费前面十几万 Token 和几分钟时间，还因为 LLM 概率性导致后半段行为漂移。
2. **破坏消息结构导致 400**：如果崩溃在“已写入 `assistant(tool_calls)`，但 3 个工具只写回 2 个 `tool` 结果”的中间态，重启直接把残缺历史发给模型，API 会立刻报 `tool_call_id mismatch (400)`。
3. **重复副作用事故**：写文件、发邮件、建工单、发起支付等非幂等操作如果在恢复时无脑重放，会直接造成线上资损或重复发消息。

---

### 三、底层实现原理

完整的 Checkpoint 写入、客户端重连回看与崩溃恢复对账机制如下：

```mermaid
sequenceDiagram
    autonumber
    participant C as 前端 / 渠道
    participant GW as Gateway (SSE/WS)
    participant W as Worker Runtime
    participant DB as Checkpoint DB (WAL/PG)
    participant EXT as 外部业务系统 / Worktree

    C->>GW: 发起长任务 (run_id)
    GW->>W: 投递异步任务 (解耦前端连接)

    rect rgb(240, 248, 255)
        Note over W,EXT: 单步两阶段持久化 (防崩溃窗口状态不一致)
        W->>DB: 1. TX Begin: 写 AssistantMsg + ToolIntent(call_id, idempotency_key, PENDING)
        W->>EXT: 2. 执行工具 (携带 idempotency_key)
        Note right of C: 此时用户关闭页面 (SSE断开，Worker照常执行)
        EXT-->>W: 3. 返回结果 / 副作用已完成
        W->>DB: 4. TX Commit: 更新 ToolIntent=DONE + 写 ToolMsg + 追加 Event(seq=42)
    end

    Note over W: 假设进程在步骤 3 后、步骤 4 前突然崩溃!

    W->>DB: 5. 新 Worker 抢占租约 (fencing_token+1) & 加载最新 Checkpoint
    DB-->>W: 发现 call_id 处于 PENDING 悬挂态
    W->>EXT: 6. Reconcile 对账: 按 idempotency_key 查询结果 或 回滚 Worktree
    EXT-->>W: 返回已成功的结果 (避免重复执行)
    W->>DB: 7. 补齐 ToolMsg & 推进状态机继续第 N+1 步

    C->>GW: 8. 用户重新打开页面 (带 last_seq_id=30)
    GW->>DB: 拉取 seq > 30 的历史事件并无缝衔接实时流
    GW-->>C: 回放缺失步骤 + 继续流式展示
```

四个核心技术支柱：
1. **原子提交边界（Super-step Boundary）**：Checkpoint 必须在“一组 `assistant(tool_calls)` + 全部对应 `tool` 返回”完整闭合后推进版本号；恢复时如果遇到悬挂的 `PENDING` 调用，先对账补齐或整组回滚，绝不把半截历史喂给 LLM。
2. **外部状态对账（Reconciliation）策略分级**：
   - **纯只读工具**（查日志、读文件）：直接重放，无副作用；
   - **支持幂等键的写 API**（下单、发通知、建工单）：携带确定性 `idempotency_key = sha256(run_id + step_no + call_id)` 先查状态再决定是否重试；
   - **本地文件系统/代码修改**：用 Git 影子提交（Commit SHA）校验当前工作区，若崩溃留下半改脏文件，强制 `git reset --hard <last_checkpoint_sha>` 回到干净基线重做该步；
   - **不支持幂等的不可逆外部写操作**（如无幂等接口的第三方发短信）：标记 `UNCERTAIN_SIDE_EFFECT`，挂起任务转人工确认（HITL），宁可暂停绝不盲目重发。
3. **执行与推送解耦（Event Log + Cursor）**：所有思考流、工具进度卡片以 append-only 事件日志落盘，附带单调 `seq_id`。用户断网重连直接从 `last_seq_id` 续播；离线状态下任务结束由 Notification Service 触发推送。
4. **单写者防脑裂（Lease + Fencing Token）**：Worker 持有带 TTL 的租约并定期续约心跳，每次写 Checkpoint 时数据库校验 `WHERE run_id = ? AND lease_epoch = ?`，彻底防止假死旧进程苏醒后覆盖新进程状态。

---

### 四、具体业务实例推演

以 **“Coding Agent 正在帮用户排查并修复 5 个模块的单元测试，跑到第 8 步时用户合上笔记本，同时后端容器因 OOM 重启”** 为例：

1. **用户合上电脑**：SSE 连接断开，但后台 Worker 进程独立运行，第 6、7 步结果照常写入事件表（`seq=61..75`）。
2. **第 8 步容器 OOM 重启**：第 8 步刚改完 `OrderService.java` 并准备跑 `pytest`，还没来得及提交第 8 步 Checkpoint。
3. **重启自愈（对应 Keeper 的恢复链路）**：
   - 新进程启动执行 `recover_on_startup()`（参考 `keeper/orchestrator/watchdog.py` 与 `keeper/orchestrator/store.py`），从 SQLite WAL 扫出处于 `RUNNING` 但租约过期的工单；
   - 读取上一次完整提交的 Checkpoint（Step 7）以及对应的 Git 影子快照 SHA（参考 `keeper/agent/loop/checkpoint.py`）；
   - 对比发现工作区有第 8 步留下的未提交脏改动，直接恢复到 Step 7 的干净快照，丢弃残缺的 Step 8 悬挂意图，从 Step 8 重新推理执行（前 7 步的 3 分钟探索和全部历史上下文完整复用，无需从头跑）。
4. **用户半小时后打开网页**：客户端携带本地最后收到的 `seq=60` 发起重连，后端先推送 `seq=61..92` 的压缩回放事件（含“系统已于 14:22 从 Step 7 自动恢复”提示），随后推送最终验收通过的 PR 链接和变更摘要。

---

### 五、方案对比与设计取舍

| 持久化与恢复方案 | 状态粒度 | 一致性保障 | 吞吐与扩展性 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- |
| **内存状态（无 Checkpoint）** | 无 | 崩溃即全丢 | 最高 | 短对话 Chatbot（< 10s） |
| **SQLite WAL + Git 影子快照（单机）** | 回合级 + 文件级 | 强 ACID，本地文件可精确回滚 | 单机高并发够用，不支持跨机漂移 | 本地 Coding Agent / 个人工作站（如 Keeper 当前方案） |
| **PG/MySQL 状态表 + Redis 租约 + OSS 产物** | 工具意图级（WAL）+ 回合级 | 强一致 + Fencing 防脑裂 + 外部对账 | 支持多副本水平扩展、故障自动漂移 | 企业级多租户云端 Agent 平台 |
| **Durable Execution 引擎（Temporal / DBOS）** | 代码级确定性重放（Event Sourcing） | 极强，天然支持跨天长任务与定时器 | 极高，但引入新基础设施与代码约束 | 超长周期跨天审批/金融级业务 Agent |

---

### 六、工程实现

下面给出 **数据库核心表结构（PG/MySQL 通用）** 与 **Java 恢复对账核心逻辑**：

```sql
-- 1. Agent 运行快照表（带租约纪元防脑裂）
CREATE TABLE agent_run_checkpoint (
    run_id           VARCHAR(64) PRIMARY KEY,
    session_id       VARCHAR(64) NOT NULL,
    status           VARCHAR(32) NOT NULL, -- RUNNING / PAUSED_HITL / COMPLETED / FAILED
    step_no          INT NOT NULL DEFAULT 0,
    lease_owner      VARCHAR(64),
    lease_epoch      BIGINT NOT NULL DEFAULT 1,
    lease_expire_at  TIMESTAMP,
    messages_oss_uri VARCHAR(512) NOT NULL, -- 大体积历史存对象存储，库内仅存指针与摘要
    workspace_sha    VARCHAR(64),           -- 代码/文件快照版本号
    plan_json        JSONB,
    updated_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. 工具调用预写意图账本（两阶段防重复副作用）
CREATE TABLE agent_tool_intent (
    idempotency_key  VARCHAR(128) PRIMARY KEY, -- sha256(run_id:step_no:call_id)
    run_id           VARCHAR(64) NOT NULL,
    step_no          INT NOT NULL,
    call_id          VARCHAR(64) NOT NULL,
    tool_name        VARCHAR(128) NOT NULL,
    effect_type      VARCHAR(16) NOT NULL,     -- READ_ONLY / IDEMPOTENT_WRITE / IRREVERSIBLE
    state            VARCHAR(16) NOT NULL,     -- PENDING / SUCCEEDED / FAILED / UNCERTAIN
    result_summary   TEXT,
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

```java
// 崩溃恢复对账逻辑（扫描悬挂的 PENDING 工具调用）
public ResumePlan reconcilePendingIntents(RunCheckpoint cp, List<ToolIntent> pendingList) {
    // 1. 若本地工作区版本与 Checkpoint 不一致，先回滚脏文件到干净基线
    if (cp.workspaceSha() != null && !workspaceService.isCleanAt(cp.workspaceSha())) {
        workspaceService.resetHard(cp.workspaceSha());
    }

    List<ToolObservation> recoveredObs = new ArrayList<>();
    for (ToolIntent intent : pendingList) {
        switch (intent.effectType()) {
            case READ_ONLY -> {
                // 只读工具安全重跑
                recoveredObs.add(toolExecutor.reExecuteReadOnly(intent));
            }
            case IDEMPOTENT_WRITE -> {
                // 带同一幂等键先向外部系统反查是否已生效，未生效再重放
                Optional<ToolObservation> existing = toolExecutor.queryByIdempotencyKey(intent);
                recoveredObs.add(existing.orElseGet(() -> toolExecutor.executeWithKey(intent)));
            }
            case IRREVERSIBLE -> {
                // 不可逆且无幂等接口：绝不盲目重跑，挂起转人工确认
                intentRepo.markUncertain(intent.idempotencyKey());
                return ResumePlan.pauseForHuman(intent, "检测到崩溃前存在不可逆写操作，请确认是否已执行");
            }
        }
    }
    return ResumePlan.continueFrom(cp, recoveredObs);
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：把整个几十 MB 的 `messages` JSON 每次覆盖写进 MySQL 单行字段**
   - **后果**：引发严重的写放大、主从同步延迟和行锁争用。
   - **正确做法**：采用 **Append-only 消息表** 或 **大文本落 OSS/对象存储 + DB 只存 URI 与元数据**。
2. **避坑二：只存了 LLM 对话历史，没存“外部环境版本”**
   - **后果**：恢复时模型以为自己已经改过文件 A，但容器重启后本地临时盘已被清空，导致后续步骤全线错乱。
   - **正确做法**：Checkpoint 必须把**认知状态（Messages/Plan）**与**环境状态（Worktree SHA / 容器快照 / 数据库游标）**绑定在同一个版本里。
3. **避坑三：崩溃恢复时没有 Fencing Token，引发双写脑裂**
   - **后果**：原 Worker 只是 Full GC 卡顿 30 秒，并不是真挂；新 Worker 接管后，旧 Worker 醒来继续调工具并覆写 Checkpoint。
   - **正确做法**：所有状态更新和关键工具执行必须校验递增的 `lease_epoch`。

---

### 八、连续追问与延伸

1. **追问 1**：长任务跑一半不是崩溃，而是**用户主动点击“停止”按钮**，取消信号怎么跨层传播给正在流式输出的 LLM 和运行中的子进程工具？已经改一半的文件怎么办？（→ 详见 `K-21`）
2. **追问 2**：如果后端是高并发多副本部署（Server-Worker 架构），如何做 Leader 选举和防网络分区脑裂？（→ 详见 `G-BKD-01`、`SD-09`）
3. **追问 3**：恢复长任务时，历史对话已经快撑爆模型上下文窗口，加载历史 Checkpoint 时怎么按预算组装与压缩？（→ 详见 `G-CTX-01`、`G-CTX-02`）

---

## G-HRN-03. Agent 自进化 / 自迭代系统应该怎么分层设计？Harness 调优与后训练（SFT/RL）的边界在哪？

- **来源类型**：`真实面经归纳题` | **题型**：`技术对比题` | **难度**：`深入` | **独立面经频次**：`6` 篇（华为（2012实验室）, 联想, 腾讯, 腾讯元宝, 通义千问（阿里）, 阿里云）

### 1～2 分钟面试口播

> 工程上谈 Agent 自进化，绝不能让线上 Agent 不经审批直接改自己的提示词、代码或 Skill，否则很容易发生“越改越偏”的模型漂移甚至安全投毒。 我一般把自迭代拆成四层，按“成本从低到高、风险从可控到高”推进：第一层是记忆与知识沉淀（低风险，写入需准入过滤和冲突消解）；第二层是 Skill 与 Prompt 迭代（从真实成功/失败轨迹离线聚类提炼候选，必须过冻结 Benchmark 回归且不掉通过率后灰度发布）；第三层是 Harness 与工具代码迭代（补确定性护栏、Schema 校验与单测）；第四层才是模型后训练（SFT 学稳定格式与领域工具调用，RL/DPO 在可验证奖励环境下优化多步长程规划）。 同时要坦诚边界：我自己的 Keeper 项目目前只做了静态受控 Skill 按需加载与离线评测门控，还没有做线上自动提炼 Skill 自进化的闭环。

### 一、考察点

1. **工程克制力**：是否把“自进化”吹成魔法，能否讲清必须有**离线评测门控 + 人类审批 + 可回滚版本**。
2. **分层归因能力**：遇到 Bad Case 知道应该改哪一层（改 Prompt/Skill、改 Harness 代码、还是上 SFT/RL）。
3. **诚实边界**：明确区分自己项目“已实现”与“未来演进方向”。

---

### 二、Agent 四层自迭代飞轮

```mermaid
flowchart TB
    T["线上/离线执行轨迹\n(成功 + 失败 Badcase)"] --> C["轨迹清洗与聚类归因"]
    C --> L1["第 1 层：Memory / 知识库\n(低成本 · 实时准入过滤)"]
    C --> L2["第 2 层：Prompt / Skill 资产\n(中成本 · 离线提炼 + 候选审查)"]
    C --> L3["第 3 层：Harness / 工具代码\n(中成本 · 确定性校验与护栏补丁)"]
    C --> L4["第 4 层：模型 SFT / RL\n(高成本 · 格式/规划分布优化)"]
    L1 & L2 & L3 & L4 --> GATE["冻结 Benchmark 回归门控\n(pass^k 不降 · 成本不升 · 安全零回退)"]
    GATE -->|"通过 + 人工审批"| REL["灰度发布与版本可回滚"]
```

---

### 三、Harness 调优 vs SFT vs RL 选型边界

| 手段 | 解决什么问题 | 典型成本 | 核心风险 |
| :--- | :--- | :--- | :--- |
| **Memory / 知识更新** | 领域新事实、用户偏好变化 | 极低 | 脏数据污染、旧记忆冲突 |
| **Skill / Prompt 迭代** | 流程规范、输出口径、领域 SOP | 低 | 过拟合单条 Badcase、Prompt 越堆越长 |
| **Harness 代码调优** | 权限、重试、死循环、并发、状态一致性 | 中 | 改动需发版、不能代替模型理解力 |
| **SFT（监督微调）** | 稳定工具调用格式、特定风格、蒸馏强模型 | 高 | 泛化退化、数据标注质量依赖极高 |
| **RL（强化学习）** | 存在可靠 Verifier 的长程探索与多步规划 | 极高 | Reward Hacking（如刷无意义工具调用） |

---

### 四、影响自进化成败的 4 个核心因素

1. **反馈信号可靠性（Verifier 质量）**：没有客观单测/规则验证器，靠同源模型自评会导致“自我感觉越来越好，实际越跑越歪”。
2. **数据多样性与防过拟合**：保留 Holdout 冻结测试集，防止候选 Skill 只修好了眼前一条 Badcase 却打挂十条老用例。
3. **版本隔离与快速回滚**：任何新 Skill/Prompt 均采用不可变版本号与 A/B 灰度，指标跌破阈值自动回切。
4. **合规与安全边界**：金融、代码库、生产运维场景严禁无审核自动上线自演化脚本。

---

### 五、Keeper 诚实边界说明

- **未实现**：Keeper **不包含**从历史成功轨迹自动提炼新 Skill 并在线自进化的闭环；当前 Skill 为受控目录中的静态手册按需加载。
- **已实现前置基础**：已具备全链路 Trace 采集与 `benchmarks/keeperbench/harness.py` 冻结配置质量门控，为未来离线受控演化提供验证基座。

---

## G-HRN-04. 两个用户并发输入相同查询时如何保障 Agent 结果一致性？全链路可插拔 Hooks/Extension 架构与“分层自愈 + 全局超时”容错机制如何设计？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`7` 篇（字节跳动, 字节跳动（剪映 CapCut）, 快手, 网易互娱, 美团, 通义千问（阿里）, 阶跃星辰）
- **Keeper 源码定位**：`keeper/agent/loop/main.py`、`keeper/orchestrator/watchdog.py`（状态：`综合`）

### 1～2 分钟面试口播

> 这道题其实串联了生产级 Agent Harness 最关键的三个工程支柱：**结果一致性、架构可扩展性、以及无人工打扰的分层自愈**。

第一，针对“**两个 QA 同时输入相同查询，Agent 给出的报告是否一致？外部环境变了怎么办？**”：要诚实且专业地回答——**默认情况下绝不会 100% 字面一致**，原因来自两层非确定性：一是**模型侧**（即便 `temperature=0`，GPU 批处理浮点误差仍会引起偶发分叉）；二是更致命的**外部世界漂移**（两人在 T1/T2 查接口时数据库记录、代码分支、测试环境依赖或检索索引已经变了）。工程上保证业务一致性有四板斧：① **业务结论结构化收敛**（通过 JSON Schema + 确定性规则引擎收口核心字段，保证“措辞可微调但核心结论/通过率/风险项 100% 稳定”）；② **执行快照锁定（Snapshot Pinning）**（任务启动瞬间固定 Git Commit SHA、知识库版本号、环境配置和请求时间戳，杜绝跑一半环境飘移）；③ **并发同参请求折叠（Singleflight / 语义结果缓存）**（同租户同版本快照下的相同只读查询命中短期缓存或合并单飞，既省钱又保证两个人拿到同一份报告）；④ **确定性计算外置**（统计、对比、公式核算全部交给代码/SQL 工具，绝不让 LLM 心算）。

第二，针对“**全链路可插拔架构与事件广播/Hooks 扩展机制**”：核心思想是把 Agent Runtime 做成**微内核 + 生命周期钩子（Lifecycle Hooks）+ 事件总线（Event Bus）**。内核只管不可变的最小循环，把 `before_turn / before_llm / after_llm / before_tool / after_tool / on_error / on_compact` 等标准钩子暴露出来；权限拦截、密钥脱敏、Tracing 埋点、循环熔断、流式推送、外部插件全部作为独立 **Extension** 注册到对应 Hook 点。好处是业务方无需改内核一行代码即可热插拔新能力，测试时也能按需做单模块消融实验。

第三，针对“**如何让 Agent 失败后尽量自行恢复，而不动不动弹给用户审批？以及 5 分钟全局超时怎么控？**”：设计**三级分层自愈漏斗 + 统一的 `DeadlineContext`**：
- **L1 基础设施瞬态错误（429/502/网络抖动）**：由工具网关静默指数退避重试，**完全不惊动 LLM 也不打扰用户**；
- **L2 语义/参数/测试失败（参数缺字段、SQL 语法错、单测报错）**：把脱敏且结构化的报错摘要（含错误码、失败原因和修复建议）作为 Observation 回灌给模型，让模型在预算上限内自主反思纠偏（Self-Correction）；
- **L3 不可逆/越权/预算耗尽**：仅在触及高危写边界或连续自愈失败达阈值时，才升级为 Human-in-the-Loop；
- **全局 5 分钟超时与局部节点重试分工**：由**外层调度器（Orchestrator）**维护全局 `deadline_at = start + 300s` 并向下透传剩余预算 `remaining_ms`；单个节点重试前先校验 `remaining_ms > min_needed`，超时由调度器统一触发 `CancelToken` 中断所有在途协程与子进程，避免局部节点无限重试撑破全局 SLA。

### 一、考察点

1. **生产一致性工程思维**：不止停留在“设 `temperature=0`”，而能识别出**外部环境状态漂移**和**并发同参查询**才是业务报告不一致的主因。
2. **微内核与插件化架构设计**：能否讲清楚 Hooks（同步拦截可改写/阻断）与 Event Bus（异步广播用于观测/推送）的区别及如何实现全链路可插拔。
3. **自愈与人工介入的体验平衡**：既避免“遇错就抛给用户点审批”的糟糕体验，又避免“无限盲目自愈烧穿预算”，同时厘清全局超时与局部重试的归属组件。

---

### 二、底层原理与架构设计

```mermaid
flowchart TB
    Req["并发请求 (QA-1 / QA-2)"] --> SF["1. 一致性网关<br/>Snapshot Pinning (固定 Commit/版本/参数)<br/>+ Singleflight 并发折叠 / 短时结果缓存"]
    SF --> Kernel["2. 微内核 Agent Loop (携带全局 DeadlineContext)"]

    subgraph Hooks["全链路可插拔 Lifecycle Hooks (同步管道 · 可改写/拦截)"]
        H1["before_llm: 上下文裁剪/注入"]
        H2["before_tool: 权限校验/参数规范化"]
        H3["after_tool: 脱敏/超长截断/格式检查"]
    end

    subgraph Bus["异步事件广播 Event Bus (非阻塞 · 解耦订阅)"]
        E1["Tracing / Metrics 埋点扩展"]
        E2["SSE / 飞书卡片进度推送扩展"]
        E3["Watchdog 预算与全局超时监控"]
    end

    Kernel <--> Hooks
    Kernel -. "emit(event)" .-> Bus

    Kernel --> Err{"工具/节点执行异常"}
    Err -- "L1: 429/502/网络抖动" --> R1["网关静默指数退避重试<br/>(校验 remaining_ms > 0 · 不消耗 LLM 轮次)"]
    Err -- "L2: 参数错/SQL错/单测失败" --> R2["结构化错误 Observation 回灌 LLM<br/>自主反思纠偏 (受 max_self_heal 限制)"]
    Err -- "L3: 越权/高危写/耗尽预算" --> R3["优雅熔断并升级 HITL<br/>附带已尝试轨迹供人工一键接管"]
    R1 & R2 --> Kernel
```

#### 1. Hooks（拦截器）与 Event Bus（事件广播）的核心区别
很多候选人把两者混为一谈，阶跃星辰/网易互娱面试官常深挖这里：
- **Lifecycle Hooks（同步洋葱模型 / 中间件）**：处于主执行热路径上，**有序执行、允许修改输入输出、允许短路阻断**。适合做 Pre-tool 权限拦截、Post-tool 密钥脱敏、上下文压缩钩子、结构化输出校验。必须严控单钩子耗时并配异常隔离策略（安全钩子 Fail-Closed，非关键增强钩子 Fail-Open）。
- **Event Bus（异步发布/订阅广播）**：**只读旁路、非阻塞、订阅者之间互不知晓**。适合做 OpenTelemetry Trace 上报、Token 计费统计、前端 SSE 进度流、飞书心跳更新、Badcase 异步采样。即使某个订阅 Extension 崩溃，绝不拖垮主推理循环。

#### 2. 全局 5 分钟超时 vs 节点重试：到底谁触发、在哪触发？
还原 **字节剪映二面（`XHS-047`）** 核心考点：
1. **全局超时（Task-level Deadline）归外层 Orchestrator / Watchdog 管**：任务创建时写死绝对时间戳 `deadline_at = now + 300s`，同时挂一个定时扫描/异步 `asyncio.wait_for`（Java `CompletableFuture.orTimeout` / 时间轮）；每次派发节点或调用下游 API，必须用 `node_timeout = min(node_default_timeout, deadline_at - now)` 向下传递真实剩余预算（类似 gRPC Deadline Propagation）。
2. **节点级重试（Node-level Retry）归 Executor / Tool Gateway 管**：仅对幂等读操作或瞬态网络错误生效，且每次退避重试前必须先检查 `now + backoff < deadline_at`——一旦剩余时间不足，立刻放弃重试并向上返回 `DEADLINE_EXCEEDED`。
3. **禁止盲目把重试全交给 LLM**：网络超时让网关静默重试，不要白白让大模型多花一轮几千 Token 去读一条 `ConnectionResetError`；只有“换思路/改参数才能解决的语义错误”才喂回给模型自愈。

---

### 三、方案对比：提升并发与重复任务一致性的四级手段

| 一致性保障层级 | 核心手段 | 能解决什么问题 | 工程代价与边界 |
| :--- | :--- | :--- | :--- |
| **L1 采样与 Prompt 收敛** | `temperature=0` + 严格 JSON Schema + 枚举约束 | 降低模型输出发散度，保证字段结构稳定 | 无法消除 GPU 浮点批处理波动及外部状态变化 |
| **L2 环境快照锁定** | 启动时绑定 `commit_sha / doc_version / env_hash` | 彻底消除“跑同一测试任务因外部环境/数据变了导致结果漂移” | 需数据源支持按版本/快照只读查询 |
| **L3 并发折叠与结果缓存** | `Singleflight(tenant, query_hash, snapshot_id)` | 两个 QA 同时问相同问题，只算 1 次、返回完全一致报告且省 50% 成本 | 仅限**只读无副作用**查询，写/实时变更场景需绕过或设短 TTL |
| **L4 确定性计算外置** | 规则引擎/SQL/Python 脚本算指标，LLM 只写解读 | 保证核心数字、通过/失败判定 100% 确定可复现 | 需把业务逻辑拆解为原子确定性工具 |

---

### 四、工程实现（Python：可插拔 Hooks + 事件广播 + 截止时间传播骨架）

```python
import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class DeadlineContext:
    task_id: str
    deadline_ts: float  # 绝对截止时间戳 (time.monotonic() + 300)

    def remaining_sec(self) -> float:
        return max(0.0, self.deadline_ts - time.monotonic())

    def ensure_budget(self, min_needed: float = 0.5) -> None:
        if self.remaining_sec() < min_needed:
            raise TimeoutError(f"Task {self.task_id} global deadline exceeded")


class AgentExtensionHost:
    """微内核可插拔扩展宿主：同步 Hooks 控流 + 异步 EventBus 广播。"""

    def __init__(self) -> None:
        self._before_tool_hooks: list[Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]] = []
        self._subscribers: dict[str, list[Callable[[dict[str, Any]], Awaitable[None]]]] = {}

    def register_before_tool(self, hook: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]) -> None:
        self._before_tool_hooks.append(hook)

    def subscribe(self, event_type: str, handler: Callable[[dict[str, Any]], Awaitable[None]]) -> None:
        self._subscribers.setdefault(event_type, []).append(handler)

    async def run_before_tool(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        cur = args
        for hook in self._before_tool_hooks:
            cur = await hook(tool_name, cur)  # 任意安全钩子抛异常直接阻断执行
        return cur

    async def emit(self, event_type: str, payload: dict[str, Any]) -> None:
        # 旁路广播异常隔离：单个扩展失败绝不拖垮主推理循环
        handlers = self._subscribers.get(event_type, [])
        if handlers:
            await asyncio.gather(*(self._safe_call(h, payload) for h in handlers))

    @staticmethod
    async def _safe_call(h: Callable[[dict[str, Any]], Awaitable[None]], payload: dict[str, Any]) -> None:
        try:
            await h(payload)
        except Exception:
            pass  # 记录内部告警指标，不向外抛出
```

---

### 五、高频连续追问

1. **追问（美团一面 `XHS-002`）**：*“如果两个 QA 问法字面不完全一样（一个问‘订单退款测试报告’，一个问‘帮我看看退款单测过没’），Singleflight 命中不了，怎么保证他们拿到的核心结论一致？”*
   - **答法**：把结论拆成**确定性核心数据层**（同一 `snapshot_id` 下的测试用例通过数、失败用例 ID、缺陷清单，由统一测试数据服务计算并缓存）+ **自然语言表述层**（由 LLM 基于同一份结构化 JSON 渲染）。哪怕两人措辞不同、甚至 LLM 语序略有差异，底层事实数据和“通过/不通过”的核心判断依然 100% 一致。
2. **追问（阶跃星辰一面 `XHS-081`）**：*“如果第三方 Extension 注册了一个很慢的 Hook（比如卡了 10 秒）或者在 Hook 里抛了未捕获异常，会不会把整个 Agent 拖死？”*
   - **答法**：必须区分**契约分级**：① **安全/权限类 Hook** 强制 `Fail-Closed`（抛异常或超 500ms 必须拒绝本次危险工具调用，宁可停不可漏）；② **增强/日志/推送类 Extension** 强制 `Fail-Open` + 独立超时熔断（如 `timeout=200ms` + 连续报错 5 次自动摘除该扩展并告警），保证核心对话与任务执行永不被旁路插件拖垮。

---
