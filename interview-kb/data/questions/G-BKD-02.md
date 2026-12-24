---
id: G-BKD-02
tier1: general
project_id: null
module: 14-java-agent-backend
subtopic: 业务写副作用幂等、分布式事务 Saga/TCC 与派发/执行分层状态机
qtype: 工程实践题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-011
    company: 美团
    role: AI全栈工程师
    round: 未知
    original_phrasing: 大模型推理和确定性业务如何解耦？
  - note_id: XHS-012
    company: 阿里云
    role: Agent开发
    round: 一面
    original_phrasing: 一个任务可能需要多次派发，整个任务的状态机怎么设计？同时支持本地和远端执行时，为什么要把任务派发与执行操作拆成两层？事件管线怎样利用任务 id 和序号，完成批内去重、存量去重和幂等处理？
  - note_id: XHS-014
    company: 快手
    role: Agent岗
    round: 一面
    original_phrasing: 状态怎么进主链路，为什么不直接对接业务接口
  - note_id: XHS-047
    company: 字节跳动（剪映 CapCut）
    role: AI Agent开发（实习）
    round: 二面
    original_phrasing: 故障触发任务重试时，业务带有权益核销逻辑，如何避免权益重复核销？
  - note_id: XHS-062
    company: 蚂蚁集团
    role: Agent开发
    round: 一面
    original_phrasing: 如果用户在执行过程中突然说改到后天，之前已经发出去的工具调用怎么处理？
  - note_id: XHS-065
    company: 未知
    role: Agent开发
    round: 未知
    original_phrasing: Agent系统怎么处理分布式事务？Saga模式？TCC？还是别的方案？在电商场景下，Agent如何保证库存扣减的准确性？幂等怎么设计？
chains:
  - chain-java-agent-backend
  - chain-business-agent-landing
knowledge_cards: []
keeper_status: 演进方向
keeper_refs:
  - path: keeper/orchestrator/store.py
    note: 工单状态机与单调事件序号持久化参考
  - path: keeper/orchestrator/worker/pool.py
    note: 派发协调层与执行工作池分层解耦
tags:
  - Java后端
  - 幂等性
  - Saga补偿
  - 状态机
  - 端云分层
  - 推理与业务解耦
title: Agent 涉及扣库存、核销权益或改期撤回等写副作用时，如何解耦 LLM 推理与确定性业务？状态机、事件去重幂等与 Saga 补偿怎么设计？
oral_script: |
  这是 Java + Agent 后端面试最核心的工程分水岭：**绝不能让非确定性的大模型直接裸调底层核心业务写接口**（比如直接调扣库存、发券、核销或退款 RPC）。因为 LLM 存在幻觉、超时重试、中途用户改口和并发重放，只要中间缺一层确定性隔离，轻则重复核销资损，重则把核心业务库打穿。

  我的解法是四层确定性隔离架构：第一，**推理面与业务面解耦（派发层 vs 执行层）**。大模型只负责产出结构化的**业务意图指令（Command / Action Proposal）**并推进外置**显式状态机（`PENDING → DISPATCHED → EXECUTING → WAITING_CONFIRM → SUCCEEDED / COMPENSATING / COMPENSATED`）**；真正落库或调远端/本地执行器的是确定性的 **Execution Layer / 业务防腐蚀层（ACL）**，由它校验权限、余额、库存与业务规则，状态通过权威数据库进入主链路而非塞在 LLM 记忆里。

  第二，**全链路幂等与事件去重**。每个写工具调用前必须先在本地事务中生成确定性 **`Idempotency-Key`（如 `task_id:step_seq:action_type`）**并落意图账本；下游核销/扣库存接口强制以 `(biz_order_id, idempotency_key)` 建唯一索引防重放；端云事件管线则借助 `(task_id, event_seq)` 做**批内按序号排序去重 + 存量按 `max_applied_seq` 水位过滤**，保证乱序、重试、超时重发零重复生效。

  第三，**跨服务长链路用 Saga 补偿，而非 2PC/强锁 TCC**。Agent 单步推理动辄数秒，绝不能把数据库长事务或 TCC 的 Try 资源锁跨过 LLM 思考周期（否则会瞬间拖死核心库存和连接池）。工业界标准做法是**把不可逆写操作延迟到确认门禁之后**，若多步写中途失败或用户突然改口（如“改到后天”），先发取消信号中断未发出调用，再按已记录的 `Action Ledger` 触发**异步 Saga 逆向补偿（如退回已锁定的旧日期预约/原路撤单）**，并对超时未知态做定时对账反查。
