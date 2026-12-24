# 项目专项 · 项目缺陷与压力追问

## K-11. 【诚实度必问】这个项目代码量挺大，公开仓库却只有两次 commit，老实说哪些是开源底座现成的，哪些是你自己写的？

- **来源类型**：`项目衍生题` | **题型**：`项目深挖题` | **难度**：`进阶` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`keeper/orchestrator/service.py`、`keeper/orchestrator/pipeline/bus.py`、`keeper/orchestrator/worker/worktree_isolation.py`、`benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`（状态：`综合`）

### 1～2 分钟面试口播

> 我很坦诚地说明边界：底层对接各家大模型 API 的网关适配、即时通讯渠道连接和部分基础运行组件，我是参考复用了成熟的开源项目，也在仓库里合规保留了开源协议和归属声明，没把时间耗在重复造连接层轮子上。**我自己主导架构设计和写代码落地的核心增量，是整个系统面向开源仓库维护的这一整套多 Agent 编排和可靠运行闭环**：包括门禁去重和 RBAC 权限过滤、只读 Router 和隔离 Worker 分层、订阅直通与同权限连发合并、歪楼单次退回重鉴权、跨渠道授权续接、工单级约束状态和末轮双防线防丢追问、双 Git Worktree 干净目录独立重测与失败反馈闭环、Watchdog 6 类熔断、以及最后用来横向验证架构的四臂对比评测和全仓 532 项自动化测试。
至于只有两次提交，是因为前期在本地探索和做减法（删掉早期无关界面和实验代码）折腾了很多轮，整理成清晰项目后做了一次干净的初始提交；后来自己复审补齐了连续性、退回重路由、跑偏熔断和四臂评测这四大升级，全量测试跑绿后作为第二次特性提交推上去的。

### 一、考察点与真实源码映射

大厂二面/三面极常针对“GitHub 仓库 commit 少、代码量大”发起诚实度压力测试，考察候选人是否**边界清晰、不抢开源底座功劳、且对自研模块能现场改代码**。

- **开源复用与合规边界**：仓库根目录保留 `LICENSES/MIT-nanobot.txt` 与 `NOTICES.md`，底层多厂商 LLM Provider 网关适配、IM 渠道连接器、部分基础工具壳与运行底座参考复用开源项目，避免把精力消耗在重复造连接器轮子上。
- **个人主导设计并落地的核心自研增量**：
  - **控制面与准入安全**：`keeper/orchestrator/service.py`（`KeeperService`）、`keeper/orchestrator/pipeline/admission.py`（`EventAdmissionFilter`）、`keeper/orchestrator/pipeline/policy.py`（`OrchestratorPolicyGate`）、`keeper/orchestrator/pipeline/bus.py`（`EventBus` 锁外去重 + 话题锁合批 + 单次退回重鉴权）。
  - **状态连续性与隔离验收**：`keeper/orchestrator/store.py`（SQLite WAL 约束账本与版本化全文 Artifact）、`keeper/orchestrator/worker/context.py`（`TicketContextTool` + `ReturnEventTool`）、`keeper/orchestrator/worker/pool.py`（末轮防丢双防线 + 前后台池隔离）、`keeper/orchestrator/worker/worktree_isolation.py`（双 Git Worktree 独立验收）。
  - **运行监控与架构验证**：`keeper/orchestrator/watchdog.py`（6 类熔断 + 孤儿恢复）、`benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`（37 事件四架构对照）以及全仓 532 项自动化测试。

### 二、底层实现与核心流程图

