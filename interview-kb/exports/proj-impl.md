# 项目专项 · 核心机制与源码深挖

## K-04. 用“话题订阅直通”跳过 Router 确实省钱，但如果用户在同一话题下突然聊歪、问了一个毫不相干的新问题怎么办？突发连发十几条消息又怎么防重复建单？

- **来源类型**：`项目衍生题` | **题型**：`项目深挖题` | **难度**：`深入` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`keeper/orchestrator/pipeline/admission.py`、`keeper/orchestrator/pipeline/bus.py`、`keeper/orchestrator/pipeline/policy.py`、`keeper/orchestrator/worker/context.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 订阅直通确实帮我们省了 71.4% 到 83.3% 的 Router 调用，但群聊里经常会歪楼，比如正讨论导出 Bug 草稿，有人顺嘴在同一话题问了句登录超时。我给 Worker 加了一个退回事件总线的动作：Worker 发现这条追问明显超出当前工单范围就调退回，系统会保留原工单的话题订阅和既有草稿不动（专门区分纯退回回合，不误报失败也不乱覆盖草稿），然后给这条消息打上‘跳过原订阅’标记，**强制重新走一遍权限检查**再交给 Router 单独建问答单；同时总线硬限制每条消息最多退回 1 次，防止 Router 和 Worker 来回踢皮球。
至于 1 秒连发十几条和平台重推 Webhook，我分三步拦住：第一步在**内存锁外面**先靠数据库唯一索引去重，重复 Webhook 毫秒级直接返回，不会卡在慢路由的锁外超时；第二步新消息按话题加锁串行处理，防止并发建出重复工单；第三步在短窗口里把同话题、权限兼容的连发消息合并成 1 次发给 Router，一旦遇到不同权限角色或者管理命令立刻切开绝不混批。压测里 14 条突发消息稳定合并成 1 次路由、0 重复建单。

### 一、考察点与真实源码映射

考察工程边界闭环能力：省钱优化（订阅直通）引入的语义漂移（歪楼）与安全隐患（借退回提权）、高并发连发竞态（重复建单）以及 Webhook 重试超时问题，是否全部通过确定性代码兜住。

- **锁外去重 + 话题锁 + 同权限合批**：`keeper/orchestrator/pipeline/bus.py` 中：
  - `EventBus.publish()` 在获取 `_thread_locks[thread_key]` **之前**先调用 `store.record_inbound_event_async(event)`（依赖数据库幂等键唯一约束），重复 Webhook 直接返回 `EventDispatchOutcome(..., duplicate=True)`，不阻塞在慢路由锁外。
  - `_collect_batch()` 在 `router_coalesce_window_ms` 窗口内扫描同话题积压队列，用 `can_batch()` + `batch_compatible()` 校验 `(channel, chat_id, thread_key)` 一致、`policy.actor_role` 一致且不混入管理命令或退回事件；遇到边界即刻 `break` 切开，最终交给 `OrchestratorRouter.handle_event_batch()` 只调用 1 次 Router LLM。
- **准入顺序与防提权**：`keeper/orchestrator/pipeline/admission.py` 中 `EventAdmissionFilter.classify()` 严格规定：**自回声过滤 → 显式斜杠命令（优先于订阅，保证 `/fix`/`/cancel` 必走鉴权）→ 活跃订阅直通（忽略 `exclude_ticket_id`）→ 退回事件强制归为 `EXPLICIT_COMMAND("rerouted_followup")`**，避免退回消息含 Bug 关键词时绕过权限直奔 `auto` 主动修复。
- **单次退回闭环**：Worker 调 `ReturnEventTool`（`keeper/orchestrator/worker/context.py`）触发 `store.return_followup()`（递增 `reroute_count` 并限死 `== 1`）；`WorkerPool._finish()` 识别 `turn.returned_only` 保持原工单状态与订阅不变；轮次结算释锁后 `EventBus.republish_returned_event()` 以 `exclude_ticket_id=from_ticket_id` 重跑完整 Admission + RBAC Policy 流程。

### 二、底层实现与核心流程图

```mermaid
sequenceDiagram
    participant User as 群聊 / Webhook
    participant Bus as EventBus
    participant Store as OrchestratorStore
    participant Policy as Admission + PolicyGate
    participant Worker as WorkerPool
    participant Router as OrchestratorRouter

    User->>Bus: publish(event)
    Bus->>Store: record_inbound_event_async (锁外唯一键去重)
    alt 重复事件
        Store-->>Bus: False
        Bus-->>User: duplicate (毫秒级返回)
    else 新事件
        Bus->>Bus: acquire _thread_locks[thread_key]
        Bus->>Policy: classify + evaluate
        alt SUBSCRIBED_THREAD (直通)
            Bus->>Worker: submit_subscribed_event (0 Router LLM)
            Note over Worker: 发现歪楼调用 ReturnEventTool
            Worker->>Store: return_followup (reroute_count=1 硬上限)
            Worker-->>Bus: 结算原工单(保持状态/草稿不变)后回调 republish_returned_event
            Bus->>Policy: exclude_ticket_id 重走完整 RBAC 鉴权
            Policy->>Router: _coordinate(单独建新单, preserve_subscription=true)
        else ROUTE_TO_COORDINATOR (新话题突发连发)
            Bus->>Bus: _collect_batch (同权限/非管理命令切批)
            Bus->>Router: handle_event_batch (1 次 Router LLM)
        end
    end
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 锁外 SQLite 唯一键去重；`WeakValueDictionary` 按 `thread_key` 分段异步锁；`batch_compatible` 同角色短窗合批（14 条突发合并为 1 次路由、0 重复建单）；单次退回重鉴权且原工单不误损（离线四臂对照省 71.4%~83.3% Router 调用）。 |
| **当前缺陷** | 歪楼识别依赖直通 Worker 模型主动调用 `return_event_to_router`；真实 LLM 面对边界模糊的插话可能遗漏退回而强行在原工单回答。`_thread_locks` 为单进程内存锁，无法跨进程互斥。 |
| **未实现** | 同一话题高频歪楼自动退订策略（如累计退回 3 次自动解绑订阅）；跨实例分布式锁与消息队列削峰（单机部署当前不依赖 Redis/MQ）。 |
| **可优化演进方向** | 在订阅直通前增加轻量启发式/向量相似度“跑题预警提示”注入 Worker Prompt；给订阅表增加退回计数阈值自动降级回 Router；多节点化时将 `_thread_locks` 与合批队列迁至 Redis + MQ 分区顺序消费。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“退回给 Router 重新分配时，为什么一定要重新走一遍权限检查，不能直接交给 Router 建新单吗？”*