---

### 一、考察点

1. **非确定性推理与确定性交易的边界意识**：明白为什么 Agent 不能直接对接核心交易/账务写接口，需要防腐蚀层（ACL）与外置状态机兜底。
2. **分布式后端硬功底**：考察幂等键设计、事件管线批内/存量去重、数据库唯一约束与乐观锁（防超卖/重复核销）。
3. **长耗时 Agent 场景下的分布式事务取舍**：理解为什么跨 LLM 推理周期不能用 2PC/长持锁 TCC，而应采用「延迟提交 + 意图账本 + Saga 补偿 + 对账兜底」。
4. **端云协同与多派发状态机建模**：理解阿里云/字节高频追问的“为什么把任务派发（Control Plane）与执行器（Execution Plane）拆两层”。

---

### 二、为什么不能让 Agent 直接调用核心业务写接口？

| 风险维度 | 直接调业务写接口的翻车现场 | 正确解耦思路 |
| :--- | :--- | :--- |
| **重试放大资损** | 核销接口 RT 超时（其实后端已扣成功），Agent Loop 重试导致用户权益被连扣 2 次 | **意图预写 + 全局唯一 `Idempotency-Key` + 下游唯一索引幂等** |
| **事务跨思考期锁库** | 在数据库事务里先 `SELECT ... FOR UPDATE` 锁库存，再等 LLM 推理 8 秒决定下一步 | **严禁事务包裹 LLM 调用**；推理阶段仅只读，写操作收口为独立短事务 |
| **用户中途改口** | 已发出 `book_hotel(明天)` 请求，用户立刻追问“改到后天”，旧单无人撤销变成幽灵订单 | **Action Ledger 记账 + 取消传播 + 未知态反查 + Saga 补偿撤单** |
| **状态藏在对话里** | 把订单状态只写在 Prompt 历史里，上下文压缩后模型忘掉已扣款，再次发起扣款 | **权威状态机存关系库（主链路真相源）**，每轮只把最新状态快照注入 Prompt |
| **本地/远端执行耦合** | 派发节点既管状态流转又直接跑沙箱/端侧命令，重启或切换执行端时任务全部失联 | **控制面（派发/状态机）与执行面（本地/远端 Worker）分层解耦** |

---

### 三、底层实现原理与分层架构

```mermaid
flowchart TB
    User["用户输入 / 中途改口 / 重试"] --> Ctrl["控制面: 推理编排与权威状态机<br/>(LLM 产出结构化 Action Command · 绝不直接写业务库)"]
    Ctrl --> Ledger[("MySQL 权威状态机 & Action Ledger<br/>(task_id, step_seq, idempotency_key, status)")]
    Ctrl -- "派发层: HTTP/RPC/MQ (带幂等键与租约)" --> Gate{"确定性业务防腐蚀层 (ACL)<br/>校验权限 · 预算 · 业务状态机前置条件"}
    Gate -- "拒绝/需确认" --> HITL["挂起 WAITING_CONFIRM<br/>等待用户确认或修正参数"]
    Gate -- "放行" --> Exec["执行面 (解耦)<br/>远端微服务 / 本地端侧执行器"]
    Exec -- "远端交易: RPC/HTTP + Idempotency-Key" --> BizDB[("核心业务库 (库存/权益/订单)<br/>UNIQUE(biz_id, idempotency_key)")]
    Exec -- "端云事件回流: WebSocket/gRPC/MQ" --> Pipe["事件管线去重<br/>批内按 seq 去重 + 存量 max_seq 水位过滤"]
    Pipe --> Ledger
    Ledger -- "中途改口 / 下游失败 / 未知态" --> Saga["Saga 补偿与对账引擎<br/>反查远端状态 → 逆向撤单/回滚权益"]
    Saga --> Exec
```

