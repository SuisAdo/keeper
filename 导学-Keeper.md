# 导学-Keeper

> 本导学基于本地仓库 `c:\study\keeper` 当前实现整理（最新提交 `00fbc96`）。结合你已熟悉单 Agent 底座（主循环、上下文引擎、工具体系、缓存与追踪）的前提，本导学重点聚焦 **事件驱动多 Agent 编排层、隔离代码修复与独立验收、异常治理与端到端四臂评测**，帮你用最短时间打通“读懂源码 → 讲透架构 → 抗住深挖”。

---

## 1. 前置知识（面试高频标注）

| 知识点 | 为何需要 | 在本项目中的位置 | 高频度 |
| :--- | :--- | :--- | :---: |
| Python `asyncio` 事件循环与任务取消 | 理解非阻塞事件总线、按话题分片互斥锁、前后台双并发池以及外部取消信号传播 | `keeper/orchestrator/pipeline/bus.py`、`keeper/spine/scheduler.py`、`keeper/orchestrator/worker/pool.py` | 极高 |
| 多 Agent 编排模式（Orchestrator–Worker） | 解释为什么对外表现单入口、对内必须按任务隔离执行会话与工具权限，以及如何降低路由开销 | `keeper/orchestrator/router.py`、`keeper/orchestrator/pipeline/bus.py` | 极高 |
| 上下文工程与 Prompt Cache 前缀稳定性 | 解释两阶段组装如何避免缓存失效、如何在 Token 预算裁剪时保持工具调用链成对完整，以及如何处理多轮改口撤销 | `keeper/context_engine/assembler.py`、`keeper/orchestrator/worker/context.py`、`keeper/token_wise/cache_optimizer.py` | 极高 |
| Git Worktree 与补丁重放隔离 | 解释并发代码修复如何做到互不串写，以及为什么必须在干净基线独立重放补丁回归验证以阻断模型自验收假阳性 | `keeper/orchestrator/worker/worktree_isolation.py`、`keeper/orchestrator/worker/pool.py` | 极高 |
| SQLite WAL 事务与状态机持久化 | 理解存算分离、原子事件落盘、崩溃重启后的在途工单恢复与幂等防重放 | `keeper/orchestrator/store.py`、`keeper/orchestrator/watchdog.py` | 高 |
| Function Calling / MCP 协议与工具副作用契约 | 理解外部工具如何接入、如何按读写副作用分级执行并行读与串行写，以及工具过多时的按需披露 | `keeper/agent/tools/execution.py`、`keeper/agent/tools/mcp.py`、`keeper/agent/tools/tool_search.py` | 高 |
| Agent Evaluation Harness（受控离线对照评测） | 解释如何用冻结配置、同负载四臂对照与质量前置门禁衡量架构收益，而非凭体感调优 | `benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/claims.py` | 高 |
| Webhook 签名校验与 RBAC 策略门禁 | 理解多源外部事件接入的安全边界、防自回声、防提示词注入隔离与观察/自动模式切换 | `keeper/orchestrator/forge/webhook_server.py`、`keeper/orchestrator/pipeline/admission.py`、`keeper/orchestrator/pipeline/policy.py` | 中高 |

---

## 2. 重点亮点与学习顺序（先看这个）