**应对思路**：因为该消息首投走的是“已订阅老话题的普通追问”路径，普通 `MEMBER` 在已有工单下补充复现日志是被允许的；如果他在追问里夹带一条高危修复意图并被 Worker 退回，若退回后跳过 `OrchestratorPolicyGate.evaluate()`，就等于借歪楼通道绕过了维护者权限门禁。所以 `republish_returned_event()` 强制通过 `exclude_ticket_id` 重跑完整 `classify`（强制归为 `EXPLICIT_COMMAND`）+ `policy.evaluate()`，越权照样 100% 拦截。

**面试官追问 2（真实压力追问 — 蚂蚁 / 携程）**：*“突发合批把 10 条消息拼成 1 次 Router 调用，如果这 10 条里第 5 条是普通成员发的、前 4 条是维护者发的，或者第 6 条是 `/cancel`，怎么处理才不乱？”*

**应对思路**：`EventBus._collect_batch()` 按入队顺序逐条预览 `admission` 与 `policy.evaluate()`，调用 `batch_compatible(first, preview)` 检查：只要遇到 `policy.actor_role != decision.actor_role` 或非兼容命令（如 `/cancel`、`/approve` 等不在 `(None, "/fix", "/issue")` 内），立刻 `break` 终止当前批次，把后续事件留在 `queue` 中交由下一个拿到 `thread_key` 锁的协程独立处理。这样既绝不发生权限污染，也保证管理命令严格按顺序生效。

---

## K-05. 多轮修代码时，用户中途改口推翻了早期的要求，或者模型快写完回复那一秒又并发补了一条限制，怎么保证不冲突、不漏掉？