#### 1. 为什么支持本地和远端执行时，必须把「任务派发」与「执行操作」拆成两层？
- **派发层（Control / Orchestration Plane）**负责：多轮状态机推进、幂等键签发、租约与重试次数控制、多端路由选择（发给云端容器还是用户本地端侧 Agent）以及全局超时熔断；
- **执行层（Execution / Worker Plane）**负责：无状态（或短状态）接收单步指令、在沙箱或业务服务中执行具体动作、通过**单向/双向长连接或回调协议**按序上报心跳与结果事件；
- **拆层收益**：① 一次任务因节点故障或策略变更需要**多次派发（Attempt 1 → Attempt 2）**时，外层 `task_id` 权威状态不丢失，每次派发带递增 `attempt_id` 防旧节点乱写；② 本地端侧用 `WebSocket / gRPC 双向流` 穿越 NAT，云端内部用 `RPC + MQ` 削峰，控制面无需感知执行端底层协议差异；③ 安全上控制面管身份鉴权（JWT/mTLS），执行面管目录/沙箱硬隔离，权限不越界。

#### 2. 事件管线如何利用 `(task_id, seq)` 做批内去重、存量去重与幂等？
1. **批内去重（In-Batch Deduplication）**：消费端一次从 MQ/流式通道拉取 N 条事件，先按 `(task_id, event_seq)` 放进内存哈希集合去重，并按 `event_seq` 升序排列；
2. **存量去重（Persistent Watermark / Unique Key）**：每条任务维护单调递增的 `last_applied_seq`（或事件表 `UNIQUE(task_id, event_seq)`）。若到达事件的 `event_seq <= last_applied_seq`，直接判定为历史重放事件 ACK 丢弃；
3. **状态机单向跃迁（CAS Guard）**：更新任务状态强制带前置状态条件（`UPDATE agent_task SET status = 'SUCCEEDED', version = version + 1 WHERE task_id = ? AND status = 'EXECUTING' AND version = ?`），彻底杜绝乱序回调把已取消或已完成的终态倒退覆盖。

---

### 四、方案对比：Agent 跨服务写副作用事务选型

| 事务模式 | 锁与资源占用 | 适合跨 LLM 多轮思考吗？ | 一致性级别 | 适用场景 |
| :--- | :--- | :---: | :--- | :--- |
| **传统数据库事务 / 2PC (XA)** | 持行锁/连接池直到事务结束 | **绝对禁止**（秒级思考直接拖爆连接池） | 强一致 | 仅限单步确定性短事务内部 |
| **TCC（Try-Confirm-Cancel）** | Try 阶段冻结资金/库存，需业务改造成本高 | **仅适合短 TTL 预占**（如 5 分钟内确认下单） | 最终一致（可控冻结） | 高价值稀缺库存（机票/票务）预占 + 确认门禁 |
| **Saga（正向执行 + 逆向补偿）** | **零长锁**，每步独立短事务提交 | **最适合 Agent 长链路** | 最终一致 | 订酒店+订车+核销券组合、用户中途改口撤单 |
| **意图延迟提交（Draft → Commit）** | 推理阶段完全不改真实业务数据 | **最优默认首选** | 强隔离 | 先生成操作草稿/工单，用户一次确认后再批量确定性执行 |

---

### 五、工程实现（Java：意图预写 + 幂等核销 + Saga 补偿核心骨架）