| 亮点标题 | 为什么重要 | 通用技术关键词 | 先看哪些文件 | 建议学习顺序 |
| :--- | :--- | :--- | :--- | :---: |
| 多 Agent 动态编排与容错直通 | 解决单会话多任务串扰与逐条路由高开销的双重矛盾，是整个项目最核心的架构辨识度 | 事件总线、主从编排、订阅直通、突发微批合并、单次退回重路由、跨渠道续接 | `keeper/orchestrator/service.py`、`keeper/orchestrator/pipeline/bus.py`、`keeper/orchestrator/router.py` | 1 |
| 长程上下文连续性与前缀缓存优化 | 解决多轮执行中的早期约束遗忘、用户中途改口冲突、末轮并发追问丢失与缓存抖动 | 两阶段上下文组装、工具调用链完整裁剪、有效约束状态账本、滚动断点 Prompt Cache | `keeper/orchestrator/worker/context.py`、`keeper/agent/loop/main.py`、`keeper/context_engine/assembler.py`、`keeper/token_wise/cache_optimizer.py` | 2 |
| 沙箱代码修复与独立回归验收闭环 | 解决代码 Agent 自验收假阳性与并发写冲突，并用失败日志环境反馈驱动多轮迭代修复 | Git Worktree 双隔离、干净基线补丁重放、环境反馈迭代修复、补丁摘要校验、人工审批交付 | `keeper/orchestrator/worker/worktree_isolation.py`、`keeper/orchestrator/worker/pool.py` | 3 |
| 运行时并发治理与目标偏离熔断 | 解决单轮多工具写冲突、长短任务互相阻塞，以及 Agent 陷入死循环、越界修改或进程崩溃 | 读写副作用分级并发、前后台双并发池、SQLite WAL、外部 Watchdog 六类熔断、崩溃恢复 | `keeper/agent/tools/execution.py`、`keeper/orchestrator/watchdog.py`、`keeper/orchestrator/store.py` | 4 |
| 受控多臂评测与全链路可观测 | 证明架构改动不是“拍脑袋”，而是有同负载对照、质量前置防刷榜门禁和低开销追踪支撑 | Evaluation Harness、冻结实验清单、四臂六场景同负载对照、质量前置门禁、全链路 Tracing | `benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/packs/orchestrator/experiments.py`、`benchmarks/keeperbench/claims.py` | 5 |

---

## 3. 必备知识点

- [ ] **总装配与全链路走向**：能画出“飞书/Webhook 接入 → 幂等去重 → 准入与 RBAC 策略门禁 → 订阅直通或批处理路由 → Worker 隔离执行 → 独立 Verifier 验收 → 人工审批交付”的完整数据流与状态流转。
- [ ] **单入口与多 Agent 的关系**：能清晰解释“对外单入口认知减负 + 对内隔离会话与权限分离”，以及单会话 Agent 在交错事件下为何大面积失效。
- [ ] **幂等锁与并发竞态**：能说清为什么幂等去重必须在 `thread_key` 分片锁之外（防止 Webhook 重试被在途路由阻塞超时），而新事件归属必须在锁内串行。
- [ ] **订阅直通与防乒乓循环**：能讲透同话题追问如何绕过路由层直达原 Worker、超范围插话如何经工具交还总线重鉴权，以及单事件最多退回 1 次的防死循环硬约束。
- [ ] **长程需求连续性三大隐患**：能讲清为什么此前会出现“第三轮忘目标”“末轮吞追问”“长草稿截断”，以及分别对应哪三层防线（首条用户消息落盘 + 有效约束账本 + 末轮 `drain` 双重清点 + 版本化全文成果库）。
- [ ] **修复与验收分离闭环**：能讲透为什么不能信任修复 Worker 自报测试通过，独立干净基线重放补丁的流程，以及验收失败后如何构造 `VERIFIER_FEEDBACK` 驱动原 Worker 下一轮修复。
- [ ] **六类熔断与崩溃恢复**：能背出 Watchdog 监控的三类运行故障（心跳超时、连续同错、费用超限）与三类目标偏离（动作循环震荡、越界文件修改、验收停滞），以及重启恢复如何做到 0 丢失、不重复派发。
- [ ] **读写副作用并发契约**：能解释 `READ / WRITE / EXECUTE / EXTERNAL` 分类如何实现纯读并发扇出且结果保序、写入串行屏障及失败级联取消。
- [ ] **评测口径与证据边界**：能准确说出四臂对照的 4 个臂、6 个场景与关键指标，并主动界定“离线脚本化模型验证控制流与架构收益，不等同于线上生产 SLA”。

---

## 4. 推荐阅读（结合仓库）