- **来源类型**：`真实面经归纳题` | **题型**：`项目深挖题` | **难度**：`深入` | **独立面经频次**：`2` 篇（字节跳动, 小红书）
- **Keeper 源码定位**：`keeper/orchestrator/store.py`、`keeper/orchestrator/worker/context.py`、`keeper/agent/loop/main.py`、`keeper/orchestrator/worker/pool.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 之前确实踩过两个坑：一是聊到第三轮历史一裁，最早的目标看不见了，而且用户改口后新旧要求都在聊天记录里打架；二是模型刚好生成完最终回复准备结单那两秒，群里新发来一句追问，结果被悄悄吞掉了。
解决改口冲突靠的是**工单级约束状态**：每条新需求和追问进执行池时，先由代码确定性地按递增编号记进数据库（不指望模型自觉记笔记）；模型发现用户推翻了旧要求，可以调用工具把旧编号标成‘已作废’，且代码禁止用旧编号撤销新编号；每轮调模型前都把‘最初目标 + 当前生效清单 + 还没读的新追问’置顶放最显眼位置。
解决末轮漏追问加了**两道保险**：第一道在主循环准备退出输出最终回复前，先原子扫一遍当前会话的收件邮箱，发现有新追问立刻塞进上下文再跑一轮；第二道在执行池准备落库结单前，再查一遍数据库看有没有‘已送达但没处理’的事件，有就拒绝结单、自动重新唤醒队列接着干。另外大草稿改成按版本号把全文存硬盘不截断，彻底治好了以前截断到 560 字的问题。

### 一、考察点与真实源码映射

考察长程多轮任务中两类极隐蔽的工程缺陷：**上下文压缩后的目标漂移/旧需求打架**，以及 **LLM 输出尾声的并发消息吞没竞态**。

- **工单级确定性约束账本**：`keeper/orchestrator/store.py` 中每条初始目标与追问进入 `WorkerPool` 时先由代码调用 `append_ticket_event()` 写入 SQLite（带单调递增 `seq` 与状态 `DELIVERED` → `READ` → `PROCESSED` / `SUPERSEDED`）；大草稿通过 `save_ticket_artifact()` 按版本号存全文，避免 `result_summary[:560]` 截断丢细节。
- **单向撤销与置顶注入**：`keeper/orchestrator/worker/context.py` 中：
  - `TicketContextTool.read_prompt()` 在 `store.ticket_transaction()` 内将 `DELIVERED` 标记为 `READ` 并拉取 `list_active_decisions(tid)`，把“任务目标 + 当前有效需求与限制账本 + 本轮新增待处理消息”置顶渲染。
  - `TicketContextTool.execute(supersede_event_ids=...)` 在事务内强校验 `older = {e.event_id for e in active if e.seq < latest.seq}`，严格禁止模型用旧事件撤销新事件或撤销未读事件。
- **末轮并发防丢双保险**：
  - **第一道防线（Loop 退出前原子 drain）**：`keeper/agent/loop/main.py` 中 `AgentLoop._run_agent_loop()` 在产出 `clean` 最终回复即将 `break` 前，检查 `if drain is not None and iteration < self.max_iterations:`，调用 `late_injected = drain()`，一旦发现模型生成期间到达的新追问，立即 `_merge_injected(messages, late_injected)` 并 `continue` 再跑一轮。
  - **第二道防线（Pool 结单事务内复核）**：`keeper/orchestrator/worker/pool.py` 中 `WorkerPool._finish()` 在同一 `store.ticket_transaction()` 内执行 `finish_read_events(tid)` 后立即复查 `store.has_unprocessed_events(tid)`；若在 `AgentLoop` 退出到结单落库之间的极短窗口仍有新事件入库，直接拒绝结单，重新 `_submit(ticket, busy=BusyPolicy.APPEND)` 唤醒续跑。

### 二、底层实现与核心流程图

```mermaid
sequenceDiagram
    participant User as 用户并发追问
    participant Store as OrchestratorStore (SQLite)
    participant Lane as Spine Lane Mailbox
    participant AgentLoop as AgentLoop._run_agent_loop
    participant Pool as WorkerPool._finish

    Note over AgentLoop: 模型正在生成最终回复...
    User->>Store: append_ticket_event(seq=N, state=DELIVERED)
    User->>Lane: submit(BusyPolicy.INJECT)
    AgentLoop->>AgentLoop: 生成 clean 回复，准备 break
    AgentLoop->>Lane: 第一道防线: drain()
    alt 邮箱有新注入且 iteration < max_iterations
        Lane-->>AgentLoop: 返回 late_injected
        AgentLoop->>AgentLoop: _merge_injected + continue 续跑一轮
    else 邮箱为空或已达迭代上限
        AgentLoop-->>Pool: 返回 TurnEnded
        Pool->>Store: 开启 ticket_transaction()
        Pool->>Store: 第二道防线: has_unprocessed_events(tid)
        alt 数据库仍有未处理 DELIVERED 事件
            Store-->>Pool: True
            Pool->>Lane: 拒绝结单，_submit(BusyPolicy.APPEND) 续跑
        else 无未处理事件
            Store-->>Pool: False
            Pool->>Store: save_ticket_artifact(全文版本) + 更新终态
        end
    end
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 确定性 SQLite 约束账本与递增 `seq` 单向撤销校验；每轮置顶注入有效账本；末轮 `drain()` + 结单事务 `has_unprocessed_events()` 双防线；版本化全文 `TicketArtifact` 落盘；离线四臂对照中目标连续性与末轮追问零丢失（口径为离线脚本化假模型对照）。 |
| **当前缺陷** | 触发 `manage_ticket_context(supersede_event_ids=...)` 仍依赖 Worker LLM 准确识别“哪条旧约束被推翻”；若用户用隐晦反问改口，真实模型可能漏调撤销导致新旧条款并存于有效账本。 |
| **未实现** | 自动化的约束语义冲突检测器（在不依赖主 Worker 自觉的前提下独立扫描账本矛盾）；多节点共享数据库下的分布式行锁与事务隔离（当前为单机 SQLite WAL）。 |
| **可优化演进方向** | 在 `append_ticket_event` 后增加低成本异步冲突提示（高亮可能与新追问冲突的旧 `event_id` 供 Worker 确认）；在用户侧展示当前生效约束清单卡片支持人工一键勾选作废。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“第一道保险发现末轮有新追问就继续跑，万一有人不停刷消息，这个 Worker 会不会永远退不出来一直烧钱？”*

