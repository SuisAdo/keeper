# 项目专项 · 项目演进与系统设计

## K-19. 如果将 Keeper 从单机 asyncio + SQLite WAL 演进为多租户高并发 Java + Agent 后端平台（融合 BlindTalk 工程底座），架构应如何设计？

- **来源类型**：`项目衍生题` | **题型**：`场景设计题` | **难度**：`深入` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`keeper/orchestrator/service.py`、`keeper/orchestrator/store.py`、`keeper/orchestrator/pipeline/bus.py`、`keeper/orchestrator/watchdog.py`、`keeper/sandbox/boxlite_executor.py`（状态：`演进方向`）

### 1～2 分钟面试口播

> 首先把当前边界讲诚实：现在开源仓库里的 Keeper 是**单机 `asyncio` + SQLite WAL** 架构，靠本地 `.lock` 文件独占数据库宿主、内存字典做话题锁、宿主机 Worktree 跑验收，**当前没有运行 Redis、MySQL 或 RocketMQ**，它适合个人或小团队单仓库常驻维护。
如果要演进为服务成百上千团队的多租户高并发 Agent 平台，同时融合我 Java 后端项目（BlindTalk）的工程底座，我会采用**“Java 控制面 + Python Agent 执行面”的异构分层架构**，按五层拆解升级：
第一，**接入与状态持久化层（SQLite → MySQL + Outbox）**：所有表补齐 `tenant_id + repo_id` 复合分片键与逻辑隔离；入站 Webhook 去重升级为 MySQL 唯一索引 `(tenant_id, idempotency_key)` 加 Redis 布隆/短 TTL 前置挡板；工单建单、约束账本变更与任务派发放入同一本地事务写 `ticket_outbox` 表，由 Outbox Relay 可靠投递 RocketMQ，彻底解决 DB 写成功但派单消息丢失的双写不一致。
第二，**并发顺序与突发削峰（内存锁 → RocketMQ 顺序分区 + Caffeine/Redis 多级缓存）**：把单机 `EventBus._thread_locks` 演进为 RocketMQ 按 `hash(tenant_id + thread_key)` 路由的顺序消息队列，同话题天然顺序消费且支持短窗批量拉取合批，跨租户完全并行；租户 RBAC 策略、活跃订阅查询走 **Caffeine + Redis 两级缓存**，写后延迟双删或订阅事件驱动失效。
第三，**多实例容错与防脑裂（单机 Watchdog → 分布式 Lease + Fencing Token + Checkpoint）**：取消单机文件锁，Worker 抢占工单时向 DB/Redis 申请带 `owner_node`、`lease_expire_at` 和单调递增 `fencing_token` 的租约并定期续约；Watchdog 变为无状态高可用巡检服务，发现租约过期自动接管重派；状态写入时用 `WHERE fencing_token = ?` 乐观校验，彻底防止网络分区下旧僵尸节点回写覆盖新节点结果，并按迭代步落 Checkpoint 支持跨节点断点续跑。
第四，**高并发限流与成本熔断（Redis Lua 滑窗 + 分级降级）**：在 Java 网关层用 Redis Lua 脚本做“租户级 QPS + 并发槽位 + 日 Token/USD 预算”原子扣减与熔断；对模型网关故障做主备厂商熔断切换与降级。
第五，**执行沙箱强隔离（宿主机 Worktree → 无外网 microVM / gVisor 池）**：Python Worker 与验证执行器跑在无状态容器池，代码修改与单元测试全部下沉到预热好的无外网 microVM（Firecracker / BoxLite）或 gVisor 沙箱中执行，做到租户间文件系统、内核与网络 100% 隔离。

### 一、考察点与真实源码映射

考察系统架构演进视野，以及能否将 **Python AI Agent 编排经验（Keeper）** 与 **Java 高并发工程底座（MySQL + Redis + RocketMQ + Outbox + 限流熔断 + Spring AI Alibaba）** 有机融合，同时严格坚守诚实口径——绝不谎称当前 Keeper 已经跑了分布式中间件。