| 主题 | 通用技术点 | 建议阅读位置 | 预计时间 | 读完能回答什么 |
| :--- | :--- | :--- | :---: | :--- |
| 系统总装配入口 | 依赖注入、生命周期管理、Webhook 与后台任务启停 | `keeper/orchestrator/service.py` | 20 分钟 | 整个守护进程启动后有哪些常驻协程？外部事件和 CLI 控制指令如何汇入同一执行闭环？ |
| 准入、策略门禁与事件总线 | 幂等去重、防自回声、RBAC 鉴权、分片锁、微批合并、单次退回重路由 | `keeper/orchestrator/pipeline/admission.py`、`keeper/orchestrator/pipeline/policy.py`、`keeper/orchestrator/pipeline/bus.py` | 40 分钟 | 为什么重试 Webhook 不会阻塞健康检查？突发 14 条消息怎么合并成 1 次路由？退回机制如何防止乒乓循环？ |
| 只读协调层与跨来源关联 | 工具权限隔离、全局工单摘要、批处理路由、跨渠道授权附着与审批交付 | `keeper/orchestrator/router.py` | 35 分钟 | Router 为什么不持有写文件/Shell 工具？GitHub 维护者评论如何安全续接飞书里创建的工单并继承约束？ |
| 有效约束账本与执行池闭环 | 状态账本工具、末轮追问防丢、版本化长成果、纯确认静默与验证反馈重试 | `keeper/orchestrator/worker/context.py`、`keeper/orchestrator/worker/pool.py`、`keeper/agent/loop/main.py` | 50 分钟 | 用户中途改口撤销旧约束后 Worker 怎么知道以哪条为准？末轮并发追问为什么不会丢？验收失败日志怎么反馈回 Worker？ |
| 双工作树隔离与独立验收 | Git Worktree 生命周期、补丁提取与摘要校验、干净基线测试执行与清理 | `keeper/orchestrator/worker/worktree_isolation.py` | 25 分钟 | 6 路并发修码如何互不串写？为什么必须从基准提交新建干净目录重放补丁？临时目录失败时如何防残留？ |
| 外部监工与存算分离恢复 | 心跳上报、六类熔断判定、SQLite WAL 事务与重启恢复 | `keeper/orchestrator/watchdog.py`、`keeper/orchestrator/store.py` | 35 分钟 | Watchdog 如何区分正常多步思考与动作循环震荡/验收停滞？进程崩溃重启后在途工单如何无重复恢复？ |
| 底座衔接（复习抽查） | 两阶段上下文组装、四断点滚动缓存、工具副作用并发契约与 MCP 适配 | `keeper/context_engine/assembler.py`、`keeper/token_wise/cache_optimizer.py`、`keeper/agent/tools/execution.py`、`keeper/agent/tools/mcp.py` | 30 分钟 | Prompt Cache 为什么选这 4 个断点？工具裁剪怎么不破坏调用配对？MCP 取消异常泄漏怎么防？ |
| 四臂对照与评测门禁 | 冻结清单、同负载事件重放、四臂对比逻辑、质量前置防刷榜门禁 | `benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/packs/orchestrator/experiments.py`、`benchmarks/keeperbench/claims.py`、`benchmarks/keeperbench/README.md` | 40 分钟 | 四臂对比如何保证公平？为什么能拦住省 92.9% Token 却掉点的改动？离线评测的边界是什么？ |

---

## 5. 自学提醒

若某文件或原理看不懂，请继续追问 AI；本技能负责给学习路径与题目，不提供逐行讲解。

---

## 6. 项目技术定位

**后端 / AI（交叉方向，偏 Agent Runtime & Harness 工程）**：项目本质是用后端系统工程方法（异步事件总线、状态机持久化、并发隔离、熔断恢复、受控实验评测）把概率型大模型约束为可审计、可恢复、可验证的常驻多 Agent 研发维护系统。

---

## 7. 核心原理解析