**应对思路**：不会，系统有三层硬封顶：① 入口 `OrchestratorPolicyGate` 拦截非授权刷屏；② `AgentLoop._run_agent_loop()` 中第一道防线显式受 `iteration < self.max_iterations` 约束，达到迭代上限不再 `drain()` 而是走 `_synthesize_final_on_exhaustion()` 强制收敛，未消费消息留在邮箱转 `APPEND`；③ 外部 `OrchestratorWatchdog._check()` 实时监控单工单 `max_ticket_cost_usd` 与 `max_ticket_tokens`，超预算立刻强行中断。

**面试官追问 2（真实压力追问 — 字节二面 XHS-005）**：*“把有效约束账本每轮置顶塞进 Prompt，不会破坏系统前缀的 Prompt Cache 吗？”*

**应对思路**：这正是 Keeper 区分 **Phase A 稳态 System Prefix** 和 **每轮增量 User/Ticket Context** 的原因。约束账本不是拼接到 `system` 开头，而是由 `TicketContextTool.read_prompt()` 作为当轮 `user` 消息增量送入；前面不变的 `tools` 定义 + Phase A `system` 前缀（身份、引导、技能索引）以及之前轮次历史前缀的缓存断点完全不被打断。

---

## K-07. 代码修复时，怎么防止多个任务改串文件，又怎么防止模型自己跑测试“作弊凑绿灯”？测试没过怎么让它继续修？

