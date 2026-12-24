---
id: G-HRN-02
tier1: general
project_id: null
module: 03-harness
subtopic: Checkpoint 断点续跑与恢复状态一致性
qtype: 工程实践题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-009
  company: 美团
  role: Agent开发
  round: 一面
  original_phrasing: "你的断点续存和持久化是怎么做的？"
- note_id: XHS-012
  company: 阿里云
  role: Agent开发
  round: 一面
  original_phrasing: "随着探索和对话不断增加，上下文超过模型窗口怎么办？"
- note_id: XHS-029
  company: 小米
  role: 全栈开发（Agent方向）
  round: 未知
  original_phrasing: "如果任务执行到一半中断了，下一次怎么继续执行？状态存哪里？如果恢复后状态不一致怎么办？"
- note_id: XHS-037
  company: 月之暗面（Kimi）
  role: Agent开发
  round: 一面
  original_phrasing: "用户中途把页面关了，回来怎么续跑？通知和回看怎么做？"
chains:
- chain-harness-reliability
keeper_status: 已实现
keeper_refs:
- path: keeper/agent/loop/checkpoint.py
  note: Git 影子仓库按回合提交代码快照
- path: keeper/orchestrator/store.py
  note: SQLite WAL 事务持久化工单、事件与产物
- path: keeper/orchestrator/watchdog.py
  note: 启动期 recover_on_startup 自动恢复悬挂任务
tags:
- Checkpoint
- 断点续跑
- 状态一致性
- 幂等性
- 长任务恢复
title: "长任务执行中途崩溃或用户关闭页面，如何通过 Checkpoint 实现断点续跑与恢复后的状态一致性保障？"
oral_script: |-
  这道题的核心难点不在“把消息存进数据库”，而在于**“区分前端断开与后端崩溃”、“保证状态落盘的原子性”以及“解决恢复后外部世界副作用已发生但本地没记账的状态不一致”**。

  首先要把**两种中断拆开处理**：
  第一类是**用户关页面/断网**。长任务绝对不能绑在前端 HTTP/SSE 连接生命周期上，必须把“任务执行”与“流式推送”解耦——后端 Worker 在后台继续跑，把每步事件追加到持久化事件流（Redis Stream / DB Event Log，带单调递增 `seq_id`）。用户重连后带 `last_seq_id` 拉取增量事件回看，任务完成则走站内信/飞书/短信异步通知。
  第二类是**后端进程崩溃/重启**。我们在每个**稳定边界（Super-step / 回合边界）**落持久化 Checkpoint，内容包含五部分：`run_id` 与当前状态机节点、完整 `messages` 历史（严格满足 `assistant/tool` 成对）、显式规划进度与未决约束、工具调用账本（含 `tool_call_id` 与幂等键），以及文件/工作区版本引用（比如 Git commit SHA 或对象存储快照）。单机场景可用 SQLite WAL + 事务（像 Keeper 的 `store.py` 和 `checkpoint.py`），分布式集群则用 PostgreSQL/MySQL 存状态元数据 + Redis 租约锁 + OSS 存大产物。

  最关键的是面试官必追问的：**“如果在工具刚执行完写操作（比如发了退款或改了文件）、Checkpoint 还没来得及写入时进程崩了，恢复后状态不一致怎么办？”**
  工程上有四道防线：
  1. **状态机两阶段记账（WAL / Intent Log）**：调任何有副作用的工具前，先把 `tool_call_id + idempotency_key + status=PENDING` 落盘，再调外部工具，成功后更新为 `SUCCEEDED`；
  2. **下游幂等键防重放**：恢复扫描到 `PENDING` 的写调用，带着同一个 `idempotency_key` 向外部系统反查状态（Reconcile）或幂等重试，避免重复扣款/重复发工单；
  3. **只读重算、写操作对账**：纯只读工具直接安全重跑；本地代码改动通过 Git Worktree / `CheckpointService` 的 commit SHA 校验工作区脏状态，不一致则 `git reset` 回退到上一个完整 Checkpoint 再续跑；
  4. **单写者防脑裂**：重启拉起前用乐观锁版本号（`fencing_token`）或分布式租约，确保旧僵尸 Worker 不会和新恢复的 Worker 同时写同一任务。
---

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