### 原理 1：多 Agent 动态编排与容错直通
- **问题**：单会话 Agent 同时处理多个群聊与仓库事件时，不同任务的日志与上下文互相污染且工具权限耦合；而传统双层架构若每条追问都重新经过协调模型，会产生高昂的重复路由成本与延迟。
- **机制**：拆分只读协调层（仅负责分流、跨任务关联与审批交付，隔离写与命令执行权限）与按任务隔离会话的后台执行层；活跃话题建立持久化订阅使同线程追问直通原 Worker，突发同权限请求按时间窗微批合并；当直通 Worker 识别到超范围新话题时，通过专用工具交还事件总线重新鉴权路由，并以单事件最多退回 1 次阻断乒乓循环。
- **在本项目中的落点**：`keeper/orchestrator/pipeline/bus.py`（`EventBus.publish`、`_collect_batch`、`republish_returned_event`）、`keeper/orchestrator/router.py`（`OrchestratorRouter.handle_event_batch`、`link_ticket_context`）与 `keeper/orchestrator/worker/context.py`（`ReturnEventTool`）。

### 原理 2：长程上下文连续性、约束消解与前缀缓存稳定
- **问题**：多轮长链路执行中，早期约束容易在历史裁剪或工具输出膨胀中被挤出窗口，用户中途改口或撤销需求会与历史轨迹冲突，末轮推理期间到达的新追问还可能因竞态被丢弃；同时动态改动前序消息或工具列表会反复击穿 Prompt Cache。
- **机制**：采用两阶段上下文组装——先并行构建稳定的系统与工具前缀，再按剩余 Token 预算裁剪历史并保持 `tool_call / tool_result` 成对完整；在任务层维护独立事件与有效约束状态（区分初始目标、有效决定、已撤销项与待处理追问），并在主循环退出前与结单前执行双重未读追问清点；对超过摘要长度的草稿与补丁按版本无损落库；结合四断点滚动尾部缓存策略最大化前缀复用。
- **在本项目中的落点**：`keeper/context_engine/assembler.py`、`keeper/token_wise/cache_optimizer.py`、`keeper/orchestrator/worker/context.py`（`TicketContextTool`）、`keeper/agent/loop/main.py` 与 `keeper/orchestrator/store.py`（`ticket_events`、`ticket_artifacts`）。

### 原理 3：隔离代码修复、干净基线独立验收与环境反馈纠错
- **问题**：代码 Agent 在同一工作目录并发修复会互相覆盖修改，且模型在修复目录自跑测试存在“删改断言、依赖未提交脏环境”的自验收假阳性风险。
- **机制**：每张代码修复工单基于固定基准提交创建独立 Git Worktree 执行修改；修改结束后提取补丁与 SHA-256 摘要，再从同一基准提交另起干净临时 Worktree 重放补丁并运行配置好的验收命令；若验证失败且未达重试上限，将失败退出码与日志摘录作为环境反馈事件写回原 Worker 驱动下一轮修复；通过验收后默认停在待审批态，审批交付时再次校验补丁摘要一致性。
- **在本项目中的落点**：`keeper/orchestrator/worker/worktree_isolation.py`（`TicketWorktreeManager.prepare_repair_worktree`、`verify_in_clean_worktree`）与 `keeper/orchestrator/worker/pool.py`（`_verify`、`_finish_verification`）。

### 原理 4：读写副作用并发契约与运行时异常熔断
- **问题**：单轮多工具调用若盲目并行会引发文件写冲突与外部副作用交错，全部串行又拉长推理耗时；同时长耗时后台修复与前台即时问答抢占资源，且无人值守运行容易出现心跳卡死、动作循环振荡、越界改文件或进程崩溃丢任务。
- **机制**：在工具层声明读写副作用属性与并发安全契约，仅对纯读调用做并发扇出（保序归并、失败统一取消），对写与命令执行加串行屏障；在调度层划分会话级串行队列与前后台双并发池；在存储与监工层用 SQLite WAL 持久化工单与心跳，外部异步 Watchdog 周期巡检心跳超时、连续同错、费用超限及动作循环/越界修改/验收停滞三类目标偏离并触发硬熔断，进程重启时扫描未终态工单无重复恢复。
- **在本项目中的落点**：`keeper/agent/tools/execution.py`、`keeper/spine/scheduler.py`、`keeper/orchestrator/watchdog.py`（`_check_goal_drift`、`recover_on_startup`）与 `keeper/orchestrator/store.py`。