- **来源类型**：`项目衍生题` | **题型**：`项目深挖题` | **难度**：`深入` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`keeper/orchestrator/worker/worktree_isolation.py`、`keeper/orchestrator/worker/pool.py`、`keeper/orchestrator/router.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 让多个修码任务共用主目录肯定互相覆盖，每次重新 `git clone` 又太慢占盘；另外让改代码的 Worker 自己跑测试汇报通过，很容易遇到三种假通过：它可能偷删测试断言凑绿灯、依赖目录里留着的临时脏文件碰巧跑过，或者压根没改代码就口头说修好了。
我的做法是把‘改代码’和‘验测试’彻底分到两个目录：主仓库永远只读不碰；每张修码单基于同一个基准提交开一个专属 Git Worktree 去改代码；改完提取完整补丁（把模型新建但没 `git add` 的文件也包进去，同时排除虚拟环境、缓存和 `.env` 密钥），算出 SHA-256 指纹，空补丁直接拦截阻塞；非空的话再基于同一个基准提交**另开一个全新干净的临时 Worktree** 打上补丁，按参数列表逐条执行维护者提前配好的测试命令，测完立即把临时目录删干净。
如果测试没过且还在最大重试次数内，就把裁剪后的关键报错封装成验收反馈发回原 Worker 让它接着改；同时比对相邻两轮的补丁指纹和报错日志，发现原地打转没进展就熔断喊人（而且留着原修复目录，人给一句提示就能接着改不用重来）。测试全绿也默认停在待审批，审批前再复算一遍补丁指纹防中途被篡改，只建待审 PR 绝不自动合并。6 路并发真实 Git + 单测验证里，2 个故意改错和 1 个空补丁 100% 拦住、0 串写 0 残留。

### 一、考察点与真实源码映射

考察 Coding Agent 的**并发文件系统隔离**、**防 Reward Hacking / 自验收假阳性设计**、**环境反馈闭环**以及对 **Worktree ≠ OS 沙箱** 的安全边界认知。

- **双 Worktree 生命周期与防篡改**：`keeper/orchestrator/worker/worktree_isolation.py` 中 `TicketWorktreeManager`：
  - `prepare_repair_worktree(ticket_id, base_sha)` 用 `_worktree_lock` 仅串行化 Git `worktree add/remove` 注册注销动作（补丁提取与验收可并行），并通过 `_check_repair()` 核对 `.git` 指针与 `git-common-dir` 绑定关系，防止模型删改 `.git` 污染主仓库索引。
  - `extract_patch()` 通过 `git add -A` + `git diff --cached --binary <base_sha>` 原子落盘 `candidate.patch` 并计算 SHA-256 指纹。
  - `verify_in_clean_worktree()` 先拦截空补丁（`exit_code=1, "empty patch"`），再另建临时 `verify-<uuid>` 目录执行 `git apply`，通过 `_run_command()` 按 `shlex` 拆解为 `argv` 直接 `create_subprocess_exec`（**不经 shell 解析外部文本**），结束时在 `finally` 块强制 `_remove_worktree(verify)` 清理临时目录。
- **失败反馈与停滞熔断**：`keeper/orchestrator/worker/pool.py` 中 `_verify()` 与 `_finish_verification()` 对比相邻轮次的 `patch_sha256` 与报错摘要；有进展且未达重试上限时将裁剪报错封装为 `TicketEventRole.VERIFIER_FEEDBACK` 推回原 Worker 续修；原地停滞累计达 `max_stagnant_verifications` 触发 `watchdog_goal_drift:verification_stagnation` 熔断阻塞，保留 `repair` Worktree 待人介入。
- **审批前二次核验**：`keeper/orchestrator/router.py` 中 `_patch_digest()` 与 `_deliver()` 在维护者 `/approve` 交付前重新校验磁盘补丁 SHA-256 与验收证据一致，默认仅创建待审 PR/Draft，绝不自动合入主干。

### 二、底层实现与核心流程图

```mermaid
flowchart LR
    Repo[("主仓库<br/>(只读不碰, base_sha)")] --> Prep["prepare_repair_worktree<br/>每单独立 repair/ 目录"]
    Prep --> Edit["Worker 改码"]
    Edit --> Extract["extract_patch<br/>含新建未暂存文件 + 计算 SHA-256"]
    Extract --> Empty{"空补丁?"}
    Empty -->|是| Block1["直接拦截 BLOCKED<br/>empty patch"]
    Empty -->|否| Clean["新建临时 verify-<uuid> Worktree<br/>基于同一 base_sha + git apply"]
    Clean --> Run["_run_command (argv 执行)<br/>维护者预配置单测命令"]
    Run --> Cleanup["finally: 立即删除 verify-<uuid>"]
    Cleanup --> Pass{"exit_code == 0?"}
    Pass -->|是| Ready["CANDIDATE_READY<br/>等待 /approve + 复算 SHA-256 建 PR"]
    Pass -->|否| Stag{"补丁指纹 & 报错<br/>连续无进展?"}
    Stag -->|是| Block2["熔断 BLOCKED<br/>保留 repair/ 等人工指引"]
    Stag -->|否且未超重试| Loop["回写 VERIFIER_FEEDBACK"]
    Loop --> Edit
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 双 Git Worktree（`repair` 持久化 + `verify-<uuid>` 阅后即焚）；空补丁拦截、补丁 SHA-256 审批前复核、失败日志反馈原 Worker、停滞熔断；6 路并发真实 Git + 真实单测验证中 2 个错改 + 1 个空补丁 100% 拦住、0 串写 0 残留（**明确口径**：触发改码由离线脚本化假模型驱动，Git 与单测为真实进程执行）。 |
| **当前缺陷** | `verify_in_clean_worktree` 默认在宿主机跑测试命令，Worktree 只隔离文件工作区，不隔离内核、进程、网络与宿主机敏感文件；若补丁同时修改了仓库内测试文件，仍需依赖 `scope_paths` 限制或人工 PR Review 识别“删断言式作弊”。 |
| **未实现** | 验收阶段默认强制启用无外网 microVM / gVisor 容器沙箱；测试文件只读挂载保护（禁止修码补丁触碰 `tests/` 或仅允许追加断言的 AST 检查）。 |
| **可优化演进方向** | 利用 `TicketWorktreeManager.verify_in_clean_worktree(..., command_runner=...)` 已有抽象，将验收执行默认切换至无网容器/BoxLite microVM；在 `extract_patch` 后增加受保护路径规则（如禁止删除已有 `assert` 行或修改 CI/测试配置）。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“你用 Git Worktree 隔离了文件，但单元测试命令本身还是在宿主机跑的对吧？万一恶意外部评论诱导模型往测试里塞了读宿主机敏感文件的代码，Worktree 拦得住吗？”*