```mermaid
flowchart TB
    subgraph Base["参考复用与合规改造底座 (LICENSES/NOTICES 合规保留)"]
        LLM["多厂商 LLM Provider 适配"]
        IM["IM 渠道连接器 (飞书等)"]
        LoopBase["基础单会话 AgentLoop / 工具壳"]
    end

    subgraph Own["个人核心自研增量 (keeper/orchestrator + keeperbench)"]
        Gate["准入去重 + RBAC 门禁 + 同权限合批<br/>(admission.py / policy.py / bus.py)"]
        Orch["只读 Router + 隔离 WorkerPool<br/>(router.py / worker/pool.py)"]
        Cont["工单级约束账本 + 末轮双防线 + 歪楼单次退回<br/>(store.py / worker/context.py)"]
        Iso["双 Git Worktree 独立验收 + Watchdog 6类熔断<br/>(worktree_isolation.py / watchdog.py)"]
        Bench["37事件四臂对照 + 532 项测试<br/>(e2e_comparison.py)"]
    end

    Base --> Own
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 清晰划分开源复用与自研增量并保留 `LICENSES/` 与 `NOTICES.md`；核心编排闭环（`keeper/orchestrator/`）与四臂对照评测（`e2e_comparison.py`）全部由个人主导实现并经 532 项测试验证。 |
| **当前缺陷** | 公开 Git 历史经过前期清理压缩（2 次主提交），外部读者无法直接从公开 commit log 看到前期试错过程（这是面试中需坦诚解释的事实）。 |
| **未实现** | 无虚构功能：明确声明 **不含 Skill 自进化流水线**、**不含在线 Redis/MySQL/MQ 分布式集群**、**未大规模对外商用**。 |
| **可优化演进方向** | 后续特性演进保持小粒度原子 PR/Commit 与变更说明（如引入真实 LLM 夜间回归、microVM 默认验收），持续积累公开工程演进记录。 |

### 四、高频连续追问与应对

**面试官追问 1（原题 — 现场改需求验真）**：*“那如果现在让你现场改一个需求——把‘每条消息最多退回 1 次’改成‘同一个话题累计退回超过 3 次就自动取消订阅，后面消息重新走 Router’——你要改哪几块？”*

**应对思路**：精准定位到 3 个文件：① `keeper/orchestrator/store.py`：在工单话题订阅表增加 `reroute_strikes INTEGER DEFAULT 0` 字段，并在 `return_followup()` 的同一写事务内原子自增该 `thread_key` 的计数，若 `>= 3` 则将该条订阅标记失效（同时保留原工单状态与历史，写入一条审计记录）；② `keeper/orchestrator/pipeline/bus.py`：`republish_returned_event()` 继续执行本条事件的单次退回重鉴权，不破坏单条事件 `reroute_count == 1` 的防踢皮球不变量；③ 后续同话题新消息进入 `EventAdmissionFilter.classify()` 时查 `store.find_active_subscription(thread_key)` 未命中，自动重走 Router 分流。再补一条单测验证第 3 次退回后第 4 条消息命中 Router 而非直通。

**面试官追问 2（真实压力追问 — 网易互娱 / 蚂蚁）**：*“既然底层复用了开源底座，你有没有用 AI 编程工具辅助写代码？你怎么证明架构和核心代码是你自己吃透的，不是 Vibe Coding 糊出来的？”*

**应对思路**：坦诚承认日常开发会用 AI 编程助手提效（写样板代码、补边界单测），但**架构拆解、边界不变量定义、线上/压测缺陷排查和四臂消融设计**全是我主导把控的。证明方式有三点：① 能当场画出从 `EventBus.publish()` 锁外去重到 `WorkerPool._finish()` 双事务防丢的精确调用链与锁顺序；② 遇到实测数据打脸（如按需披露工具省 92.9% Token 但降通过率）果断按质量门控关闭，而不是盲信 AI 写的“优化”；③ 欢迎面试官任意挑一个故障场景（如“如果取消发生在新老订阅切换瞬间”“如果某工具超时漏出 anyio CancelledError”）现场做代码级白板推演。

---

## K-12. 【数据边界必问】你简历写 37 条交错事件 6 类场景四架构对照、并发异常补丁 100% 拦截、崩溃重启幂等恢复——现实里大模型哪有那么多 100%，是不是写测试脚本放水作弊了？

- **来源类型**：`项目衍生题` | **题型**：`项目深挖题` | **难度**：`深入` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/harness.py`、`keeper/call_efficiency/cache.py`（状态：`综合`）

### 1～2 分钟面试口播