### 原理 5：受控多臂离线评测与质量前置防刷榜门禁
- **问题**：仅靠少量手工问答或单一 Token 指标评估 Agent，容易误把“省了 Token 却降低任务通过率”的改动当成优化，也难以剥离路由、上下文与护栏各自带来的真实架构收益。
- **机制**：建立冻结配置的 Evaluation Harness，运行前锁定实验清单摘要；在编排层设计四臂六场景同负载对照（同一 Git 快照与完全一致的 37 条交错事件流，校验入库事件摘要一致），联合评估任务通过率、最新要求符合率、错派恢复率、末轮保留率、长成果完整率以及路由调用/模拟 Token/单任务打扰成本；在声明门禁层将实验完整性、测量有效性与正向宣称资格分离，要求效率优化必须满足任务质量不劣化的前提条件。
- **在本项目中的落点**：`benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/packs/orchestrator/experiments.py`、`benchmarks/keeperbench/claims.py`、`benchmarks/keeperbench/scorecard.py` 与 `keeper/tracing/`。

---

## 8. 关键设计决策

| 决策主题 | 备选方案 | 最终取舍 | 潜在风险 | 验证方式 |
| :--- | :--- | :--- | :--- | :--- |
| 状态存储选型：SQLite WAL vs Redis + PostgreSQL | 直接引入 Redis Streams + PostgreSQL 做分布式队列与状态存储 | 面向单仓轻量自托管定位，选用 `asyncio + SQLite WAL` 实现零外部依赖与事件/工单/约束/成果同库强一致事务 | 单机部署上限受限于单进程写入吞吐，不支持多实例横向扩展 | 通过 2,000 事件压测与 5/5 崩溃重启恢复实验验证单机可靠性；多租户 SaaS 演进路径清晰可迁至 Redis + PG |
| 同话题追问路由：全量走 Router vs 订阅直通 + 单次退回 | 每条群消息都交由 Router 模型重新判断归属 | 已订阅话题直通原 Worker，发现超范围新话题由 Worker 调用退回工具交还总线重鉴权，且每条事件硬限退回 1 次 | Worker 误判超范围会导致额外 1 次路由延迟；若不设上限可能与 Router 形成乒乓死循环 | 四臂对照验证：Router 调用由 35 降至 10 次（-71.4%），错派恢复率 100%，单测覆盖退回上限防循环 |
| 幂等去重与话题锁的先后顺序 | 将幂等入库放在按 `thread_key` 分片的互斥锁内部 | 将幂等去重提至分片锁外部，仅对真正的新事件按 `thread_key` 加锁串行归属 | 极短时间内同一事件并发到达需依赖数据库唯一键约束兜底原子性 | `test_in_flight_delivery_does_not_block_health_or_route_a_retry` 回归验证：在途路由期间重试请求毫秒级返回重复不超时 |
| 代码验收策略：Worker 自测通过即交付 vs 干净基线 Worktree 重放验收 | 信任 Worker 在修复目录执行 `pytest` 的返回结果直接生成 PR | 强制提取补丁并在干净临时 Worktree 重放后重跑验收命令，且默认需人工审批后才远端交付 | 每次验收多一次 Worktree 创建与全量单测时间开销 | 6 路并发修码实验：成功拦截 2 个错误补丁与 1 个空补丁，假阳性拦截率 100%，0 工作区串写与残留 |
| 目标偏离检测：每步调 LLM 裁判 vs 确定性规则 + 可插拔评估钩子 | 每轮心跳都额外调用独立裁判模型判断是否偏离目标 | 默认采用零额外模型开销的确定性检测（越界路径、动作循环重复计数、验收停滞计数），同时预留可插拔异步 `drift_evaluator` 钩子 | 语义隐蔽偏离（未触发路径越界或完全相同动作循环）在默认模式下覆盖有限 | `test_orchestrator_drift_and_batching.py` 与四臂对照验证确定性拦截 100%，并测试了自定义异步钩子生效 |