**应对思路**：诚实回答：**拦不住**。Git Worktree 隔离的是文件工作区和代码并发写冲突，不是 OS 内核/网络沙箱。当前靠三层防线兜底：① 默认观察模式，仅白名单维护者可触发 `/fix` 和 `/approve`；② 直面外部评论的 Router 不具备写代码和跑命令权限；③ `verify_in_clean_worktree` 已抽象 `command_runner` 注入点、且底座已预留 `BoxliteExecutor` 微虚拟机接口，若开放给公网不可信仓库自动化运行，必须将验收迁入无外网、最小权限的 microVM/容器沙箱。

**面试官追问 2（真实压力追问 — 小红书 / 阿里）**：*“如果模型在 `repair` 目录里直接把单元测试文件里的断言删了，再打补丁到干净的 `verify` 目录，干净目录跑单测照样绿灯，这算不算被绕过了？”*

**应对思路**：问得非常到位！干净 Worktree 能 100% 拦住“依赖未跟踪脏文件”“口头撒谎没改代码”“改坏宿主机环境”三类假通过，但如果模型真把 `tests/` 的断言删了并打进补丁，单纯重放补丁确实会绿灯。当前有三层缓解：① `OrchestratorWatchdog._check_goal_drift()` 支持按工单配置 `scope_paths`（限制只能修改 `src/` 目录，碰 `tests/` 立即触发 `scope_violation` 熔断）；② 最终测试通过后停在 `CANDIDATE_READY` 必须人工审查 diff 后 `/approve`；③ 演进上可以在验收前强制从 `base_sha` 覆盖还原原有测试文件（只保留新增测试），从根源堵死删断言作弊。

---

## K-08. 模型一轮同时发起好几个工具调用怎么保证既快又不写冲突？如果后台任务跑着跑着卡死、陷入死循环或者整个进程崩了怎么办？