> 问得特别准，这点我必须主动说明口径：四组架构对照（6/6 全通过）和并发异常补丁 100% 拦截（2 倍满载 6 路并发：3 有效 + 2 错改 + 1 空补丁），跑的是**离线脚本化假模型 + 真实 Git 工作树 + 真实单元测试**，我在实验报告里也明确标注了它不能直接等同于线上真实大模型的修 Bug 成功率。它测的是**我写的编排、工单级约束状态、并发锁、隔离重测和熔断代码本身有没有漏洞**。
为什么说不是放水偏袒？有三条硬约束：第一，4 种架构（单会话、逐条路由、无护栏直通、完整架构）从完全相同的 Git 提交起步，重放一模一样的 37 条交错事件并核对入库摘要一致；第二，脚本假模型对 4 种架构一视同仁，**只能读真正塞进上下文里的可见消息和工具**，严禁偷看全局变量——单会话和无护栏直通只过 1/6，是因为它们确实存在串扰、漏存首条消息、没约束状态或草稿截断到 560 字的问题，模型在上下文里真的看不到最新要求；第三，代码补丁和单测跑的都是真实 Git 命令和真实测试进程。而简历里另一个 **72.1% 缓存降本**，则是实打实在同一 DeepSeek 模型上调了 **504 次真实 API** 跑出来的稳定前缀 vs 前缀扰动配对对照。

### 一、考察点与真实源码映射

顶级大厂（字节/月之暗面/美团）最看重的**实验方法论严谨性与口径诚实度**——能否清晰切割“离线确定性编排验证（测 Harness 代码本身无 Bug）”与“线上真实大模型能力表现（受模型语义波动影响）”。

- **明确证据边界声明**：`benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py` 顶部显式定义常量 `E2E_EVIDENCE_SCOPE = "deterministic_local_e2e_multi_arm_benchmark"`，绝不把离线脚本化假模型的结果包装成真实 LLM 在线修 Bug 胜率。
- **反作弊四臂公平设计**：
  - `_workload()` 生成完全相同的 37 条交错事件（含 14 条突发连发、改口撤销、末轮并发追问、歪楼插话、跨渠道关联、长草稿防截断与代码修复）；`_Replay.inbox_digest()` 核对 4 个架构臂的入库事件摘要 100% 一致。
  - `_Script(LLMProvider)` 与 `_work(messages, names)` 头部明确约束 `"""Use only visible user instructions, never an arm, a ticket lookup or a score."""`——脚本模型只能看实际拼入 `messages` 的可见指令和可用工具，严禁读取架构臂名或全局状态；对照组（单会话、无护栏直通 `_LegacyStore`/`_LegacyPool`）失败（1/6）是因为它们真实缺少约束账本、漏存首条指令或截断草稿导致模型在窗口里根本看不到最新约束。
  - 全部 4 个架构臂（`single_session`、`always_route`、`legacy_direct`、`full`）在 `run_e2e_architecture_comparison()` 中均基于真实临时 Git 仓库、真实 `git worktree` 和真实单测进程执行，并由 `_checks()` 交叉核验反作弊不变量。
- **真实 API 实验口径对照**：与上述离线确定性编排对照严格区分，简历中的 **72.1% 单任务成本下降** 是在同一真实 DeepSeek 模型上执行 **36 组配对、504 次真实 API 调用**（稳定前缀 vs 前缀扰动，两组均 36/36 全通）测得。

### 二、底层实现与核心流程图