---

## 9. 量化与验证（含待测，建议）

### 已完成的本地离线验证（均有脚本与可复现报告）
- **单元测试与集成回归**：宿主机 `pytest` 覆盖编排、主循环、CLI、调度、成本、追踪与评测共 **532 项测试全部通过**，`ruff check .` 全仓 0 告警。
- **编排四项专项基准**（`python -m benchmarks.keeperbench.packs.orchestrator.experiments --output .keeper/evidence/keeperbench-orchestrator/report.json`）：
  - 准入与策略：2,000 次投递（200 重复），重复丢弃、自回声拦截、越权拒绝均 **100%**，`observe` 模式 0 误触发且 800/800 审计留痕；
  - 订阅直通对照：20 话题 × 6 轮，Router 调用由 **120 降至 20（-83.33%）**，模拟分发耗时降 **68.17%**；
  - 多工作树隔离与验收：6 路并发修码（真实 Git + `unittest`），3 就绪、2 验收失败、1 阻塞，假阳性拦截 **100%**、0 串写、0 残留；
  - Watchdog 熔断与恢复：三类故障注入命中率 **100%**，模拟崩溃重启恢复 **5/5** 在途工单（0 丢失）。
- **四臂六场景端到端同负载对照**（`python -m benchmarks.keeperbench.packs.orchestrator.e2e_comparison --output .keeper/evidence/keeperbench-orchestrator/e2e-comparison.json`）：
  - 统一 37 条交错事件、同一 Git 快照与 1,224 字符完整交付正文：单会话 Agent **1/6**、双层无直通 **5/6**、模拟旧版直通 **1/6**、完整版 Keeper **6/6**；
  - 完整版相较双层无直通：Router 调用 **35 → 10（-71.43%）**、每成功任务人工打扰 **10.60 → 4.67（-55.97%）**、模拟 Token **122,622 → 94,016（-23.33%）**，突发 14 条消息合并为 1 次路由，纯确认 0 通知。
- **底层运行时与成本微基准（来自同仓库既有评测 Pack 口径）**：
  - 8 路并发纯读工具中位耗时 **185.31ms → 51.50ms（-72.2%）**；
  - 稳定前缀 Prompt Cache 使单次验收成功任务估算成本下降 **72.08%**；
  - 开启全链路 Tracing 的 P95 额外开销为 **2.25ms**。

### 尚未实测与建议补充的验证项（`待测`）
- **真实大模型端到端四臂对照（`待测`）**：当前四臂六场景基准使用脚本化模型与本地 Forge 替身（报告中明确标注 `positive_claim_eligible = false`），建议在具备 API 预算时，选取真实开源仓库 10–20 个历史可复现 Issue，固定同一真实模型跑一次真实端到端修码通过率与平均修复耗时对照。
- **真实群聊与仓库 Webhook 联调录屏/日志留档（`待测`）**：建议在个人测试仓库与飞书测试群跑通 1 条“群聊提报 → 中途改口 → 独立验收 → 审批创建真实 PR/Issue”的完整链路，并导出 1 份脱敏 Tracing 截图作为面试现场展示证据。
- **多实例高并发压测与 SQLite 写锁拐点测试（`待测`）**：建议补充单机 SQLite WAL 在 20 / 50 / 100 并发写入下的锁等待 P95 曲线，用于在面试被问及“什么时候必须迁移到 PostgreSQL + Redis”时给出精确的容量拐点数据。
