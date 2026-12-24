# 项目专项 · 技术选型与方案对比

## K-03. 会话持久化与长期记忆有什么区别？长期记忆怎么提取、存储，攒多了怎么按当前请求检索？为什么 Keeper 开源维护模式却默认关掉了它？

- **来源类型**：`真实面经归纳题` | **题型**：`技术对比题` | **难度**：`进阶` | **独立面经频次**：`2` 篇（小红书, 百度）
- **Keeper 源码定位**：`keeper/memory_engine/backend.py`、`keeper/memory_engine/consolidate/consolidator.py`、`keeper/orchestrator/store.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 先分清两个容易混的概念：**会话持久化**存的是某一次会话或工单的原始逐条对话流水和状态，生命周期绑定当前会话，用来断线刷新、崩溃重启接管和拼上下文；**长期记忆**是从多次历史会话里提炼出来的跨会话偏好、背景和历史事件，用来跨会话复用。
在 Keeper 底座里，长期记忆分两层存、用‘轻重拆分归并’提取：每次归并先走轻量路径，只追加带时间戳、具体标识符和内容/过程标签的单行事件日志，不每次重写整份画像；只有某个主题标签攒得够频繁，才走重量路径定向刷新用户画像的对应小节。攒多了绝不把全部记忆塞进上下文——阶段一第 3 项通过可插拔记忆后端，拿**当前用户提问作为 query 按需召回 Top-K（默认 5 条）**与慢变化画像合并注入，而且**所有召回记忆进模型前都包裹带随机防伪标签的不可信数据边界**防提示词注入。
但在多人开源群维护场景下，我特意**默认关掉了跨会话长期记忆**，主要两个原因：一是开源群和公开 Issue 人多嘴杂，开了隐式长期记忆很容易把陌生人随口说的话甚至恶意输入沉淀进去，造成跨任务串味和投毒；二是修代码时用户把 Python 3.12 改口成 3.11 这种硬要求，必须靠数据库里的结构化约束状态 100% 精准标撤销，不能靠模糊相似召回把旧要求又捞回来。

### 一、考察点与真实源码映射

考察大厂高频基础+架构取舍题：能否精准区分 **短期会话持久化（Session / Ticket State）** 与 **跨会话长期记忆（Long-term Memory）** 的职责，以及在多用户公开协作场景下防投毒、防旧需求复活的工程判断。

- **统一长期记忆协议**：`keeper/memory_engine/backend.py` 定义 `@runtime_checkable class MemoryBackend(Protocol)`，规范 `recall(query, *, user_id, agent_id, top_k)`（`user_id` 与 `agent_id` 严格 XOR）、`store(session_id, messages)`、`feedback(signals)`（协议兼容钩子，当前 Active Host 未分发，允许 no-op）、`start()` / `stop()`。
- **轻重拆分归并**：`keeper/memory_engine/consolidate/consolidator.py` 中 `MemoryStore.annotate()` 负责轻量路径（追加带时间戳、标识符与标签的单行事件）；`maybe_refresh_hot_tags()` / `refresh_section()` 仅在某标签高频累积时触发重量路径定向刷新对应画像小节；`MemoryConsolidator.consolidate_messages()` 与 `maybe_consolidate_by_tokens()` 驱动归并。
- **开源维护模式的结构化替代方案**：在 `keeper/orchestrator/store.py` 中，用工单级结构化账本（`list_active_decisions`、`supersede_ticket_events`）与有界活跃工单摘要（`build_router_memory_digest`）替代隐式跨会话长期记忆，并通过 `is_thread_authorized_for_ticket()` 与 `link_ticket_thread()` 保障跨平台授权续接。

### 二、底层实现与核心流程图

```mermaid
flowchart TB
    subgraph Personal["单人助手模式（开启长期记忆）"]
        Turn["单轮对话结束"] --> Light["MemoryStore.annotate<br/>轻路径：追加单行事件 + 标签"]
        Light --> Hot{"标签频次达阈值?"}
        Hot -->|否| Done1["仅落事件日志"]
        Hot -->|是| Heavy["MemoryStore.refresh_section<br/>重路径：定向刷新画像小节"]
        Query["新轮次提问"] --> Recall["MemoryBackend.recall<br/>按 query 召回 Top-K(默认5)"]
        Recall --> Wrap["wrap_untrusted 随机边界包裹<br/>注入 Phase A Memory Segment"]
    end

    subgraph Maintainer["开源维护模式（默认关闭隐式长期记忆）"]
        Event["飞书群 / GitHub 评论"] --> Ledger["OrchestratorStore<br/>结构化约束账本 + 显式 supersede"]
        Event --> Digest["build_router_memory_digest<br/>有界活跃工单摘要"]
        Digest --> Auth{"is_thread_authorized_for_ticket?"}
        Auth -->|是| Attach["link_ticket_thread<br/>attach_thread 继承有效约束"]
        Auth -->|否| RefOnly["拒绝越权附着 / 仅 reference_only"]
    end
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | `MemoryBackend` 可插拔协议；`MemoryStore` 轻重拆分归并；召回记忆进 Prompt 前包裹不可信数据边界；开源维护模式默认关闭跨会话长期记忆，改用 `OrchestratorStore` 结构化约束账本 + 授权跨渠道关联。 |
| **当前缺陷** | `MemoryBackend.feedback()` 目前仅为协议兼容占位，Active Host 未下发反馈信号，无法依据“召回后是否被采纳”动态调权；单人模式本地文件归并依赖模型提取质量，极端口语化内容可能漏打标签。 |
| **未实现** | 自动化的跨用户/跨租户记忆权限隔离（ACL 级向量/图谱检索）；基于长期记忆自动演化 Skill 规则的闭环。 |
| **可优化演进方向** | 为企业多租户版本引入 `(tenant_id, user_id, scope)` 强制过滤键与 TTL 过期清理；区分“项目级只读知识（维护者审批入库）”与“个人偏好记忆（严格私有隔离）”。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“那如果同一个 Bug 先在飞书群聊了一半，维护者又去 GitHub 的对应 Issue 下面补充了新要求，关掉长期记忆后怎么接得上前面聊的？”*