```mermaid
flowchart TB
    Workload["_workload(): 37 条交错事件 + 同一初始 Git 仓库"] --> A1["Arm 1: single_session<br/>无隔离单会话 (1/6)"]
    Workload --> A2["Arm 2: always_route<br/>无订阅直通全走 Router"]
    Workload --> A3["Arm 3: legacy_direct<br/>无约束账本/无末轮防线/560字截断 (1/6)"]
    Workload --> A4["Arm 4: full<br/>完整编排闭环 (6/6)"]

    A1 & A2 & A3 & A4 --> Fair["统一 _Script 假模型<br/>(严禁偷看臂名/全局状态, 只读可见 Context)<br/>+ 真实 Git Worktree + 真实单测进程"]
    Fair --> Verify["_checks() 公平性核验<br/>核对四臂 inbox_digest 一致 + 统计打扰/Router调用"]

    RealAPI["独立真实 API 对照组<br/>DeepSeek 36 组配对 / 504 次真实调用"] --> CacheRes["稳定前缀 vs 扰动前缀<br/>两组均 36/36 通过, 单任务估算成本降 72.1%"]
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 离线四架构对照（6/6 通过，56% 打扰降幅，71.4%~83.3% Router 降幅）、6 路并发异常补丁 100% 拦截、5/5 孤儿重启恢复（**全部明确标注为离线脚本假模型 + 真实 Git/单测/SQLite 的 Harness 正确性验证**）；以及 504 次真实 DeepSeek API 配对调用验证 72.1% 缓存降本。 |
| **当前缺陷** | 37 事件四臂对照尚未接入多组真实商用大模型（如 Claude / DeepSeek / Qwen）做多次采样（Pass@k / Pass^k）统计，因此不能直接给出真实模型在该 6 类场景下的统计通过率置信区间。 |
| **未实现** | 生产级在线 Shadow Traffic 回放评测与真实开源仓库长期运行指标大盘。 |
| **可优化演进方向** | 保持离线确定性基准作为每次 PR 的秒级 CI 门禁（测代码不退化），同时补充 **真实 LLM 多模型采样回归集**（每场景跑 5~10 次算均值与方差，统计歪楼漏退回率、改口漏撤销率），两类指标在报告中严格分栏呈现（见 K-20）。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“那如果把四架构对照里的脚本假模型直接换成真实大模型跑这 37 条消息，你觉得哪一步最可能掉下 100%？怎么补救？”*

**应对思路**：先区分两类环节：① **确定性代码保证的环节**（锁外去重、14 条突发合批、末轮双防线防丢追问、长草稿不截断、空补丁/错改单测拦截、死循环熔断、崩溃恢复）换真模型照样 100% 稳定；② **依赖模型语义判断的环节**最可能波动——首先是直通 Worker 遇到边界模糊的歪楼插话时可能忘了调用 `return_event_to_router` 直接硬答；其次是飞书和 GitHub 措辞迥异时 Router 可能没认出同一工单而多建单。补救措施：直通前附加轻量关键词重叠/主题偏移提醒；活跃工单摘要突出 Issue 编号与异常指纹；并保留维护者手工合并/取消工单兜底命令。

**面试官追问 2（真实压力追问 — 月之暗面 / 美团）**：*“既然脚本假模型只测 Harness 代码本身，为什么不直接写普通单元测试，还要大费周章搞一个四架构对照 Benchmark？”*

**应对思路**：普通单元测试测的是局部函数契约（例如“单独调 `canonical_ids` 不拆对”），测不出**端到端多组件并发交错时的系统级涌现 Bug**（比如 Worker 结算释锁瞬间歪楼退回与新追问同时到达、或者草稿截断只在多轮改口后再验收才暴露）。四架构对照的价值在于：① 用完全一致的 37 条交错时间线做**端到端消融归因**，直观量化“每加一层护栏（订阅直通、约束账本、末轮防线、静默回执）各自贡献了多少降本、降打扰与防回归”；② 作为零 API 成本、100% 可复现的 CI 回归基线，避免日后重构把并发和连续性悄悄改坏。

---

## K-21. Keeper 长任务执行中途用户点击停止或发起取消，取消信号如何跨异步队列、模型请求与子进程工具传播？已产生的副作用怎么处理？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`2` 篇（字节跳动, 小米）
- **Keeper 源码定位**：`keeper/orchestrator/worker/pool.py`、`keeper/spine/scheduler.py`、`keeper/agent/tools/registry.py`、`keeper/agent/tools/mcp.py`、`keeper/orchestrator/worker/worktree_isolation.py`、`keeper/sandbox/direct_executor.py`（状态：`综合`）

### 1～2 分钟面试口播

> 在 Keeper 里，用户取消长任务有三条触发入口：群里维护者发 `/cancel <工单号>`（显式命令优先于订阅，经 RBAC 鉴权进 Router 管理路径）、CLI 直接把 SQLite 工单置为 `CANCELLED` 由 `KeeperService._poll_controls` 每秒轮询捕获、以及 Watchdog 熔断触发。三条路最终都汇入 `WorkerPool.cancel_ticket()`。
取消信号自顶向下分四层传播： 第一，**状态与异步队列层**：先把 SQLite 工单置为 `CANCELLED`，再调 `Scheduler.cancel_conversation()` 触发对应会话的 `Lane.cancel()`——一方面对正在跑的 `_run_task` 注入 `asyncio.CancelledError`，另一方面原子排空排队队列 `_pending` 和还没合并的 `_inject_mailbox` 避免取消后又被旧消息唤醒；同时把本轮读过但没结单的事件回滚成可重放状态。 第二，**模型请求层**：`AgentLoop` 正卡在流式或重试 HTTP 请求的 `await` 挂起点时，`CancelledError` 立刻中断底层连接、停止继续消费 token 并跳出主循环；`_complete_turn` 看到工单已不是 `RUNNING`，不会用 `TurnFailed` 覆盖掉 `CANCELLED` 终态。 第三，**并行工具与外部 MCP 层**：如果正并发跑多个只读工具，`ToolRegistry._execute_parallel` 捕获 `BaseException` 后会立刻 `cancel()` 同批所有未完成兄弟协程并等它们全部回收，不留孤儿任务；外部 `MCPToolWrapper` 则检查 `current_task().cancelling() > 0`，确认是外部真实停止后向上传播取消。 第四，**子进程与验收层（这里我主动说一个真实边界）**：独立验收的 `_run_command` 和 `BoxliteExecutor` 沙箱都显式捕获了 `CancelledError`，前者会用 `taskkill /T /F`（Windows）或 `os.killpg`（Linux/macOS）把整个子进程树杀干净，并在 `finally` 里删掉临时验收 Worktree；但**宿主机默认的 `DirectExecutor.exec` 目前只在 `TimeoutError` 时杀子进程，还没显式在 `CancelledError` 分支强杀进程树**，这是我核对源码发现的一个待补齐小缺陷，修复方式就是把验收里的进程组强杀逻辑统一下沉到 `DirectExecutor`。
最后说**已产生副作用的处理**，分两类：一是**本地文件与临时环境副作用**，因为所有改码都在工单专属 `repair` Worktree 里，主仓库 0 污染，取消后可直接丢弃目录或保留供人排查；二是**不可逆外部副作用**（比如发 PR、调外部写接口），Keeper 通过“默认待审、必须人工 `/approve` 才真正对外提交”尽量把不可逆写操作推迟到审批后；如果系统扩展到允许中途调外部写 API，单靠取消协程拦不住已发出的网络包，必须靠**幂等键 + 外盒状态机（PENDING/COMMITTED/COMPENSATED）+ 补偿动作**（如自动关闭已建草稿 PR 或追加已取消说明）兜底。

### 一、考察点与真实源码映射

字节跳动与小米真实高频工程深挖题：考察候选人对 **异步运行时取消语义（`asyncio.CancelledError`）**、**跨进程组/外部 I/O 清理** 以及 **不可逆副作用幂等补偿** 的一线工程掌控力。

- **三条取消入口汇聚**：
  1. 聊天/评论 `/cancel`、`/reject` → `EventAdmissionFilter.classify()`（显式命令优先于订阅）→ `OrchestratorPolicyGate._evaluate_command()`（校验维护者权限）→ `OrchestratorRouter._manage()` → `WorkerPool.cancel_ticket()`；
  2. 离线 CLI 修改 SQLite 状态为 `TicketStatus.CANCELLED` → `KeeperService._poll_controls()`（`keeper/orchestrator/service.py` 每秒轮询活跃工单）→ `WorkerPool.cancel_ticket()`；
  3. 故障/跑偏熔断 → `OrchestratorWatchdog._interrupt()` → `WorkerPool.cancel_ticket()`。
- **队列与任务取消（`pool.py` → `scheduler.py`）**：
  - `WorkerPool.cancel_ticket()` 先落库 `CANCELLED`，调用 `Scheduler.cancel_conversation(worker_session_key)` → `Lane.cancel()` = `cancel_running()`（对 `_run_task.cancel()`）+ `drain_pending()`（原子清空 `_pending` 与未 drain 的 `_inject_mailbox`，future 置 `None`），同时调用 `store.finish_read_events(tid, replay=True)` 并将心跳 phase 更新为 `"cancelled"`。
  - `WorkerPool._complete_turn()` 显式判断 `if ticket.status != TicketStatus.RUNNING: self.release_ticket(ticket); return`，保证异步晚到的 `TurnFailed` 绝不覆盖已被置为 `CANCELLED` 或 Watchdog `BLOCKED` 的终态。
- **并行工具 & MCP & 验收子进程传播**：
  - `ToolRegistry._execute_parallel()`（`keeper/agent/tools/registry.py`）：`except BaseException:` 遍历未完成兄弟 `task.cancel()` + `await asyncio.gather(*tasks, return_exceptions=True)` 后 `raise`。
  - `MCPToolWrapper.execute()`（`keeper/agent/tools/mcp.py`）：`except asyncio.CancelledError:` 检查 `task.cancelling() > 0` 确认是真实外部取消才 `raise`，防止与 anyio 内部超时泄漏混淆。
  - `worktree_isolation._run_command()`（`keeper/orchestrator/worker/worktree_isolation.py`）：`except asyncio.CancelledError:` 调用 `await finish_barrier(asyncio.create_task(_stop_command(proc)))` 强杀整棵进程树（Windows `taskkill /T /F /PID`，POSIX `os.killpg(proc.pid, signal.SIGKILL)`），`finally` 必删 `verify-<uuid>`；`BoxliteExecutor` 同样在取消路径 `await execution.kill()`。
  - **已核实的真实缺陷**：`keeper/sandbox/direct_executor.py` 中 `DirectExecutor.exec()` 仅捕获 `asyncio.TimeoutError` 调用 `process.kill()`，未捕获 `asyncio.CancelledError` 杀进程组，需统一补齐。

### 二、底层实现与核心流程图

```mermaid
sequenceDiagram
    participant User as 维护者 (/cancel 或 CLI)
    participant Pool as WorkerPool.cancel_ticket
    participant Lane as Spine Lane (scheduler.py)
    participant AgentLoop as AgentLoop / ToolRegistry
    participant Sub as 验收子进程 / MCP / DirectExecutor
    participant Store as OrchestratorStore (SQLite)

    User->>Pool: 发起取消 (经 RBAC 鉴权或 _poll_controls)
    Pool->>Store: update_ticket(CANCELLED) + finish_read_events(replay=True)
    Pool->>Lane: cancel_conversation → Lane.cancel()
    Lane->>Lane: drain_pending() 清空排队与未读 mailbox
    Lane->>AgentLoop: _run_task.cancel() 注入 CancelledError

    alt 正卡在 LLM 流式/HTTP 请求
        AgentLoop->>AgentLoop: 中断 await 挂起点 & 关闭请求流
    else 正并发跑多个只读工具
        AgentLoop->>AgentLoop: ToolRegistry._execute_parallel 级联取消所有兄弟 Task
    else 正执行 MCP 远端工具
        AgentLoop->>Sub: MCPToolWrapper 检查 task.cancelling() > 0 并重新抛出
    else 正跑独立验收 _run_command / BoxliteExecutor
        AgentLoop->>Sub: finish_barrier(_stop_command) 强杀进程树 + finally 删 verify Worktree
    else 正跑宿主机 DirectExecutor.exec (当前缺陷)
        Note over Sub: 协程取消但子进程树未显式 kill，需补齐 CancelledError + killpg
    end

    AgentLoop-->>Pool: 返回 TurnFailed(cancelled=True)
    Pool->>Pool: 核对状态非 RUNNING，不覆盖 CANCELLED 终态并释放 Lane 资源
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 三入口汇聚 `WorkerPool.cancel_ticket`；`Lane.cancel` 同步取消运行中 Task 并排空等待/注入队列；`ToolRegistry._execute_parallel` 兄弟任务级联回收；`MCPToolWrapper` 真实取消与 SDK 泄漏区分；`_run_command` 跨平台进程树强杀 + 临时 `verify` Worktree 自动销毁；`repair` Worktree 本地隔离不污染主仓库；默认人工 `/approve` 门禁推迟外部 PR 写副作用。 |
| **当前缺陷** | `DirectExecutor.exec()`（宿主机 shell 工具默认执行器）在收到 `asyncio.CancelledError` 时缺少 `try/except CancelledError` 强杀子进程组（仅处理了 `TimeoutError`），若中途取消慢速宿主机 shell 命令可能短暂遗留后台子进程；尚未记录“取消瞬间已消费的流式半截 Token 精确补账”。 |
| **未实现** | 面向任意外部写 API（如允许中途自动发工单/改外部数据库）的 Saga 补偿事务表与自动回滚执行器；分布式多节点场景下的跨机取消广播（如 Redis Pub/Sub / MQ Cancel 指令）。 |
| **可优化演进方向** | ① 立即修复 `DirectExecutor.exec()`：启动时设置独立进程组（`start_new_session=True` / Windows Job Object），在 `CancelledError` 路径复用 `finish_barrier(_stop_command)` 强杀整棵子进程树；② 对外部有副作用工具强制要求声明 `idempotency_key` 与可选 `compensate()` 补偿钩子，纳入外盒状态机管理。 |