- **当前单机实现锚点（演进起点）**：
  - `keeper/orchestrator/service.py`：`KeeperService.start()` 通过 `file_lock(db.with_name(db.name + ".lock"), blocking=False)` 单机独占 SQLite，不支持多实例并跑。
  - `keeper/orchestrator/store.py`：`OrchestratorStore` 使用单机 SQLite WAL 短事务，写并发受单文件写锁与单机磁盘 IO 限制。
  - `keeper/orchestrator/pipeline/bus.py`：`EventBus._thread_locks` 为单进程内存 `WeakValueDictionary`，跨进程无法互斥同一 `thread_key`。
  - `keeper/orchestrator/watchdog.py`：`OrchestratorWatchdog.recover_on_startup()` 依赖进程重启扫描孤儿工单，不具备多节点在线脑裂防护（Fencing Token）。
  - `keeper/sandbox/boxlite_executor.py`：底座已抽象 `SandboxExecutor` 与 `BoxliteExecutor` microVM 能力，但 `TicketWorktreeManager.verify_in_clean_worktree` 默认仍在宿主机执行验证命令。

### 二、底层实现与核心流程图（多租户演进目标架构）

```mermaid
flowchart TB
    Client["飞书 / GitHub / Gitee / Web Console"] --> GW["Java 接入网关 (Spring Boot)<br/>签名校验 + Redis Lua 限流/预算熔断 + SSE/WS 推送"]

    subgraph ControlPlane["Java 高并发控制面 (Spring Boot + Spring AI Alibaba)"]
        Admission["准入与 RBAC 鉴权<br/>(Caffeine + Redis 多级缓存)"]
        MySQL[("MySQL 分库分表<br/>tenant_id 隔离 + 约束账本 + ticket_outbox")]
        Relay["Outbox Relay 事务外盒投递"]
        MQ[["RocketMQ 顺序分区队列<br/>ShardingKey = tenant_id:thread_key"]]
        Lease["分布式 Lease & Watchdog 集群<br/>owner_node + lease_expire + fencing_token"]
    end

    subgraph ExecPlane["Python Agent 执行面 (无状态 Worker 集群)"]
        RouterSvc["只读 Router 服务<br/>(可接入 Spring AI Alibaba / Python 编排)"]
        WorkerPod["隔离 Worker Pod (gRPC / MQ 消费)<br/>AgentLoop + ContextAssembler + Checkpoint"]
        VM["预热无外网 microVM / BoxLite 沙箱池<br/>Repair Worktree + Clean Verify Worktree"]
    end

    GW --> Admission
    Admission --> MySQL
    MySQL --> Relay --> MQ
    MQ --> RouterSvc
    MQ --> WorkerPod
    WorkerPod <--> VM
    WorkerPod -.心跳续约 + Checkpoint(带 fencing_token).-> MySQL
    Lease -.超时接管重派.-> MQ
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现（当前 Keeper 基线）** | 单机 `asyncio` + SQLite WAL 完整编排闭环（锁外去重、话题锁合批、约束账本、双 Worktree 验收、Watchdog 6 类熔断、5/5 重启恢复）；抽象了 `SandboxExecutor`/`BoxliteExecutor` 与 `command_runner` 注入点。 |
| **当前缺陷（为何不能直接扛多租户高并发）** | 单机 `.lock` 限制横向扩容；SQLite 单写锁在高并发多仓库场景会成为瓶颈；内存 `_thread_locks` 与本地 `repair` 目录无法跨机器迁移；默认宿主机验收无内核/网络强隔离。 |
| **未实现（明确标注为演进方案）** | MySQL 分库分表、RocketMQ Outbox、Caffeine + Redis 多级缓存、Redis Lua 滑窗限流与租户预算熔断、Fencing Token 分布式租约、Java 控制面 + Python 执行面跨语言调度、云端 microVM 预热池。 |
| **可优化演进方向** | 分三阶段渐进迁移：**阶段 1**（安全优先）：先保留单机控制面，把验收命令迁入 `BoxliteExecutor` 无网 microVM；**阶段 2**（状态外置）：将 `OrchestratorStore` 替换为 MySQL + Outbox + Redis Lease，实现控制面多副本高可用；**阶段 3**（异构融合）：Java 控制面承载多租户网关、RBAC、计费、SSE 与治理，Python Worker 专注 Coding Agent 与工具沙箱。 |

### 四、高频连续追问与应对

**面试官追问 1（小红书一面 XHS-024 真实高频题）**：*“多实例部署后，如果发生网络分区，旧节点以为自己还活着、新节点已经接管了同一张工单，怎么防止两个 Worker 同时改代码、回写结果造成脑裂覆盖？”*

**应对思路**：单纯靠 Redis 分布式锁（SET NX EX）防不住 GC STW 或网络分区导致的脑裂，必须引入 **Fencing Token（单调递增租约纪元 `lease_epoch`）**：① 每次租约抢占或 Watchdog 故障转移时，MySQL 事务原子自增该工单的 `lease_epoch` 并签发给新 `owner_node`；② 所有关键写操作（状态流转、Artifact 落盘、约束账本结算、PR 创建前检查）都带乐观条件 `WHERE ticket_id = ? AND lease_epoch = ?`；③ 旧僵尸节点恢复网络后尝试回写或提交 PR 时，因 `lease_epoch` 过期被数据库直接拒绝并触发本地自杀取消，同时外部 Forge 写接口携带 `(ticket_id, lease_epoch, patch_sha256)` 幂等键防重创 PR。

**面试官追问 2（字节 / 美团常见追问）**：*“为什么采用 Java 控制面 + Python Worker 混合架构，而不是全 Java（Spring AI Alibaba）或全 Python？”*

**应对思路**：按语言生态优势切分边界：**控制面**（多租户网关、高并发 SSE/WebSocket 连接维护、RBAC、计费限流、RocketMQ/Outbox 事务一致性、APM 治理）是 Java 生态的绝对主场，稳定性与团队协作规范成熟；而 **Agent 执行面**（MCP SDK、Coding Agent 工具生态、沙箱 SDK、离线 Eval Harness）在 Python 生态迭代最快。两边通过清晰的 Schema 契约（Protobuf/gRPC 或 RocketMQ JSON Event）解耦，控制面只关心工单状态机、租约、审计与预算，执行面专注推理循环与代码验收，互不拖累。

---

## K-20. 如果让你继续优化当前的 Keeper Agent 系统，你会优先从哪些方向入手？如何验证每次优化真正有效？

- **来源类型**：`真实面经原题` | **题型**：`项目深挖题` | **难度**：`进阶` | **独立面经频次**：`1` 篇（小红书）
- **Keeper 源码定位**：`benchmarks/keeperbench/harness.py`、`keeper/orchestrator/worker/worktree_isolation.py`、`keeper/orchestrator/watchdog.py`、`keeper/sandbox/boxlite_executor.py`（状态：`演进方向`）

### 1～2 分钟面试口播

> 如果继续迭代 Keeper，我不会盲目堆新功能，而是按 **“安全底线 → 效果可信度 → 复杂场景效率 → 规模化扩展”** 排成 P0 / P1 / P2 三个优先级，并且每一项改动都必须过量化门控才能默认上线。
**P0（必须最先做的两件事）**：第一是**验收沙箱强隔离与防删断言保护**——现在双 Git Worktree 隔离了文件改动，但单测命令默认还在宿主机跑；我会利用 `verify_in_clean_worktree` 已有的 `command_runner` 抽象，把验收默认切进无外网的 BoxLite microVM 或容器沙箱，并在打补丁验收前保护原有测试断言不被偷删，彻底堵死公网不可信仓库的安全和作弊口子。第二是**补齐真实多模型 Golden Set 回归评测**——现在四架构 6/6 和 6 路并发 100% 拦截跑的是离线脚本假模型（只证明代码护栏没漏洞），我会在此之上补一层夜间定时跑的真实 LLM 采样评测（Pass@k / Pass^k），把真实模型下的“歪楼漏退回率”“改口漏撤销率”和单任务真实成本一起量化出来。
**P1（拉高复杂长任务鲁棒性与性价比）**：第一，把 `OrchestratorWatchdog` 里已经预留的 `drift_evaluator` 异步回调接上轻量判别模型，每隔几步抽检模型有没有陷入 3 步以上换壳循环或偏离初始目标；第二，给大代码库补齐只读 LSP/Tree-sitter 符号跳转工具，并做大输出外置卸载（Tool Output Offloading）+ 批处理压缩，减少盲搜步数同时延缓击穿 Prompt Cache；第三，补齐宿主机 `DirectExecutor.exec` 在 `CancelledError` 下的子进程树回收。
**P2（多仓库规模化）**：再把单机 SQLite + 内存锁升级成 MySQL Outbox + Redis Lease + RocketMQ 分区调度，并接入 OTLP 集中式可观测大盘。
至于**怎么验证每次优化真正有效**，我坚持走 `KeeperBench` 的三条铁律：题集与验证规则事前冻结、跑挂超时样本强制留在分母防刷榜、三层门控把关——**质量指标（通过率、越界率、有效打扰比）绝不退化**，成本只认**“每成功解决一个任务的真实总成本”**。之前“工具按需披露”虽然省了 92.9% 的工具定义 Token，但导致通过率微降、延迟上升，就是被这套门控直接否决没默认开启的。

### 一、考察点与真实源码映射

小红书等大厂二面经典架构压轴题：考察候选人是否**清醒认识自己系统的真实短板**、具备 **ROI 驱动的优先级排序能力**，以及能否构建 **防止“自嗨式假优化”的验证闭环**。

- **现有优化挂载点（全部可在源码定位）**：
  - **验收沙箱挂载点**：`keeper/orchestrator/worker/worktree_isolation.py` 中 `TicketWorktreeManager.verify_in_clean_worktree(..., command_runner=...)` 已预留执行器注入接口，`keeper/sandbox/boxlite_executor.py` 已实现 `BoxliteExecutor` 微虚拟机执行器。
  - **语义跑偏挂载点**：`keeper/orchestrator/watchdog.py` 中 `OrchestratorWatchdog.__init__(..., drift_evaluator=...)` 已预留异步语义评估回调并在 `inspect_once()` 中带快照一致性校验（`self.store.get_heartbeat(tid) == hb`）。
  - **门控验证底座**：`benchmarks/keeperbench/harness.py` 中 `_run_comparison_block()` 与 `_write_trial_and_pair_summaries()` 实现配对对照、失败保留分母与证据核查。
  - **已知小缺陷修复点**：`keeper/sandbox/direct_executor.py` 中 `DirectExecutor.exec()` 仅在 `TimeoutError` 时 `process.kill()`，尚未在 `CancelledError` 路径回收子进程树（详见 K-21）。

### 二、底层实现与核心流程图（P0/P1/P2 演进与双轨验证闭环）

```mermaid
flowchart TB
    subgraph Roadmap["优先级优化路线图"]
        P0["P0 安全底线与效果可信度<br/>1. 验收默认切入无网 microVM + 保护原有测试断言<br/>2. 补齐真实多模型 Golden Set 回归 (Pass@k/Pass^k)"]
        P1["P1 复杂场景鲁棒性与性价比<br/>1. 落地 drift_evaluator 异步语义漂移检测<br/>2. LSP/Tree-sitter 符号跳转 + Tool Output Offloading<br/>3. 补齐 DirectExecutor 取消时子进程树回收"]
        P2["P2 多仓库高并发规模化<br/>1. SQLite → MySQL Outbox + Redis Lease + MQ<br/>2. OTLP 集中式 Trace + Badcase 自动聚簇"]
        P0 --> P1 --> P2
    end

    subgraph Verify["KeeperBench 双轨门控验证"]
        Off["轨道 A: 离线确定性基准 (PR 秒级 CI)<br/>验证并发锁 / 连续性 / 熔断代码 0 回归"]
        On["轨道 B: 真实 LLM 配对回归 (夜间/发版前)<br/>冻结 Golden Set, 失败留分母, 多次采样算均值方差"]
        Gate{"发布门控<br/>1. 通过率不降 (Pass^k >= Baseline)<br/>2. 单成功任务总成本下降或安全边界提升<br/>3. P95 延迟不恶化"}
        Off --> Gate
        On --> Gate
        Gate -->|未通过 e.g. 工具按需披露| Reject["拒绝默认合入 / 保留实验开关"]
        Gate -->|通过| Merge["合入默认配置并刷新基线"]
    end

    Roadmap --> Verify
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 离线确定性基准（37 事件四臂对照、6 路并发验收、5/5 恢复）与真实 DeepSeek API 缓存配对评测框架（`benchmarks/keeperbench/harness.py`）；`command_runner`、`BoxliteExecutor` 与 `drift_evaluator` 扩展钩子已就位。 |
| **当前缺陷** | 默认验收仍在宿主机进程；缺少跨多款真实商用大模型的自动化夜间 Golden Set 回归；语义漂移检测钩子默认未绑定裁判模型；超大仓库纯正则检索交互轮次偏高。 |
| **未实现** | 自动化的在线灰度分流与 Badcase 自动聚类平台；Skill 自主演化闭环（严格不做无依据的夸大承诺）。 |
| **可优化演进方向** | 严格按 P0 → P1 → P2 落地：先堵安全与评估短板，再提复杂任务效率，最后按真实多租户吞吐需求再引入分布式中间件，避免过早过度设计。 |