**应对思路**：依赖 `OrchestratorStore.build_router_memory_digest()` 生成的有界全局活跃工单摘要（仅含工单号、状态、短目标和最新有效约束）。Router 识别到 GitHub 评论指向原工单时调用 `link_ticket_context(mode="attach_thread")`，底层 `is_thread_authorized_for_ticket()` 先校验评论者是否为维护者或原提问人，通过才把该 GitHub 线程附着到原工单并无缝继承全部有效约束，非授权人尝试强行附着会被代码直接拒绝。

**面试官追问 2（真实压力追问 — 百度一面 XHS-016）**：*“短期记忆不能跨会话，为什么还要单独定义它？直接全叫 Context 不就行了吗？”*

**应对思路**：短期记忆（会话持久化）和发给模型的 Context 并不是 1:1 等同的。会话持久化保存的是**完整、append-only 的原始对话与工具流水**（用于断线重连、崩溃恢复、审计回放和人工排查）；而每次发给 LLM 的 **Context** 是受限于窗口大小和成本、经 `ContextAssembler` + `HistoryTrimmer` 裁剪重组后的**瞬时工作视图**。短期记忆是“单会话内的事实源”，Context 是“单次推理的投影切片”，长期记忆则是“跨会话沉淀的知识视图”，三层生命周期与一致性要求完全不同。

---

## K-10. 你的代码搜索为什么不用向量数据库 RAG？外部 MCP 工具挂了或者超时怎么办？