```java
public class AgentWriteActionExecutor {

    private final ActionLedgerRepo ledgerRepo;
    private final BenefitRpcClient benefitRpc;

    /** 确定性写操作入口：LLM 仅传入结构化意图，由代码层签发幂等键并管控重试/补偿 */
    public ActionResult executeWrite(String taskId, int stepSeq, WriteIntent intent) {
        String idemKey = taskId + ":" + stepSeq + ":" + intent.actionType();

        // 1. 意图预写（DB UNIQUE(idem_key) 保证同一任务同一步只签发一次）
        ActionLedger record = ledgerRepo.findOrInsertPending(taskId, stepSeq, idemKey, intent.payloadJson());
        if (record.isTerminal()) {
            return ActionResult.fromCached(record.getResultJson()); // 幂等直接返回历史结果
        }

        try {
            // 2. 携带幂等键调用下游核销/扣库存服务（下游同样按 idemKey 唯一约束防重）
            RpcResp resp = benefitRpc.redeemWithIdempotency(idemKey, intent.userId(), intent.couponId());
            ledgerRepo.markSucceeded(idemKey, resp.toJson());
            return ActionResult.ok(resp.toJson());
        } catch (TimeoutException unknownState) {
            // 3. 超时未知态绝不盲目重试或直接判失败：标记 UNKNOWN，交由对账任务按 idemKey 反查
            ledgerRepo.markUnknown(idemKey);
            return ActionResult.pendingReconcile("下游超时，已进入状态反查队列，请勿重复提交");
        }
    }

    /** 用户中途改口（如"改到后天"）或链路取消时触发 Saga 逆向补偿 */
    public void compensateTask(String taskId) {
        List<ActionLedger> doneActions = ledgerRepo.findSucceededOrUnknownDesc(taskId);
        for (ActionLedger act : doneActions) {
            if (act.isUnknown()) {
                // 先反查远端确认是否真的生效，避免空回滚
                if (!benefitRpc.queryExecutedByIdemKey(act.getIdemKey())) {
                    ledgerRepo.markAborted(act.getIdemKey());
                    continue;
                }
            }
            // 逆向补偿同样必须幂等（使用 idemKey + ":cancel"）
            benefitRpc.rollbackByIdemKey(act.getIdemKey() + ":cancel", act.getIdemKey());
            ledgerRepo.markCompensated(act.getIdemKey());
        }
    }
}
```

---

### 六、易混淆点

1. **误区：只要在 Agent Prompt 里写“扣库存前先查一下别重复扣”，就能防重复核销。**
   - **纠正**：并发与超时重试发生在网络和调度层，模型根本看不到并发请求或刚刚超时的写请求是否已经在数据库里提交成功。幂等必须是**数据库唯一约束 + 确定性 `Idempotency-Key`** 的硬保证。
2. **误区：把所有历史状态全塞在 Redis 里最省事，MySQL 太慢。**
   - **纠正**：字节剪映二面明确追问过 Redis 宕机丢状态的问题——**权威终态与已提交步的 Checkpoint 必须落 MySQL/PostgreSQL（真相源）**，Redis 仅做热态读写加速、短期去重布隆/Set 或分布式租约；Redis 挂了可直接从 DB 重建进度，绝不能丢账。

---

### 七、高频连续追问

1. **追问（蚂蚁一面 `XHS-062`）**：*“用户突然说改到后天，此时发往航司/酒店的工具调用正在飞行中（in-flight），还没收到响应，怎么防止出现‘旧日期和新日期同时订了两单’？”*
   - **答法**：① 立即递增任务的 `revision_id` 并在控制面将旧意图置为 `CANCELLING`，取消本地 HTTP/RPC 等待；② **不直接盲目发新单**，而是把旧调用的 `idem_key` 扔进高优对账补偿队列——如果远端最终没落单则直接放行新单，如果远端已经落单则自动执行 `cancel(old_idem_key)` 退旧单（或原子调 `reschedule` 改签接口）后再确认新单；③ 若下游不支持自动退订（不可逆副作用），必须把写提交推迟到最终用户确认按钮（Draft → Commit 模式），在推理澄清阶段压根不发出真实预订请求。
2. **追问（电商场景 `XHS-065`）**：*“电商 Agent 帮用户下单扣库存，怎么防止 1000 人同时通过 Agent 抢最后 1 件商品出现超卖？”*
   - **答法**：库存防超卖**永远由确定性库存服务承担**，而不是由 Agent 决定。常规做法是“Redis Lua 原子预扣减削峰 + MySQL `UPDATE stock SET count = count - 1 WHERE sku_id = ? AND count >= 1` 乐观锁扣减 + `(order_id, idem_key)` 防重”，Agent 只是像普通前端一样作为无特权调用方发起带幂等键的下单指令。