### 四、高频连续追问与应对

**面试官追问 1（真实压力追问 — 字节一面 XHS-006）**：*“如果模型调用了一个外部写接口（比如创建 GitHub Issue 或调公司内部审批 API），网络请求已经发出去还没收到响应，这时候用户点了取消，你怎么处理？”*

**应对思路**：协程 `cancel()` 只能关掉客户端 Socket，**无法保证服务端没执行成功**（经典分布式“超时/取消未知态”问题）。工程上必须按三步解：① **源头规避**：像 Keeper 这样把高危/不可逆外部写操作（建 PR、合代码）放在执行闭环末尾的人工 `/approve` 门禁之后，让长耗时推理阶段尽量保持只读或局部可丢弃状态（Worktree）；② **幂等键防重**：所有外部写调用必须携带确定性 `Idempotency-Key`（如 `ticket_id:action_seq:patch_sha256`），确保重试或恢复不会建出两份重复单据；③ **状态对账与补偿**：落库 `EXTERNAL_CALL_PENDING` 意图日志，若在未知态被取消，后台对账任务按 `Idempotency-Key` 反查远端是否已生效——若未生效则标记中止，若已生效则执行补偿动作（如关闭刚创建的草稿 PR 或追加“任务已被用户取消”评论），绝不装作没发生。

**面试官追问 2（真实压力追问 — 小米 XHS-029）**：*“为什么 `Lane.cancel()` 里既要 `cancel_running()` 又要 `drain_pending()`？如果只取消正在跑的那个任务会出什么 Bug？”*

**应对思路**：如果不清空 `_pending` 队列和 `_inject_mailbox` 邮箱，用户在长任务卡死时可能已经连续发了两条催促追问（以 `BusyPolicy.INJECT` 或 `APPEND` 躺在队列里）。此时如果只取消了当前 `_run_task`，Lane 的 `_run_worker()` 捕获取消后会立刻从 `_pending` 取出下一条积压消息重启新一轮 LLM 调用，在用户眼里就会出现 **“明明点了停止，机器人却死灰复燃继续跑并烧 Token”** 的幽灵重启 Bug。同时 `WorkerPool.cancel_ticket()` 先把数据库状态更新为终态 `CANCELLED`，也能双重拦住后续误唤醒。

---