- **来源类型**：`项目衍生题` | **题型**：`技术对比题` | **难度**：`进阶` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`keeper/agent/tools/file_search.py`、`keeper/agent/tools/mcp.py`、`keeper/agent/tools/skill.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 代码检索和查公司规章制度文档不太一样：源码按固定字数切块丢进向量库，很容易把一个函数切碎、丢失跨文件调用关系；而且多任务在各自 Git 分支随时改代码，静态向量索引很容易过期搜出旧代码；再加上程序员找代码往往要的是精确符号名匹配，而不是向量‘意思差不多’。所以 Keeper 跟主流 Coding Agent 一样用 Agentic Search，让 Worker 自己调受根目录限制的文件浏览、关键词正则搜索工具现查，又准又实时。
接外部 MCP 工具时，支持本地进程、服务端推送事件和流式 HTTP 三种方式，每个远端工具自动加服务名前缀防重名并单独设超时。某个远端 MCP 服务临时连不上就记告警跳过，绝不拖垮本地核心修码流程；同时专门隔离了底层异步协议库超时可能漏出来的取消异常，防止一个外部工具超时把整轮任务意外掐断。

### 一、考察点与真实源码映射

考察两个高频工程选型与容错点：**代码场景为何选 Agentic Search 而非传统向量 RAG**，以及 **外部 MCP 协议接入的隔离与异常防扩散**。

- **实时精准代码检索（Agentic Search）**：`keeper/agent/tools/file_search.py` 中 `GrepTool` 与 `FindTool` 声明 `ToolCapability(effect=ToolEffect.READ, concurrency_safe=True)`，配合 `ReadFileTool` 直接在当前工单专属的 `repair` Git Worktree 内实时检索，天然与分支改动 100% 同步，无需为每个并发 Worktree 维护独立向量索引。
- **MCP 三传输接入与四层容错**：`keeper/agent/tools/mcp.py` 中：
  - `connect_mcp_servers()` 支持 `stdio`、`sse`、`streamableHttp` 三种传输；连接句柄统一压入调用方 `AsyncExitStack` 管理生命周期。
  - **沙箱不匹配硬失败 vs 单服务降级跳过**：若 `stdio` 需拉起子进程但当前沙箱 `executor.is_sandboxed and not executor.supports_process_spawning`，在 `try/except` 外抛 `SandboxInitError` 防静默失效；而单个远端 Server 连接失败（含 Python 3.11+ anyio 任务组抛出的 `BaseExceptionGroup`）被捕获并记录告警跳过，不拖垮其他 MCP 与本地核心工具。
  - **命名空间 + 独立超时 + `CancelledError` 防泄漏**：`MCPToolWrapper` 自动加 `mcp_<server>_<tool>` 前缀防重名；`execute()` 用 `asyncio.wait_for(..., timeout=self._tool_timeout)` 限时；捕获 `asyncio.CancelledError` 时通过 `task = asyncio.current_task(); if task is not None and task.cancelling() > 0: raise` 精准区分 **“用户真正发起了 `/stop` 取消”** 与 **“MCP SDK/anyio 内部取消作用域泄漏”**，避免单个外部工具异常掐断整轮任务。
- **Skill 精确名安全加载**：`keeper/agent/tools/skill.py` 中 `SkillReadTool.execute(name)` 仅接受注册表内的精确技能名，交由受信任的 `LocalSkillCatalog.load_skills_for_context([name], max_inject=1)` 解析，不暴露任何路径参数。

### 二、底层实现与核心流程图

```mermaid
flowchart LR
    subgraph Search["代码检索选型对比"]
        RAG["传统向量 RAG<br/>切块易碎 / 跨文件断链 / 多分支索引陈旧"]
        AS["Keeper Agentic Search<br/>GrepTool + FindTool + ReadFileTool<br/>(直读当前 Worktree, 100% 实时精确)"]
    end

    subgraph MCP["MCP 容错调用链 (mcp.py)"]
        Conn["connect_mcp_servers<br/>stdio / sse / streamableHttp"] -->|单服务异常/BaseExceptionGroup| Skip["记告警跳过, 保底本地工具可用"]
        Conn -->|注册| Wrap["MCPToolWrapper<br/>mcp_<server>_<name> + tool_timeout"]
        Wrap --> Call["wait_for(session.call_tool)"]
        Call -->|TimeoutError| FailRes["返回 ToolResult(failed=True)"]
        Call -->|CancelledError| Check{"current_task().cancelling() > 0?"}
        Check -->|是: 外部真实 /stop| Propagate["重新抛出 CancelledError"]
        Check -->|否: anyio 内部泄漏| Swallow["转为 ToolResult(failed=True)<br/>保住主循环不中断"]
    end
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 隔离 Worktree 内只读并发 Agentic Search（`GrepTool`/`FindTool`）；MCP `stdio`/`sse`/`streamableHttp` 三传输接入、前缀隔离、单工具超时、`BaseExceptionGroup` 与 anyio `CancelledError` 防泄漏；`SkillReadTool` 精确名查表防路径穿越。 |
| **当前缺陷** | 纯文本正则 Agentic Search 在面对几十万行级跨模块架构问答（例如“我们系统鉴权链路涉及哪些服务？”）时，探索步数偏多、消耗较多交互轮次；MCP 工具断连后当前没有后台自动热重连心跳机制。 |
| **未实现** | 代码仓库级混合检索（AST/LSP 符号索引 + 文档级 RAG 查非代码 Wiki/RFC）；MCP Server 熔断器（连续失败自动半开探测与健康摘除）；Skill 自进化自动生成机制（明确未做）。 |
| **可优化演进方向** | 区分知识类型：**代码实时态继续走 Agentic Search + 轻量 LSP 符号跳转**，而**静态长文档（架构 RFC、故障复盘库）可按需挂载独立只读 RAG 工具**；为 MCP 客户端增加熔断器与指数退避重连。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“本地 Skill 按需读取时，如果有人诱导模型传入 `../../.env` 这种路径去读宿主机配置文件怎么防？”*

