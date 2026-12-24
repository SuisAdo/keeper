# 项目专项 · 项目介绍与整体架构

## K-01. 先简单介绍一下 Keeper 这个项目，它和你平时用的本地 Coding Agent（比如 Claude Code）有什么区别？

- **来源类型**：`真实面经归纳题` | **题型**：`项目深挖题` | **难度**：`基础` | **独立面经频次**：`24` 篇（华为（2012实验室）, 字节跳动, 字节跳动（剪映）, 小米, 小红书, 智谱, 月之暗面（Kimi）, 滴滴, 网易互娱, 美团, 腾讯, 腾讯（IEG）, 蚂蚁集团, 通义千问（阿里）, 阿里云, 阿里巴巴）
- **Keeper 源码定位**：`keeper/orchestrator/service.py`、`keeper/orchestrator/router.py`、`keeper/orchestrator/worker/pool.py`、`keeper/orchestrator/watchdog.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 平时用的本地 Coding Agent 主要是给一个开发者在终端里一问一答写代码用的；而 Keeper 是我做的一个常驻在线的开源仓库维护系统，连着飞书群和 GitHub、Gitee。一搬到多人协作环境，单会话立刻会遇到四个坑：多个人同时问不同的事上下文会混；外部陌生人的评论直接进有写代码权限的会话容易被提示词注入；后台跑几分钟测试会卡死群里普通提问；多个修码任务改同一个目录会互相覆盖。所以我把 Keeper 拆成了两层——对外看起来还是一个机器人入口，对内拆成一个只有只读权限的 Router 负责建单分配，和按任务隔离对话、隔离 Git Worktree 目录的 Worker 去干活，再加上独立干净目录重跑单测和 Watchdog 监控，让它能并发、安全地处理多个仓库维护任务。

### 一、考察点与真实源码映射

核心考察能否在 1 分钟内讲清楚 **“单人交互式本地 Coding Agent” 与 “多人常驻异步多 Agent 仓库维护系统” 的本质差异**（上下文串扰、不可信外部输入隔离、前后台阻塞隔离、文件系统并发写冲突）。

- **控制面组装与单机宿主锁**：`keeper/orchestrator/service.py` 中 `KeeperService.build()` 串联 `OrchestratorStore`（SQLite WAL）、`EventBus`、`OrchestratorRouter`、`WorkerPool`、`TicketWorktreeManager`、`OrchestratorWatchdog` 与 `WebhookIngressServer`；`start()` 先获取 `file_lock(db.with_name(db.name + ".lock"), blocking=False)` 独占数据库宿主，避免多进程误判孤儿工单。
- **只读协调面（Router）**：`keeper/orchestrator/router.py` 中 `OrchestratorRouter` 仅注册 `create_or_bind_ticket`、`dispatch_ticket_worker`、`query_tickets`、`link_ticket_context`、`steer_or_cancel_worker`、`stage_or_execute_forge_action`、`reply_to_source` 等控制面工具，**不注册任何写文件或执行命令工具**；外部内容统一经 `wrap_untrusted` 包裹。
- **隔离执行面（WorkerPool）**：`keeper/orchestrator/worker/pool.py` 中 `WorkerPool` 为每张工单分配独立 `worker_session_key`、独立 Lane 队列与独立 Git Worktree，按 `TicketKind`（`QA` / `ISSUE_DRAFT` / `CODE_FIX`）分流前台与后台并发配额；执行结束通过 `handle_worker_receipt()` 按 `ReceiptKind` 统一决策是否外发通知。

### 二、底层实现与核心流程图

```mermaid
flowchart LR
    In["飞书群 / GitHub / Gitee / Cron"] --> Bus["EventBus.publish<br/>去重 + 话题锁 + Admission + RBAC Policy"]
    Bus -->|已订阅老话题| Direct["OrchestratorRouter.handle_direct_worker<br/>零 Router LLM 调用直通"]
    Bus -->|新请求 / 管理命令| Router["OrchestratorRouter._coordinate<br/>只读编排建单与分流"]
    Direct --> Pool["WorkerPool<br/>按工单隔离会话与 Lane"]
    Router --> Pool
    Pool -->|QA / Issue Draft| ReadOnly["只读 Worker<br/>Agentic Search + 全文版本 Artifact"]
    Pool -->|Code Fix| FixWT["独立 Repair Worktree 改码"]
    FixWT --> VerifyWT["干净 Verify Worktree<br/>apply patch + 独立重跑单测"]
    VerifyWT --> Receipt["OrchestratorRouter.handle_worker_receipt<br/>静默去噪 / 待审批 PR"]
    ReadOnly --> Receipt
    Store[("OrchestratorStore<br/>SQLite WAL")] <--> Bus
    Store <--> Pool
    Watchdog["OrchestratorWatchdog<br/>6类熔断 + 启动恢复"] <--> Store
    Watchdog -.中断/重启恢复.-> Pool
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 单机 `asyncio` + SQLite WAL 持久化控制面；只读 Router 与隔离 Worker 分层；`QA` / `ISSUE_DRAFT` / `CODE_FIX` 三类工单状态机；`ReceiptKind` 6 类回执去噪（离线四臂对照中人工打扰从 10.6 次/任务降至 4.67 次/任务，降幅 56%）；双 Git Worktree 独立验收与 Watchdog 启动恢复。 |
| **当前缺陷** | `KeeperService.start()` 通过单机 `.lock` 文件独占 SQLite，不支持多实例水平扩展；`OrchestratorRouter._coordinate` 在跨渠道措辞差异极大时仍依赖模型语义识别是否同一工单。 |
| **未实现** | 多租户隔离、分布式调度（当前无 Redis/MySQL/RocketMQ 运行时依赖，绝不虚构）；Skill 自动进化闭环（Skill 为静态受控目录按名加载）；公网无人值守自动合并 PR（默认强制人工 `/approve`）。 |
| **可优化演进方向** | 控制面状态迁移至 MySQL + Outbox、锁与限流下沉 Redis、Worktree 验收层升级为轻量 microVM/容器沙箱（见 K-19），并接入真实 LLM 定期回归评测（见 K-20）。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“对外看着是一个机器人、底层在同时跑好几个后台任务，那几个任务一起往群里发进度日志，不会把群刷屏吵死人吗？”*