- **来源类型**：`真实面经原题` | **题型**：`故障排查题` | **难度**：`深入` | **独立面经频次**：`2` 篇（小红书, 美团）
- **Keeper 源码定位**：`keeper/agent/tools/execution.py`、`keeper/agent/tools/registry.py`、`keeper/orchestrator/watchdog.py`、`keeper/orchestrator/worker/pool.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 工具并发这边我给所有工具按副作用分了 5 类：只读、写文件、跑命令、调外部接口、未知（没标默认不安全排队）。模型一轮吐出多个工具调用时，严格按原顺序扫：遇到连续的‘安全只读’工具就打包并行跑、按原顺序收结果（只要有一个取消或异常，同批剩下的全部统一取消回收）；一遇到写文件或跑命令就停下来单独排队跑完，保证绝不把‘先写后读’重排成‘先读后写’。8 路只读工具并行实测，中位耗时从 **185.3ms 降到 51.5ms（快 72.2%）**。
调度上同一工单内部排队跑，跨工单拆成前台问答池和后台修码池（后台默认最多 3 个），两池不互借名额，防止长耗时修代码卡死普通群聊提问。
状态和心跳全部用短事务实时写进本地 SQLite WAL 数据库（读和写互不堵路，同步库操作放后台线程不卡主循环）。旁边的独立 Watchdog 定时检查 6 类问题：3 类硬故障（太久没心跳、连续报同一个错、花超预算）和 3 类跑偏（短窗口动作指纹重复死循环、改了工单限定目录外的文件、连续重测补丁和报错毫无进展）。如果整个进程意外崩掉重启，Watchdog 扫描数据库里还在进行中的孤儿工单，清掉旧心跳重新派回队列（修复目录完好就直接复用），故障注入里 **5/5 个中断任务全部零丢失恢复且不重复派单**。

### 一、考察点与真实源码映射

考察执行引擎并发安全、防死循环/防跑偏观测与崩溃恢复的工程闭环能力。

- **副作用分级与保序并发**：
  - `keeper/agent/tools/execution.py` 定义 `ToolEffect` 五态（`READ`、`WRITE`、`EXECUTE`、`EXTERNAL`、`UNKNOWN`）与 `ToolCapability(effect=ToolEffect.UNKNOWN, concurrency_safe=False)`（未声明默认保守串行）。
  - `keeper/agent/tools/registry.py` 中 `ToolRegistry.execute_many()` 扫描调用列表：仅当 `_is_concurrency_safe()` 返回 `True`（`effect is ToolEffect.READ and concurrency_safe`）时，把连续只读段按 `_max_parallel` 切片交给 `_execute_parallel()` 用 `asyncio.gather` 并发执行并按原序收结果；一旦某任务抛 `BaseException`（含 `CancelledError`），立即取消同批所有未完成兄弟任务并等待回收；遇到非安全工具立即串行执行，严禁重排“先写后读”。
- **Watchdog 6 类熔断与即时/周期双巡检**：`keeper/orchestrator/watchdog.py` 中 `OrchestratorWatchdog`：
  - **3 类硬故障（`_check`）**：预算超限（`budget_exceeded`：`cost > max_ticket_cost_usd` 或 `tokens > max_ticket_tokens`）、连续同签名工具报错（`error_loop`：`consecutive_tool_errors >= max_consecutive_tool_errors`）、心跳超时（`stall_timeout`：`idle > stall_timeout_s`）。
  - **3 类目标跑偏（`_check_goal_drift`）**：越界改文件（`scope_violation`：检查 `hb.touched_files` 是否越出 `scope_paths`）、短窗口动作死循环（`action_cycle`：连续无报错下检测长度 1 或 2 的循环如 `A→A→A` / `A→B→A→B`）、重测停滞（`verification_stagnation`）。
  - **双触发时机**：除定时 `_run()` 调用 `inspect_once()` 外，每次工具完成时 `WorkerPool._tool_event()` 同步回调 `_on_progress()`，防止短轮次在下次巡检前已完成越界修改。
- **SQLite WAL 崩溃重启恢复**：`recover_on_startup()` 调用 `store.mark_orphans_recoverable(reason="process_restart")` 扫描所有 `_IN_FLIGHT`（`DISPATCHED` / `RUNNING` / `VERIFYING`）孤儿工单，**主动 `delete_heartbeat(tid)` 清除旧进程过期心跳**（防刚恢复就被误判 `stall_timeout`），再调用 `worker_pool.resume_ticket()` 复用完好的 `repair` Worktree 续跑。

### 二、底层实现与核心流程图

```mermaid
flowchart TB
    subgraph ToolExec["ToolRegistry.execute_many 保序切批"]
        List["LLM 单轮返回多条 ToolInvocation"] --> Scan{"连续 READ 且<br/>concurrency_safe=True?"}
        Scan -->|是| Par["_execute_parallel 并发执行<br/>(任一取消/异常则级联取消同批兄弟)"]
        Scan -->|否: WRITE/EXECUTE/EXTERNAL/UNKNOWN| Seq["逐条串行执行<br/>严禁重排读写顺序"]
    end

    subgraph WD["OrchestratorWatchdog 双触发监控"]
        HB["WorkerPool._tool_event 写心跳<br/>(动作指纹 / touched_files / 连续错误 / 费用)"]
        HB -->|实时回调| Prog["_on_progress → _check_goal_drift<br/>越界 / 动作循环 / 验收停滞"]
        Timer["周期巡检 inspect_once"] --> Hard["_check 6类规则<br/>预算 / 报错循环 / 心跳超时 / 跑偏"]
        Prog -->|触发| Cut["_interrupt: cancel_ticket<br/>+ 置 BLOCKED/INTERRUPTED + 删心跳 + 告警"]
        Hard -->|触发| Cut
    end

    subgraph Crash["进程崩溃重启恢复"]
        Boot["KeeperService.start 获取 .lock"] --> Rec["recover_on_startup<br/>扫描 DISPATCHED/RUNNING/VERIFYING"]
        Rec --> DelHB["delete_heartbeat 清除旧心跳"]
        DelHB --> Resume["resume_ticket 复用 repair Worktree 续跑"]
    end
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 5 类工具副作用切批（8 路只读并发实测中位耗时从 185.3ms 降至 51.5ms，快 72.2%）；前后台独立并发池隔离；SQLite WAL 实时状态与心跳；Watchdog 6 类确定性规则熔断 + 事件驱动即时检查；故障注入下 5/5 孤儿工单零丢失恢复。 |
| **当前缺陷** | `action_cycle` 依赖归一化动作指纹精确重复（长度 1 或 2），若模型每次微调不同参数或用 3 步以上换壳循环（`A→B→C→A→B→C`）做无意义探索，规则检测难以及时捕获，需依赖 `max_iterations` 或预算上限兜底。 |
| **未实现** | 默认开启的异步语义裁判模型（代码已预留 `drift_evaluator` 异步回调钩子但默认未绑定外部裁判 LLM）；多实例高可用下的分布式租约（Lease）接管（当前为单机重启恢复，无 Redis/分布式协调）。 |
| **可优化演进方向** | 为 `drift_evaluator` 接入低成本小模型在长任务第 N 步异步评估“当前 diff 是否偏离初始目标”；把循环窗口扩展到长度 3~4 或基于“有效信息增量（如新打开文件数/测试通过率变化）”做进展度评分。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“动作循环检测怎么区分‘模型真的陷入死循环’和‘模型正常连续读了 5 个不同的源码文件’？”*