**应对思路**：`SkillReadTool`（`keeper/agent/tools/skill.py`）的 schema 压根不接受路径，只收 `name` 字符串，直接查 `LocalSkillCatalog` 启动时构建的受信任映射表；传 `../../.env` 找不到注册名立刻返回 `Error: Skill not found`。同时文件工具本身也强制校验 `resolve().is_relative_to(workspace_path)`。

**面试官追问 2（真实压力追问 — 网易互娱 / 携程）**：*“如果仓库规模扩大到几百万行、十几个微服务，光靠 Agentic Search 搜代码慢且费 Token，你会怎么演进？”*

**应对思路**：绝不教条排斥索引，而是按场景分层混合：① **热点工作区文件**：保持实时 `GrepTool`/`FindTool` 直接读当前 Worktree，确保刚改完的代码 100% 准确；② **跨文件调用图**：引入只读 **LSP / Tree-sitter 符号索引工具**（如 `find_references`、`go_to_definition`），1 次调用替代 5 次盲目 grep；③ **非代码知识库（Wiki/设计文档/历史 Issue）**：才使用分块语义检索 + Rerank，并用元数据过滤版本号与模块归属。

---

## K-22. 【多项目横向对比 & 个人贡献】对比简历上的两个核心项目（Keeper vs BlindTalk），在架构设计上有哪些本质差异？上线量级、最难工程痛点以及为何选择 Agent 方向怎么诚实讲出含金量？

- **来源类型**：`真实面经归纳题` | **题型**：`项目深挖题` | **难度**：`进阶` | **独立面经频次**：`8` 篇（快手, 月之暗面（Kimi）, 百度, 美团, 虾皮（Shopee））
- **Keeper 源码定位**：`keeper/orchestrator/router.py`、`keeper/orchestrator/worker/worktree_isolation.py`、`keeper/context_engine/assembler.py`（状态：`综合`）

### 1～2 分钟面试口播

> 这类“跨项目对比 + 个人贡献核查 + 为什么选 Agent（别讲大趋势）”的问题，本质上是在验两件事：**第一，你是真的亲手趟过坑、还是照抄 Demo；第二，你的工程抽象能力能不能跨越具体语言和业务场景**。

第一，**简历上两个项目（Keeper vs BlindTalk）的本质设计差异**，我会从“**非确定性推理编排 vs 确定性高并发底座**”一条主线讲透：
- **Keeper（Python 多 Agent 编排与 Harness 项目）**解决的是**不确定性长链路自动化协作**（面向多人飞书/GitHub 协作修代码），核心矛盾是“模型会跑偏、并发会改串文件、长对话会忘需求且打穿 Prompt Cache、模型自己跑测试会作弊”，所以架构重心放在 **Harness 确定性外壳**——只读 Router 与隔离 Worker 权责拆离、SQLite 约束账本与末轮 `drain` 防漏追问、双 Git Worktree 独立干净基线验收、两阶段前缀保活与自动压缩、以及全链路离线 Eval 门控；
- **BlindTalk（Java 后端工程项目）**解决的是**高并发确定性业务治理与可靠性**（Spring Boot + MySQL + Redis + RocketMQ + SSE），核心矛盾是“高并发写锁争用、异步任务状态一致性与容器优雅停机恢复”，所以架构重心放在**高并发后端底座**——消行锁死锁、状态机幂等、分布式租约 Checkpoint 恢复与全链路压测治理。
- **两者合在一起正是 Java + Agent 后端的完整拼图**：Keeper 证明我懂 Agent 内核与 Harness 治理，BlindTalk 证明我具备把它演进成多租户高并发生产服务的 Java 工程功底。