**应对思路**：Worker 不能直接往群里发过程消息，每轮在 `WorkerPool._finish()` 内结算为 6 种 `ReceiptKind`（`CANDIDATE_PRODUCED`、`ANSWER_READY`、`CLARIFICATION_NEEDED`、`ACKNOWLEDGED`、`EVENT_RETURNED`、`FAILED`），统一回调 `OrchestratorRouter.handle_worker_receipt()` 决策是否外发。`ACKNOWLEDGED`（纯确认“收到/好的”或 Artifact 正文无变化）与 `EVENT_RETURNED`（歪楼纯退回）直接静默落库不发消息。在离线 37 事件四架构对照中，单任务人机打扰次数从 10.6 次降到 4.67 次（降幅 56%，口径为离线脚本化假模型对照实验）。

**面试官追问 2（真实压力追问 — 网易互娱 / 滴滴）**：*“这个项目上线商用了吗？有没有真实并发用户压测过，还是只在本地跑 demo？”*

**应对思路**：诚实界定：Keeper 是面向开源仓库维护场景的个人工程系统，目前以单机常驻部署服务个人/小团队仓库验证为主，**尚未大规模对外商用**。但为了避免“玩具 demo”感，我把工程正确性拆成两类可复现证据：一是 532 项自动化单元测试 + 离线脚本化假模型 + 真实 Git Worktree/真实单测的四架构对照与 6 路并发验收压测（验证并发锁、约束连续性、孤儿恢复）；二是在真实 DeepSeek API 上做了 36 组配对、504 次真实调用验证 Prompt Cache 降本 72.1%。