### 四、高频连续追问与应对

**面试官追问 1（真实压力追问 — 月之暗面 / 美团）**：*“真实 LLM 本身输出就有随机性，同一道题跑两次可能一次过一次挂，你怎么证明你做的某个优化带来的 +5% 通过率不是随机波动？”*

**应对思路**：单次跑分在 LLM 评测里毫无统计意义，必须从四个维度控方差：① **固定变量**：同一冻结题集、同模型版本、尽量固定低温度（如 `temperature=0`）并配对执行 Control vs Treatment（消除模型服务商不同时段波动）；② **多次采样指标**：每道题重复跑 `k` 次（如 `k=5`），同时汇报 `Pass@1` 均值、`Pass^k`（连续全通过率，最能暴露稳定性缺陷）与单成功任务均摊成本；③ **配对统计检验**：对配对差值做 Bootstrap 置信区间或 McNemar 检验，显著性不足绝不宣称正向收益；④ **错误归因拆解**：把失败拆成“基础设施/代码护栏失败”与“模型语义推理失败”，确保架构优化真正压低了目标根因桶。

**面试官追问 2（真实压力追问 — 小红书二面）**：*“为什么你不把‘给 Keeper 加上 Skill 自动总结与自进化’放进 P0 甚至 P1？”*

**应对思路**：因为开源协作仓库是多方公开输入场景，在没有高置信度离线评审和人工审批门禁之前，让 Agent 把单次修 Bug 轨迹自动沉淀为全局 Skill 极易引入**错误经验固化与提示词投毒**（把某个特定分支的临时 Hack 泛化成全局规则，反而拉低后续任务通过率）。按工程 ROI，先把 P0 的沙箱安全边界与真实多模型回归门控建稳，未来如果真要做经验沉淀，也应走“离线汇总候选草稿 → 维护者人工审核入库 → 过回归集再发布”的受控流程，而非黑盒自进化。

---