第二，**面对“上线了吗？使用人数和量级多大？”绝不吹牛，用“真实场景 + 受控实证”坦诚作答**：明确说明两者均为个人主导研发的深度工程项目，没有虚构线上百万 DAU；但不是玩具 Demo——Keeper 基于真实 Git 仓库、真实单测与可复现评测集验证了并发写隔离（6 路并发 100% 拦截脏补丁）、崩溃幂等恢复与成本优化（Prompt Cache -72.1%），BlindTalk 基于本地 Docker 真实中间件完成受控压测验证（QPS 117.6→848、行锁等待 -94.9%、恢复 28.36s→5.51s）。**所有数字我都清楚测试边界与前置条件，欢迎直接按源码和实验细节追问。**

第三，**为什么选 Agent 方向（不讲空洞“AI 是大趋势”）？** 从自身软件工程背景出发：传统后端做的是“把确定性规则翻译成稳定高并发代码”，而在真正用 AI 辅助写代码时，我发现瓶颈早已不是模型单次问答聪明与否，而是**一旦放进多轮、多工具、多用户协作的真实工程环境里，上下文退化、并发冲突、不可复现和越权风险会全面爆发**。用我熟悉的后端系统思维（状态机、事务隔离、缓存、熔断、可观测、压测评测）去给概率型大模型套上确定性工程外壳（Harness），既能发挥我在后端系统设计上的优势，又切中当下 Agent 从 Demo 走向生产的真正硬骨头。

### 一、考察点

1. **项目真实性与个人掌控度**：通过横向对比两个项目、追问“哪个模块是你亲手写的 / 最难的坑是什么”，瞬间区分“真做过工程”与“背包装简历”。
2. **技术迁移与架构抽象力**：考察能否把不同技术栈（Python Agent vs Java 后端）的设计取舍提炼到统一的分布式与系统工程视角。
3. **诚实度与边界意识**：大厂面试官（尤其 Kimi、字节、美团）极其反感虚构“日活十万”“线上 100% 解决率”，坦诚交代个人项目边界反而能建立极高信任度。

---

### 二、Keeper vs BlindTalk 核心架构设计横向对比

```mermaid
flowchart TB
    subgraph Keeper["项目一: Keeper (Python 多 Agent 编排与 Harness)"]
        K1["核心矛盾: 概率模型跑偏 · 并发串写 · 假绿验收 · Cache 失效"]
        K2["架构重心: 确定性 Harness 外壳<br/>只读Router + 隔离Worker · 约束账本 · 双Worktree验收 · 两阶段前缀压缩"]
        K3["验证口径: 真实Git/单测 + 离线对照集<br/>(Cache -72.1% · 8路只读 -72.2% · 6路并发100%拦截)"]
        K1 --> K2 --> K3
    end

    subgraph BlindTalk["项目二: BlindTalk (Java 高并发后端底座)"]
        B1["核心矛盾: 并发写锁争用 · 异步任务状态一致性 · 停机恢复慢"]
        B2["架构重心: 高并发后端治理<br/>Spring Boot + MySQL/Redis/MQ · 租约Checkpoint · SSE流式推送 · 优雅停机"]
        B3["验证口径: 本地Docker真实中间件受控压测<br/>(QPS 117.6→848 · 行锁等待 -94.9% · 恢复 28.36s→5.51s)"]
        B1 --> B2 --> B3
    end

    Keeper -. "能力互补: 面向 Java + Agent 后端生产平台演进 (见 K-19 / SD-09)" .-> BlindTalk
```