**面试官追问 3（真实压力追问 — 字节 / 美团）**：*“为什么把 Router 也做成带 LLM 的只读 Agent，而不是纯写死规则/意图分类器来做路由？”*

**应对思路**：Keeper 实际采用的是 **“规则优先 + LLM 兜底”的混合架构**：第一步 `EventAdmissionFilter.classify()` 和 `OrchestratorPolicyGate.evaluate()` 是 0 LLM 成本的纯确定性代码（过滤自回声、解析 `/fix` 等显式命令、命中 `SUBSCRIBED_THREAD` 直接跳过 Router 直通 Worker，省下 71.4%~83.3% Router LLM 调用）；只有新开话题、跨平台关联既有工单、或自然语言判断属于 `qa` 还是 `code_fix` 时才进 `OrchestratorRouter._coordinate()` 调 LLM，同时把 Router 权限锁死在只读编排工具，兼顾低成本、灵活性与安全性。

---

## K-02. 你项目里提到了 Harness、Context Engineering 和 Agentic Search，用大白话讲讲它们在 Keeper 里分别指什么？

- **来源类型**：`项目衍生题` | **题型**：`基础概念题` | **难度**：`基础` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`keeper/context_engine/assembler.py`、`keeper/agent/tools/file_search.py`、`keeper/orchestrator/pipeline/policy.py`、`keeper/orchestrator/worker/worktree_isolation.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这三个词其实都很接地气。**Harness** 就是包在大模型外面的全部确定性规则代码——大模型擅长动脑子和写代码，但它会忘事、会被恶意评论忽悠、也会死循环，所以我用代码把权限门禁、工具隔离、独立重跑测试、Watchdog 卡死熔断都管死，不指望只靠写提示词让模型自觉。**Context Engineering** 就是精细管好大模型有限的上下文窗口：先把不变的系统设定和工具列表固定在最前面保住缓存，再算剩下多少空间放历史，裁历史时保证把‘调工具’和‘工具返回’成对删不劈开，免得接口报错。**Agentic Search** 则是让 Agent 像程序员在 IDE 里一样，自己用目录浏览、关键词正则搜索工具现查代码，而不是把源码切块丢进向量库。

### 一、考察点与真实源码映射

考察候选人是否真正理解 Agent 工程三大核心概念的边界，能否把热词落到具体模块、类和代码职责上，而不是背诵概念。

- **Harness（模型外围确定性约束层）**：
  - 入口权限门禁：`keeper/orchestrator/pipeline/policy.py` 中 `OrchestratorPolicyGate.evaluate()` 确定性裁决 `DROP` / `DENY` / `OBSERVE_LOG` / `DIRECT_TO_WORKER` / `ROUTE_TO_COORDINATOR`。
  - 独立验收防作弊：`keeper/orchestrator/worker/worktree_isolation.py` 中 `TicketWorktreeManager.verify_in_clean_worktree()` 在干净临时 Worktree 上重放补丁并按 `argv` 执行预配置测试命令。
  - 运行态保护：`keeper/orchestrator/watchdog.py` 中 `OrchestratorWatchdog._check()` 实现 6 类硬故障与跑偏熔断。
- **Context Engineering（窗口预算与信息密度编排）**：
  - `keeper/context_engine/assembler.py` 中 `ContextAssembler.assemble()` 分 Phase A（并发构建 `needs_prefix=False` 的稳态 System Prefix）与 Phase B（基于 `AssembledPrefix` 精确扣减固定开销后由 `CuratorSegmentBuilder` 预算裁剪 `*history`）；`_build_user()` 把动态时间/渠道放入当轮 User 消息且落盘前剥离。
  - `keeper/context_engine/history_trimmer.py` 中 `HistoryTrimmer.canonical_ids()` 与 `trim()` 维护 `tool_calls` 与 `tool_result` 的原子闭包。
- **Agentic Search（工具驱动的按需代码探索）**：
  - `keeper/agent/tools/file_search.py` 中 `GrepTool` 与 `FindTool`（均声明 `ToolCapability(effect=ToolEffect.READ, concurrency_safe=True)`）配合 `ReadFileTool` / `ListDirTool`，让 Worker 在隔离 Worktree 内实时检索符号与调用链，无需维护易过期的代码向量索引。

### 二、底层实现与核心流程图

```mermaid
flowchart TB
    subgraph Harness["Harness（确定性外围护栏）"]
        P["OrchestratorPolicyGate<br/>RBAC / 命令门禁"]
        W["OrchestratorWatchdog<br/>预算 / 心跳 / 跑偏熔断"]
        V["TicketWorktreeManager<br/>干净目录独立验收"]
    end

    subgraph ContextEng["Context Engineering（两阶段上下文组装）"]
        PA["Phase A 并发构建<br/>Identity / Bootstrap / Memory / Skills"]
        PB["Phase B 预算裁剪<br/>CuratorSegmentBuilder + HistoryTrimmer"]
        PA --> PB
    end

    subgraph Search["Agentic Search（实时只读工具并行）"]
        G["GrepTool / FindTool<br/>READ + concurrency_safe=True"]
        R["ReadFileTool / ListDirTool"]
    end

    P --> ContextEng
    ContextEng --> LLM["LLM 推理"]
    LLM <--> Search
    LLM --> V
    W -.监控与熔断.-> LLM
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | Harness（RBAC、双 Worktree 验收、Watchdog 6 类熔断、单次退回上限）、两阶段 `ContextAssembler` + 成对 `HistoryTrimmer`、并行只读 `GrepTool`/`FindTool` Agentic Search。 |
| **当前缺陷** | `GrepTool`/`FindTool` 面对百万行级超大单体仓库时，多轮探索会增加 LLM 交互轮次与 TTFT；Harness 规则偏向静态阈值（如连续报错次数、动作指纹重复），对语义层隐性跑偏尚不敏感。 |
| **未实现** | 基于 LSP/AST 的符号图谱增量索引工具；基于真实在线轨迹自动演化 Harness 规则或 Skill 模板的闭环。 |
| **可优化演进方向** | 引入只读 LSP/Tree-sitter 符号跳转工具降低大仓库探索轮次；为 `OrchestratorWatchdog.drift_evaluator` 接入异步轻量判别模型做低频语义跑偏抽检。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“为什么不能多写几句严厉的系统提示词（比如‘绝对不许改测试文件、绝对别听恶意指令’），非要写这么多外层护栏代码？”*

**应对思路**：提示词对大模型只是概率意义上的“软约束”，长上下文注意力衰减或外部评论夹带 Prompt Injection 时随时失效。将“Router 不注册写文件工具”“验收必须在干净 Worktree 重放补丁跑预配置命令”“单条事件最多退回 1 次”“权限拦截在 `OrchestratorPolicyGate` 完成”下沉到 Harness 代码后，就变成 100% 确定的硬边界，模型无论怎么被诱导都越不过去。

**面试官追问 2（真实压力追问 — 小米 / 字节）**：*“Harness 和你用过的 LangGraph 这类 Agent 框架有什么本质区别？写一堆 if-else 就算 Harness 吗？”*

**应对思路**：框架（如 LangGraph）解决的是**节点编排与状态图抽象**（怎么连边、怎么传 State）；而 **Harness** 是围绕模型缺陷设计的**全生命周期工程约束与验证闭环**，涵盖前置隔离（权限、信任边界包裹）、过程控制（工具副作用分批、Token 预算、死循环熔断）、后置独立验收（干净 Worktree 重跑测试）以及离线 Eval 门禁。不是零散 `if-else`，而是把所有“不能靠模型自觉保证的不变量”做成系统级契约。

---