**应对思路**：`WorkerPool._action()` 生成动作指纹时不是只取工具名，而是将 **工具名 + 归一化相对路径（或规范化排序参数的 SHA-256 前 16 位）** 拼在一起，例如 `read_file:src/a.py` 与 `read_file:src/b.py` 指纹完全不同；而且 `_check_goal_drift()` 仅在 `consecutive_tool_errors == 0` 时检测短窗口精确重复（`A→A→A` 或 `A→B→A→B`），正常连续读 5 个不同文件绝不误杀。遇到连续工具报错则走 `AgentLoop` 内部 `_loop_break_nudge()` 先提示模型换思路，仍连续失败才由 Watchdog `error_loop` 熔断。

**面试官追问 2（真实压力追问 — 小红书 / 联想）**：*“模型陷入路径反复、重复调错工具时，为什么会反复犯同一个错？除了外部 Watchdog 掐死，你在循环内部做了什么软干预？”*

**应对思路**：常见根因有三种：① 工具报错信息过于笼统（只返 `Error` 不指明缺哪项参数或合法枚举）；② 上下文裁剪把早期失败尝试剪掉了，模型失忆重踩旧坑；③ 模型陷入局部思维定式。Keeper 在外部 Watchdog 强熔断之前，还在 `AgentLoop._run_agent_loop()` 内做了软打断：跟踪 `_is_hard_tool_failure()` 连续计数 `loop_fail_streak`，达到 `_LOOP_BREAK_THRESHOLD` 时自动向工具返回末尾追加 `_loop_break_nudge()` 提示要求模型停止重复无效调用、切换策略，给模型自救机会；若仍无效再由 Watchdog 强行止损。

---