| 对比维度 | Keeper（Agent 编排 / Harness 视角） | BlindTalk（Java 后端工程视角） | 面试可自然提炼的共性工程能力 |
| :--- | :--- | :--- | :--- |
| **核心不确定性来源** | LLM 概率决策、工具副作用、长上下文退化、用户多轮中途改口 | 高并发流量突刺、数据库行锁/死锁、网络抖动、节点优雅/硬停机 | 都用**显式状态机 + 持久化真相源 + 幂等边界**驯服不确定性 |
| **并发隔离机制** | 同工单串行 Lane + 跨工单前后台池隔离 + Git Worktree 文件隔离 | MySQL 细粒度乐观锁/去热点 + MQ 削峰解耦 + 分布式租约防脑裂 | 严守“同一共享可变状态单一写入者”原则 |
| **验证与质量门控** | 干净基线 Worktree 独立验收 + 离线多架构对照 Eval（防负优化） | 真实中间件压测前后对比 + 故障注入恢复耗时量化 | 坚持**用可复现量化实验说话，不靠体感拍脑袋** |
| **当前诚实边界** | 单机 `asyncio + SQLite WAL`；Worktree 非内核沙箱；不含 Skill 自进化 | 聚焦单用户高并发异步任务，本地受控压测非公网百万 QPS 生产流量 | 清楚短板与向生产分布式多租户演进的明确路径 |

---

### 三、高频压力拷打拆解：“最难的工程痛点是什么？”

不要泛泛说“调 Prompt 很难”或“学框架很难”——**用一条完整的“现象 → 定位 → 方案 → 量化验证”硬核故事回答**（推荐直接准备 Keeper 里以下二选一，或双杀）：

1. **最难工程痛点 A（长任务并发改口 & 末轮漏追问）**：
   - **痛点**：多人飞书/GitHub 协作修码时，用户经常在模型快出最终答案的前半秒追加一条新限制或推翻早期要求；普通异步队列极易出现“模型漏看末轮追问就结单”或“上下文压缩后把早期旧需求和最新改口揉成一团”。
   - **定位与解法**：把需求约束从脆弱的纯对话历史里抽离成 **SQLite 递增 `seq` 约束账本**（严禁旧事件覆盖新事件），并在架构上设计 **双防线防漏**：`AgentLoop` 即将 `break` 结单前先原子 `drain()` 邮箱（第一道），`WorkerPool._finish()` 在数据库结单事务内复查 `has_unprocessed_events()`（第二道），发现窗口期新消息直接拒绝结单重入队续跑。
2. **最难工程痛点 B（“省了 Token 反而把模型搞笨了”的负优化识别）**：
   - **痛点**：做海量工具渐进式披露（Deferred Tool Search）时，工具定义 Token 表面骤降 **92.9%**，直觉看是巨大优化；但跑完离线基准对照后，发现模型因多了一跳工具检索导致任务通过率反而下滑。
   - **收获与解法**：这促使我建立了**帕累托多维 Eval 质量门控**（同时卡“任务通过率 + Token 成本 + 步数”），果断将工具渐进披露默认关闭，仅保留经对照验证正收益显著的 Skill 渐进披露和两阶段前缀缓存保活（-72.1% 成本且通过率不降）。

---

### 四、工程边界与诚实核查表

| 面试官尖锐追问 | 错误答法（踩雷） | 正确高分答法（诚实 + 硬核） |
| :--- | :--- | :--- |
| **“你的项目上线了吗？多少人在用？”** | 含糊吹嘘“团队内部几十人在用”或编造 DAU | 坦诚说明是个人深入研发的工程项目，未对外大规模商用；紧接着把话题引到**真实工程问题、可复现的真实仓库/中间件压测与消融评测数据**上，展示解决生产级难题的方法论 |
| **“工具服务/开源底座哪些是你写的？”** | 把开源底座代码全揽成自己从零写的 | 主动拆分：复用开源底座的基础通信与通用工具封装，自己核心从零设计与实现的是 **Orchestrator 编排层（Router/PolicyGate/Store/Watchdog/Worktree 双隔离验收）、两阶段 Context Engine、Eval 对照与脱敏 Tracing**（可当场翻源码讲清类与方法） |
| **“为什么选 Agent 方向？（别讲大趋势）”** | “大模型是未来风口，行业前景好” | 从自身工程痛点切入：用后端系统工程能力（状态机、隔离、缓存、幂等、评测）去解决概率模型落地生产时最痛的**确定性、成本与可靠性问题**，是自己既有 Java 后端积累和 AI 结合的最优交汇点 |

---
