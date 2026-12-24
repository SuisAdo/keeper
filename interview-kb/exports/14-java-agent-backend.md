# 14. Agent 后端工程化（Java / Python）

## G-BKD-01. Agent 前端流式展示选 SSE 还是 WebSocket？高并发下 Server-Worker 多副本架构如何做 Leader 选举、防脑裂任务重复执行与限流降级？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`11` 篇（字节跳动, 字节跳动（剪映 CapCut）, 字节跳动（抖音）, 小红书, 携程, 百度, 网易, 美团, 蚂蚁集团）

### 1～2 分钟面试口播

> 这道题横跨了 Agent 前后端通信与分布式后端架构两个高频深水区，我拆成三块来答。

**第一块：前端流式展示选 SSE 还是 WebSocket？**
绝大多数文本/卡片对话型 Agent（包括中间工具调用状态推送）首选 **SSE（Server-Sent Events）**，而不是一上来就上 WebSocket。因为 Agent 交互天然是“客户端发一次请求、服务端持续推几十秒增量事件”的单向流，SSE 基于标准 HTTP/1.1 或 HTTP/2，天然穿透企业代理和负载均衡、自带 `EventSource` 断线自动重连和 `Last-Event-ID` 断点续传，服务端连接状态也轻得多；即便用户中途想点“停止”或发“审批确认”，只需发一个独立的 REST `POST /cancel` 或 `/approve` 控制接口即可，没必要为了偶尔一次上行控制强行维护全双工长连接。只有在**真正高频双向实时交互**场景——比如全双工语音/视频实时打断、多人协同画布编辑、交互式云端终端（PTY）——才必须选 **WebSocket（或 WebRTC）**。

**第二块：高并发 Server-Worker 多副本、Leader 选举与防脑裂重复执行。**
生产里要把**无状态接入层（Gateway/SSE Server）**、**调度协调层（Scheduler）**和**执行层（Worker 池）**拆开，通过消息队列（Kafka / Redis Streams）和持久状态机解耦。为什么要给调度协调层做多副本 + Leader 选举？因为定时巡检、超时任务回收（Watchdog）、任务分派协调需要单点权威决策避免重复扫描，但单副本一挂就全站停摆，所以部署多副本并通过 **etcd / ZooKeeper 租约（Lease）或 Raft** 选出唯一 Active Leader；一旦 Leader 宕机租约到期，Standby 副本在秒级抢占新任期接管调度。

但分布式系统最经典的坑是**网络分区导致“双 Leader 脑裂”**（旧 Leader 只是 GC 卡顿或断网了，自己以为还是 Leader，把同一个任务又派发了一次）。**绝对不能只靠“谁持有分布式锁”来防重**，必须落两道铁闸：第一道是 **单调递增 Fencing Token（纪元号 / `epoch`）**：每次选主生成严格递增的 `leader_epoch`（如 `etcd revision`），下发任务和写数据库状态时都必须带上 `epoch`，底层数据库或 Worker 拒绝一切 `epoch < current_epoch` 的旧 Leader 僵尸指令；第二道是 **状态机唯一键 + 幂等消费（CAS）**：任务表以 `(task_id, step_no)` 或 `execution_id` 建唯一索引，Worker 领单和写外部副作用前做原子 CAS（`WHERE status='PENDING' AND version=?`）并透传 `idempotency_key`，哪怕真发了两条消息也只会真正执行一次。

**第三块：Agent 高并发压测与限流降级。**
Agent 高并发的瓶颈往往不在 CPU，而在**长连接 FD 耗尽、同步阻塞线程打满、以及上游 LLM 的 RPM/TPM 限流**。后端架构上用 **Java 21 虚拟线程 / Spring WebFlux（或 Python asyncio）** 扛住万级流式连接；入口按**租户 + 模型池做双层令牌桶限流（同时限制 QPS 和预估 TPM）**；突发流量走消息队列异步削峰 + 前后台隔离池；遇到上游模型 429/超时时触发**熔断器 + 跨厂商/多 Key 轮询 + 降级至轻量模型或缓存回答**；压测时要重点定义清晰失败口径（不仅看 HTTP 5xx，还要把 TTFT 超 SLA、流中途断连、工具超时熔断、格式校验失败都计入端到端失败率）。

### 一、考察点

1. **协议选型洞察**：能否从 HTTP 基础设施穿透、状态维护成本、断线续传和业务交互方向讲透 SSE vs WebSocket，不被“WebSocket 看起来更高级”误导。
2. **分布式高可用硬核功底**：这是小红书等偏后端 Agent 岗的拉分深水题——能否准确答出 **Lease 租约 + Fencing Token（纪元号防脑裂）+ 数据库原子 CAS 幂等** 三板斧。
3. **高并发压测与容错工程**：理解 Agent 场景特有的并发瓶颈（长连接、TPM 配额、高长尾延迟）以及多级限流、隔离、降级和失败口径定义。

---

### 二、核心概念与动机

把本地 Demo 改造成支撑上万并发用户的企业级 Agent 后端，会瞬间暴露三个传统微服务少见的并发难题：
1. **长连接占满线程**：一次 Agent 执行动辄 30～180 秒，如果用传统同步阻塞 Servlet 线程池（比如 Tomcat 默认 200 线程），200 个用户同时提问就能把整个服务直接堵死；
2. **LLM 上游硬配额墙**：数据库能扛 1 万 QPS，但模型厂商的单 Key 配额往往只有几百 RPM / 几百万 TPM，无治理放流会瞬间触发全站 429 重试风暴；
3. **重副作用不可重复执行**：一个正在改代码、发通知或调支付接口的长任务，一旦因为调度器脑裂或消息重投被两个 Worker 同时跑两遍，会直接造成数据错乱和双倍高昂账单。

---

### 三、底层实现原理

#### 1. 高并发分布式 Server-Worker 架构 + 防脑裂 Fencing Token

```mermaid
flowchart TB
    FE["前端客户端<br/>(SSE 订阅流 + REST POST 控制)"] --> LB["L7 负载均衡 / API Gateway<br/>(租户级 QPS + TPM 令牌桶限流)"]
    LB --> GW["无状态接入层 (Spring WebFlux / Java 21 虚拟线程)<br/>维护万级 SSE 长连接, 订阅 Redis PubSub/Stream 推前端"]

    subgraph Control["调度控制面 (多副本高可用)"]
        ETCD["etcd / ZooKeeper<br/>Lease 选主 + 单调递增 Fencing Epoch"]
        L1["Leader Scheduler (epoch=12)"]
        L2["Standby Scheduler (热备)"]
        ETCD <--> L1
        ETCD <--> L2
    end

    GW -- "提交任务 / 发送取消/审批指令" --> DB["MySQL / PostgreSQL<br/>(任务状态机 + fencing_epoch + 唯一幂等键)"]
    L1 -- "携带 epoch=12 派发 & Watchdog 巡检" --> MQ["Kafka / Redis Streams<br/>(前台高优队列 / 后台隔离队列)"]

    MQ --> W1["Worker 副本 1<br/>CAS 抢占 + 校验 epoch >= current"]
    MQ --> W2["Worker 副本 2<br/>隔离沙箱执行 + 增量事件推 Stream"]
    W1 & W2 -- "流式 Chunk / 状态事件" --> GW
    W1 & W2 -- "状态机更新 (WHERE epoch <= ?)" --> DB
```

#### 2. 网络分区双 Leader 脑裂时，Fencing Token 如何彻底拦截僵尸写？
假设 `Scheduler A` 原先持有 `epoch = 11`，发生长时间 STW GC 或网络分区导致与 `etcd` 心跳超时；`etcd` 立即回收租约并选出 `Scheduler B` 为新 Leader，颁发严格递增的新纪元号 `epoch = 12`。此时 `Scheduler A` 苏醒过来，误以为自己仍是 Leader，试图派发或改写任务状态：
1. **存储层 Fencing 守门**：任务表记录当前权威 `fencing_epoch`。`Scheduler B` 写入或推进任务时已把记录的 `fencing_epoch` 推进到 `12`；`Scheduler A` 带着 `epoch = 11` 发起任何状态更新时，SQL 强制附加条件 `WHERE task_id = ? AND fencing_epoch <= 11`，直接影响 0 行并触发旧 Leader 自杀退位；
2. **执行层与外部工具幂等**：每个任务步骤生成全局唯一 `idempotency_key = sha256(task_id + step_no + attempt_scope)`。即使极端情况下两条调度消息几乎同时进入 MQ，两个 Worker 竞争数据库行锁/唯一键时只有一个能把状态从 `PENDING` 原子 CAS 为 `RUNNING`，失败方直接丢弃；对外调用第三方写 API 时继续透传该 `idempotency_key`，彻底杜绝重复执行。

---

### 四、实例推演

#### 压测实战：如何科学压测一个高并发 Agent 服务，并定义“失败”？

面试官常追问：“你高并发怎么压测的？失败怎么定义的？”
1. **压测不能直接拿生产真 LLM 硬压（既烧穿预算又只测出了厂商限流）**，应采用**双层压测法**：
   - **架构承压压测（Mock 流式推理网关）**：搭建支持真实延迟分布（如 TTFT 正态分布 0.8s±0.3s、每秒 40 tokens 流式 SSE 吐字、按比例注入 429/超时故障）的 Mock LLM Server，压测自身 Gateway、MQ、Worker、DB、Redis 连接池与内存/GC 表现；
   - **真实全链路小流量/影子压测**：对接真实模型多 Key 池验证实际 Prompt Cache 命中率、真实 TPM 消耗曲线与端到端业务正确率。
2. **多维失败定义（拒绝只看 HTTP 200）**：
   - **协议层失败**：HTTP 4xx/5xx、SSE 流未收到 `[DONE]` 异常断开；
   - **SLA 超时失败**：`TTFT > 5s` 或整任务超过端到端超时阈值；
   - **Agent 语义与执行失败**：触发死循环熔断、核心工具调用连续失败、最终 JSON Schema 校验不通过或退化为兜底空回复。

---

### 五、方案对比

#### 1. Agent 前端流式通信：SSE vs WebSocket

| 对比维度 | SSE（Server-Sent Events） | WebSocket |
| :--- | :--- | :--- |
| **通信方向** | 服务端 → 客户端单向推送（上行控制走普通 HTTP POST） | 全双工双向实时推送 |
| **协议基础与网关兼容** | 纯 HTTP/1.1 & HTTP/2，**天然穿透 Nginx/CDN/企业防火墙** | 需 `Upgrade: websocket` 握手，部分严格企业代理需特殊配置 |
| **断线重连与续传** | 原生支持自动重连 + `Last-Event-ID` 精准补发遗漏 Chunk | 需自行实现心跳保活、重连退避与消息序号补拉 |
| **多副本与连接开销** | 轻量无状态感强（HTTP/2 单连接多路复用极省 FD） | 长连接有状态管理较重，需维护会话路由表 |
| **典型 Agent 适用场景** | **90% 对话型 / Coding / 研报 Agent**（吐字 + 工具状态流式卡片） | **实时全双工语音/视频打断、交互式云终端 PTY、多人实时协作画布** |

#### 2. 高并发 Agent 限流降级多级防线

| 防线层级 | 核心手段 | 解决的问题 |
| :--- | :--- | :--- |
| **入口接入层** | 租户级 QPS + **预估 Token（TPM）双维令牌桶** | 防止单个大客户狂发 100K 长上下文请求把全站共享 TPM 配额打爆 |
| **队列调度层** | 前台交互高优池 vs 后台长任务池**资源隔离** + MQ 异步削峰 | 防止批量离线任务挤占实时对话通道 |
| **模型调用层** | 多 API Key / 多可用区加权轮询 + 熔断器（Resilience4j）+ 指数退避重试 | 平滑消化上游单点 429/503，防止无脑重试引起雪崩 |
| **业务降级层** | 旗舰模型过载 → 自动降级轻量模型 / 关闭非核心 Rerank 或深度思考 / 返回高置信缓存 | 保底核心服务不雪崩，优先保证“慢一点/简洁一点但仍可用” |

---

### 六、工程实现

#### Java (Spring WebFlux + Redis Stream)：支持断线续传（`Last-Event-ID`）的无状态 SSE 推送与防脑裂 CAS 抢占

```java
@RestController
@RequestMapping("/api/v1/agent/tasks")
public class AgentStreamController {
    private final TaskEventStore eventStore; // 基于 Redis Stream 存储每个 taskId 的增量事件流
    private final TaskCommandService commandService;

    // 1. SSE 流式订阅：支持断线重连自动通过 Last-Event-ID 续传不丢字
    @GetMapping(value = "/{taskId}/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public Flux<ServerSentEvent<String>> streamTask(
            @PathVariable String taskId,
            @RequestHeader(value = "Last-Event-ID", required = false) String lastEventId) {

        String startOffset = (lastEventId != null && !lastEventId.isBlank()) ? lastEventId : "0-0";
        Flux<ServerSentEvent<String>> dataFlux = eventStore.tailStream(taskId, startOffset)
                .map(ev -> ServerSentEvent.<String>builder()
                        .id(ev.streamId())      // Redis Stream ID，自动成为客户端重连的 Last-Event-ID
                        .event(ev.eventType())  // "thinking" | "tool_status" | "delta" | "done"
                        .data(ev.payloadJson())
                        .build())
                .takeUntil(sse -> "done".equals(sse.event()) || "error".equals(sse.event()));

        // 每 15 秒发一次 SSE 注释心跳，防止 Nginx/网关空闲断连
        Flux<ServerSentEvent<String>> heartbeat = Flux.interval(Duration.ofSeconds(15))
                .map(tick -> ServerSentEvent.<String>builder().comment("keepalive").build());

        return Flux.merge(dataFlux, heartbeat)
                .takeUntil(sse -> "done".equals(sse.event()) || "error".equals(sse.event()));
    }

    // 2. 控制面上行（停止/审批）走独立幂等 REST POST，彻底解耦单向 SSE
    @PostMapping("/{taskId}/cancel")
    public Mono<ResponseEntity<Void>> cancelTask(@PathVariable String taskId) {
        return commandService.publishCancelSignal(taskId)
                .thenReturn(ResponseEntity.accepted().build());
    }
}
```

```sql
-- 防脑裂 + 幂等抢单核心 SQL（MySQL / PostgreSQL）：
-- 仅当调度纪元不落后 且 任务仍处于 PENDING 时才允许原子推进为 RUNNING
UPDATE agent_tasks
SET status = 'RUNNING',
    worker_id = :workerId,
    fencing_epoch = :leaderEpoch,
    lease_expires_at = NOW() + INTERVAL 60 SECOND,
    version = version + 1
WHERE task_id = :taskId
  AND status = 'PENDING'
  AND fencing_epoch <= :leaderEpoch;
-- 影响行数 == 1 才真正执行；== 0 说明已被抢占或属于过期的旧 Leader 僵尸调度，直接丢弃！
```

---

### 七、易混淆点

1. **误区：SSE 只能单向发消息，所以 Agent 要支持“中途点击停止”或“人工确认审批”就必须换 WebSocket。**
   - **纠正**：完全不需要。停止任务、点击审批按钮属于极低频的离散指令，发一次普通 `POST /tasks/{id}/cancel` 或 `/approve` 即可，服务端写入控制状态/Redis 信号后，Worker 通过事件循环消费并向原 SSE 流推送 `canceled` 事件。`SSE 下行 + REST 上行` 架构简单得多且极易水平扩展。
2. **误区：用 Redis `SETNX` 分布式锁选了 Leader，就不会出现双 Leader 重复执行任务。**
   - **纠正**：在异步网络和 GC 停顿环境下，单靠客户端判断“我拿到锁了”是不安全的（锁可能在客户端停顿期间超时过期被别人抢走）。必须把**服务端生成的单调递增 Fencing Token 透传到下游存储/执行层做拒旧校验**，配合业务唯一幂等键才能真正实现分布式防重。

---

### 八、高频连续追问

1. **追问**：*“SSE 场景下，如果 Nginx 反代默认开启了响应缓冲（`proxy_buffering on`），前端会发现等了 30 秒文字突然一整坨蹦出来，怎么配置解决？”*
   - **思路**：① 服务端响应头显式加上 `X-Accel-Buffering: no`、`Cache-Control: no-cache`、`Connection: keep-alive`；② Nginx 侧配置 `proxy_buffering off`、`proxy_read_timeout 300s` 并使用 HTTP/1.1（或 HTTP/2）向上游转发；③ 服务端定期发 SSE 心跳注释行保活，防止中间防火墙按空闲超时掐断连接。
2. **追问**：*“如果某个 Worker 执行到一半容器 OOM 挂了，任务一直停在 `RUNNING`，新 Leader 怎么接管又不引发重复副作用？”*
   - **思路**：Worker 运行期间需定期给该任务的 `lease_expires_at` 续约心跳；若超过租约未续约，Leader Watchdog 将该任务标记为可接管并递增 `attempt_no` 重新入队；新 Worker 接管时**优先加载最近一次已持久化的 Checkpoint 断点续跑**，只重放未落库的当前步骤，且该步骤对外部系统的写调用携带确定性 `idempotency_key`，避免重复下单/重复提 PR。

---

## G-BKD-02. Agent 涉及扣库存、核销权益或改期撤回等写副作用时，如何解耦 LLM 推理与确定性业务？状态机、事件去重幂等与 Saga 补偿怎么设计？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`6` 篇（字节跳动（剪映 CapCut）, 快手, 美团, 蚂蚁集团, 阿里云）
- **Keeper 源码定位**：`keeper/orchestrator/store.py`、`keeper/orchestrator/worker/pool.py`（状态：`演进方向`）

### 1～2 分钟面试口播

> 这是 Java + Agent 后端面试最核心的工程分水岭：**绝不能让非确定性的大模型直接裸调底层核心业务写接口**（比如直接调扣库存、发券、核销或退款 RPC）。因为 LLM 存在幻觉、超时重试、中途用户改口和并发重放，只要中间缺一层确定性隔离，轻则重复核销资损，重则把核心业务库打穿。

我的解法是四层确定性隔离架构：第一，**推理面与业务面解耦（派发层 vs 执行层）**。大模型只负责产出结构化的**业务意图指令（Command / Action Proposal）**并推进外置**显式状态机（`PENDING → DISPATCHED → EXECUTING → WAITING_CONFIRM → SUCCEEDED / COMPENSATING / COMPENSATED`）**；真正落库或调远端/本地执行器的是确定性的 **Execution Layer / 业务防腐蚀层（ACL）**，由它校验权限、余额、库存与业务规则，状态通过权威数据库进入主链路而非塞在 LLM 记忆里。

第二，**全链路幂等与事件去重**。每个写工具调用前必须先在本地事务中生成确定性 **`Idempotency-Key`（如 `task_id:step_seq:action_type`）**并落意图账本；下游核销/扣库存接口强制以 `(biz_order_id, idempotency_key)` 建唯一索引防重放；端云事件管线则借助 `(task_id, event_seq)` 做**批内按序号排序去重 + 存量按 `max_applied_seq` 水位过滤**，保证乱序、重试、超时重发零重复生效。

第三，**跨服务长链路用 Saga 补偿，而非 2PC/强锁 TCC**。Agent 单步推理动辄数秒，绝不能把数据库长事务或 TCC 的 Try 资源锁跨过 LLM 思考周期（否则会瞬间拖死核心库存和连接池）。工业界标准做法是**把不可逆写操作延迟到确认门禁之后**，若多步写中途失败或用户突然改口（如“改到后天”），先发取消信号中断未发出调用，再按已记录的 `Action Ledger` 触发**异步 Saga 逆向补偿（如退回已锁定的旧日期预约/原路撤单）**，并对超时未知态做定时对账反查。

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

---

## K-13. 多聊天渠道（飞书 / GitHub / QQ 等）与 Agent 会话怎么映射？群聊和私聊怎么隔离？

- **来源类型**：`真实面经原题` | **题型**：`工程实践题` | **难度**：`进阶` | **独立面经频次**：`1` 篇（美团）
- **Keeper 源码定位**：`keeper/channels/intake.py`、`keeper/orchestrator/pipeline/bus.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 在 Keeper 里我们做了**两层映射与隔离**。第一层在**渠道接入层**：每条消息进来都带明确来源渠道、聊天标识、发送者身份和聊天类型（私聊 vs 群聊）。私聊消息直接响应并按发送者私聊会话隔离；群聊默认开启 `@` 机器人触发策略滤掉无关闲聊，按 `渠道 + 群/话题标识` 与私聊彻底分开，两边上下文绝不互通。

第二层在**多任务编排层**：开源维护群里一个群经常同时聊好几个不同的 Bug，所以不能按‘一个群一个会话’偷懒。我们由只读 Router 给每张工单分配独立的 Worker 会话，再用 SQLite 的活跃话题订阅表把‘外部话题’和‘内部工单会话’解耦绑定——这样同一个群里 A、B 两个话题并行推进完全不串扰，而且维护者后来在 GitHub Issue 下授权续接同一个 Bug 时，也能把 GitHub 话题绑到同一张工单会话上继续干。

如果放到企业级 Java 后端（对接飞书、钉钉、邮件、企微）落地，核心架构思想完全一脉相承：网关层采用**统一渠道适配器模式（ChannelAdapter + 规范化入站事件 CanonicalInboundEvent）**做验签、去重与格式归一化，通过统一身份映射表（SSO/UnionID）把跨端发件人归一成唯一内部主体做 RBAC 权限校验，再用独立路由映射表将 `(tenant_id, channel, thread_key)` 解耦绑定到后端 `agent_session_id / task_id`，底层配合 Spring Boot + Redis 幂等去重与消息队列削峰，避免渠道回调超时重试引发重复触发。


### 一、考察点

1. **多端 IM / Webhook 统一接入建模**：面对飞书长连接、钉钉 Webhook、GitHub Issue、邮件（IMAP/SMTP）等异构协议，如何用统一的领域模型屏蔽渠道差异（美团三面高频架构题）。
2. **两层会话隔离思维**：不仅能区分私聊与群聊，还能解决“同一大群并发推进多条独立工单”以及“跨渠道（飞书群 → GitHub Issue）续接同一任务”的映射解耦难题。
3. **跨渠道身份与权限防穿透**：明确权限锚定在“规范化后的发送者角色 + 操作风险”，而不是简单信赖群聊/私聊来源。

---

### 二、核心概念与动机

把 Agent 直接耦合到某个聊天 SDK（比如直接按 `chat_id` 当成 LLM 的 `session_id`）会迅速撞上四大工程死胡同：
1. **群聊多话题串扰**：开源维护群或项目大群里，上午聊支付 NPE，中午聊前端样式，如果 `session_id == group_chat_id`，模型上下文很快变成大杂烩；
2. **私聊敏感信息泄露到群聊**：维护者在私聊里做过调试授权，绝不允许污染到群聊上下文里被普通成员复用；
3. **跨渠道割裂**：维护者先在飞书群里和 Agent 对齐了修复思路，随后在 GitHub Issue 评论区审批交付——如果会话死绑单一渠道 ID，跨渠道就彻底断线；
4. **渠道回调重投风暴**：飞书/钉钉/GitHub Webhook 要求 3 秒内返回 HTTP 200，否则疯狂重推同一条事件，没有接入层去重和异步解耦就会导致 Agent 把同一任务并发跑三遍。

---

### 三、底层实现原理

#### 多渠道统一网关 + 话题订阅解耦架构（Keeper 实践 & Java 企业演进对齐）

```mermaid
flowchart LR
    C1["飞书 (长连接/卡片)"] --> A1["FeishuAdapter<br/>验签 + @触发过滤"]
    C2["钉钉 / 企微 (Webhook)"] --> A2["DingTalkAdapter<br/>验签 + 3s快速ACK"]
    C3["GitHub / 邮件 (Webhook/IMAP)"] --> A3["GitHub / MailAdapter<br/>In-Reply-To 线程解析"]

    A1 & A2 & A3 --> NORM["统一入站模型 CanonicalInboundEvent<br/>(channel, chat_type, thread_key, external_user_id, event_id)"]
    NORM --> DEDUP["幂等去重层 (Redis SETNX event_id)<br/>+ 统一身份映射 (UnionID -> RBAC Role)"]
    DEDUP --> MAP{"两层会话映射与隔离"}

    MAP -- "私聊 (DM)" --> DM["独立私聊 Session<br/>key = dm:{tenant}:{user_id}"]
    MAP -- "群聊/Issue/邮件线程" --> SUB["活跃话题订阅表 (topic_subscriptions)<br/>(channel, thread_key) <-> ticket_session_id"]
    SUB -- "已绑定且话题未偏离" --> W1["直通目标工单 Worker Session"]
    SUB -- "未绑定/新话题" --> RT["只读 Router 创建或匹配工单"]
    RT --> W1
```

#### 核心建模拆解
- **外部会话键（External Thread Key）**：
  - 私聊：`{channel}:dm:{user_id}`；
  - 群聊带话题回复：`{channel}:group:{chat_id}:thread:{root_msg_id}`；
  - GitHub Issue/PR：`github:repo:{owner/repo}:issue:{number}`；
  - 邮件：`email:thread:{root_message_id}`（依靠 RFC 5322 `References` / `In-Reply-To` 头串联同一封邮件往来）。
- **内部工单会话（Internal Worker Session）**：由编排层分配全局唯一 `session_id` / `ticket_id`，与外部渠道**多对一解耦**。一张工单可以同时订阅“飞书某话题”与“GitHub 某 Issue”，任何一端的新消息都经权限校验后汇入同一工单上下文，但私聊会话永远不与群聊共享订阅表。

---

### 四、实例推演

以 **“开源维护群并发修两个 Bug + 跨渠道 GitHub 交付”** 为例：
1. **私聊 vs 群聊隔离**：维护者小王先在私聊让 Agent 查一份私有配置诊断，落入 `dm:feishu:wang` 会话；随后回到 200 人的研发大群里 `@Keeper` 报告“Issue #42 登录超时”，群消息进入 `group:feishu:chat_99:thread_101` 并经 Router 绑定到工单 `T-42`，两个上下文物理隔离，私聊内容绝不会泄露到群聊。
2. **同群并发不串扰**：1 分钟后小李在同一大群另起一条消息 `@Keeper` 报告“Issue #43 导出乱码”，Router 分配新工单 `T-43` 及独立订阅键 `thread_102`，`T-42` 与 `T-43` 各自在独立 Worker 会话里并行推进。
3. **跨渠道续接与权限复核**：Agent 为 `T-42` 产出草稿后，在 GitHub Issue #42 下同步绑定了外部键 `github:issue:42 -> T-42`。当普通围观用户在 GitHub 评论里写“直接合并并发布”时，尽管话题已绑定 `T-42`，但网关将发件人映射为 `external_contributor`（非白名单维护者），RBAC 硬拦截越权指令；直到维护者小王本人回复批准，才触发正式交付。

---

### 五、方案对比

#### Keeper 单机 Python 实现 vs 企业级 Java 后端（Spring Boot）多渠道网关对比

| 架构维度 | Keeper 单机实现（Python） | 企业级 Java 后端演进（Spring Boot / Spring Cloud） |
| :--- | :--- | :--- |
| **多渠道协议抽象** | `keeper/channels/intake.py` 统一入站数据结构 | Spring 多态策略模式 `Map<ChannelType, ChannelAdapter>` + 统一 `CanonicalInboundEvent` |
| **Webhook 3 秒超时与防重** | 本地异步队列即时接收 + 内存/SQLite 事件去重 | Controller 验签后立即写 **Redis `SETNX(event_id, TTL)` 去重**并投递 **Kafka/RocketMQ**，毫秒级返回 `200 OK` |
| **话题-工单订阅映射** | SQLite `topic_subscriptions` 活跃话题表（`bus.py`） | MySQL/PostgreSQL `channel_session_bindings(tenant_id, channel, thread_key, session_id)` + Redis 热点缓存 |
| **跨渠道身份归一化** | 配置文件维护者白名单 + 渠道用户 ID 映射 | 对接企业统一身份中心（IAM / OIDC / 飞书邮箱与内部工号映射），全渠道共用同一套 RBAC 策略引擎 |
| **群聊噪音与出站适配** | 默认 `@` 触发 + 里程碑卡片收口 | 渠道能力矩阵（`ChannelCapabilities`）：飞书/钉钉走富文本交互卡片，邮件走 HTML 线程回复，Web 走 SSE 流 |

---

### 六、工程实现

#### Java (Spring Boot)：多渠道统一接入适配器 + 幂等去重 + 会话解耦路由骨架

```java
public record CanonicalInboundEvent(
        String eventId,        // 渠道全局唯一事件 ID（用于防重）
        String tenantId,
        String channel,        // "FEISHU" | "DINGTALK" | "GITHUB" | "EMAIL"
        String chatType,       // "DM" | "GROUP" | "ISSUE" | "EMAIL_THREAD"
        String threadKey,      // 外部话题/线程唯一键
        String externalUserId,
        boolean mentionedBot,
        String textContent
) {}

@Service
public class MultiChannelIntakeGateway {
    private final StringRedisTemplate redis;
    private final IdentityResolver identityResolver;
    private final SessionBindingRepository bindingRepo;
    private final AgentTaskDispatcher dispatcher;

    public void onInboundEvent(CanonicalInboundEvent event) {
        // 1. 强幂等去重：防止飞书/钉钉/GitHub Webhook 重试导致重复触发 Agent
        Boolean firstSeen = redis.opsForValue()
                .setIfAbsent("agent:evt:" + event.channel() + ":" + event.eventId(), "1", Duration.ofHours(6));
        if (Boolean.FALSE.equals(firstSeen)) {
            return;
        }

        // 2. 群聊防噪音：非私聊场景未 @ 机器人且不在活跃追踪白名单内直接忽略
        if ("GROUP".equals(event.chatType()) && !event.mentionedBot()) {
            return;
        }

        // 3. 统一身份与权限解析（跨渠道归一到企业内部主体与角色）
        Principal principal = identityResolver.resolve(event.tenantId(), event.channel(), event.externalUserId());

        // 4. 两层隔离映射：私聊强制独立隔离；群聊/Issue/邮件走订阅解耦表
        String sessionId;
        if ("DM".equals(event.chatType())) {
            sessionId = "dm:" + event.tenantId() + ":" + principal.internalUserId();
        } else {
            sessionId = bindingRepo.findActiveSessionId(event.tenantId(), event.channel(), event.threadKey())
                    .orElseGet(() -> dispatcher.routeOrCreateTicketSession(event, principal));
        }

        // 5. 异步投递至按 sessionId 分区的串行队列执行（不阻塞渠道 Webhook 响应）
        dispatcher.enqueueOrdered(sessionId, event, principal);
    }
}
```

---

### 七、易混淆点

1. **误区：接入飞书、钉钉、邮件只要分别写三个 Controller 调同一个 LLM Service 就行。**
   - **纠正**：各渠道在**线程建模**（邮件靠 `In-Reply-To` 头、飞书靠 `root_id`、GitHub 靠 Issue 编号）、**消息格式**（邮件动辄带 10 层历史引用正文需剥离去噪）、**重试超时**和**出站渲染**（交互卡片 vs 纯文本回复）上差异极大，必须在接入层通过 Adapter 彻底归一化，否则编排核心代码很快会充满 `if channel == ...` 的腐化逻辑。
2. **误区：把群里所有回复都自动绑定到当前活跃工单最省事。**
   - **纠正**：用户经常在同一个话题楼里突然歪楼聊另一个无关需求。绑定订阅表必须配合**轻量话题相关性检查 / 显式新开指令**，检测到明显歪楼时退回只读 Router 重路由建新工单。

---

### 八、高频连续追问

1. **面试官追问**：*“同一个群里既有私聊过来的维护者，又有群里 @ 机器人的普通成员，权限怎么区分不会弄混？”*
   - **应对思路**：权限校验看的是统一归口后的**发送者身份角色（白名单维护者 / 仓库协作者 / 普通成员）+ 操作类型**，不是看消息来自群聊还是私聊。即使同一个话题已被绑定给某张工单，普通成员在话题里夹带高危命令或退回重路由时，都会重新走完整 RBAC 权限校验，越权一样直接拦掉。
2. **面试官追问**：*“对接邮件渠道做企业知识问答 Agent 时，邮件往来通常会把前面 5 封历史邮件全引用在正文底部，怎么防止把重复历史和签名档全塞进 Context 撑爆 Token？”*
   - **应对思路**：在 `EmailAdapter` 层必须做专项清洗：① 用邮件头 `In-Reply-To / References` 定位到内部 `session_id`（上下文已由服务端自己持久化）；② 用引用剥离器（如识别 `On ... wrote:`、`-----Original Message-----`、`>` 引用块与公司免责声明签名档）只提取**本封邮件的新增净正文**和新增附件，既保住会话连贯性又省掉 80% 冗余噪声。

---

## K-14. Agent 执行过程中的工具调用、执行结果和模型输出，怎么实时反馈给用户？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`进阶` | **独立面经频次**：`2` 篇（字节跳动, 百度）
- **Keeper 源码定位**：`keeper/agent/loop/main.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这个问题要分**两类交互端**来设计，不能一刀切：

第一类是**交互式流式端（比如本地终端流式对话或 Web 控制台）**。Keeper 的 Agent 主循环本身支持流式回调，模型调用开启流式后通过增量回调实时把**正文片段**和**思考推理片段**吐给前端；每次发起工具调用前后也会通过进度回调和开始/完成钩子，实时提示用户‘正在调用哪个工具、参数是什么、是否执行完成’，不用干等几十秒黑屏。在 Java 企业后端里，这套能力通常通过 **Spring WebFlux（`Flux<ServerSentEvent>`）或 Spring MVC `SseEmitter` + 虚拟线程**，将内部结构化事件流按 `thinking / tool_start / tool_end / text_delta / done` 多事件类型推送给前端，实现思考区折叠、工具步骤进度条和正文打字机分离渲染。

第二类是**非流式多人协作群聊（像飞书群、GitHub / Gitee 评论）**。飞书这边按非流式发送设计，而且一个代码修复任务动辄调十几次读文件、跑命令，如果把每次工具调用都实时发到群里，很快就会把群刷屏吵死。所以我们把中间全部工具进度实时落盘到 **SQLite 心跳快照 + 全链路 Tracing**（随时可用状态命令或本地追踪面板看实时进展），对外则由协调层按状态收口，只在关键里程碑（草稿就绪、需要人工澄清、失败阻塞、审批交付）推送精炼的飞书卡片或摘要，纯确认回复直接静默不刷屏；在支持原地更新卡片的 IM（如飞书/钉钉卡片 PATCH 接口）里，还可以采用**单张进度卡片节流原地刷新（Throttle，如每 2 秒最多更新一次）**，既给足确定性反馈又不制造一条多余刷屏消息。


### 一、考察点

1. **多端差异化推送架构能力**：懂得区分“单人交互式流式终端/Web”与“多人协作 IM 群聊/Issue 评论”的体验边界，避免一刀切把工具日志刷屏轰炸群聊。
2. **事件驱动解耦设计**：能否把“Agent 内核产生事件（Event Producer）”与“不同展示端如何消费/节流渲染（Event Consumer / Presenter）”彻底解耦。
3. **Java + Python 工程落地对照**：熟悉 Keeper 的流式回调钩子与心跳落盘，也清楚 Java 后端用 Spring WebFlux SSE / `SseEmitter` + 节流更新（Throttled Patch）支撑高并发长流的实现细节。

---

### 二、核心概念与动机

Agent 执行与传统单轮聊天最大的交互体验落差在于**“长沉默窗口”**：
- 一次多步任务可能经历 10 轮工具调用，耗时 60～180 秒；
- **如果完全黑屏不反馈**：用户 10 秒就会怀疑“卡死了”，反复刷新重发导致重复执行；
- **如果无差别全量推送**：在 Web 端会把原始 5 万字工具日志和 `<think>` 草稿糊满屏幕；在飞书/企微群里更会瞬间发 20 条消息把协作群刷爆，同时迅速撞上 IM 平台开放 API 的频控限流（如飞书单群/单机器人 QPS 限制）。

因此核心架构原则是：**内核统一产出细粒度结构化事件流，出口按渠道能力做投影、节流与里程碑聚合**。

---

### 三、底层实现原理

#### 事件总线 + 多端投影推送架构（内核与展示彻底解耦）

```mermaid
flowchart LR
    LOOP["Agent 主循环<br/>(LLM Stream + Tool Hooks)"] --> BUS["统一结构化事件流 (AgentEvent)<br/>thinking | tool_start | tool_end | delta | milestone | heartbeat"]

    BUS --> S1["观测与心跳存储 (全量无损)<br/>SQLite WAL / Redis Stream + OTel Trace"]
    BUS --> S2["Web / 终端流式投影<br/>Spring WebFlux SSE (Flux&lt;ServerSentEvent&gt;)<br/>按 event 类型分轨渲染"]
    BUS --> S3["IM 群聊/卡片投影 (防刷屏)<br/>1. 仅里程碑事件发新卡片<br/>2. 可选: 单卡节流原地 PATCH (每2s限频)"]
    BUS --> S4["GitHub / 邮件异步投影<br/>静默聚合 -> 仅终态/阻塞发汇总评论"]
```

#### 统一事件协议（Event Taxonomy）设计
不管底层是 Python 还是 Java，建议统一成 6 类标准事件：
1. `thinking_delta`：模型内部推理增量（前端放可折叠灰色思考区）；
2. `tool_start` / `tool_end`：工具名、**脱敏后的摘要参数**、执行状态与耗时（绝不直接把几万字工具原始输出全推前端，只推精炼摘要与查看链接）；
3. `text_delta`：面向用户的最终回复正文打字机流；
4. `heartbeat`：每 10～15 秒发一次，兼顾保活 SSE 连接与更新后台 Watchdog 存活时间；
5. `milestone`：状态跃迁（`PLAN_READY`、`DRAFT_READY`、`WAITING_APPROVAL`、`BLOCKED`），专供 IM 群聊触发结构化卡片；
6. `done` / `error`：携带总耗时、Token 消耗与可观测 `trace_id` 优雅收口。

---

### 四、实例推演

同一场“修复订单服务导出超时 Bug（耗时 95 秒、调用 9 次工具）”任务，在三种端上的实时反馈对比：
1. **Web / CLI 流式端**：
   - `t=1s`：收到 `tool_start(grep, "exportOrders")` → UI 显示旋转进度项“正在定位导出代码”；
   - `t=4s`：收到 `tool_end(grep, 耗时 0.8s, 命中 3 文件)` → 进度项打绿勾，折叠细节；
   - `t=60s`：测试通过后开始流式吐 `text_delta`，前端打字机渲染根因与 Diff 摘要；全程用户清晰可见每一步进展。
2. **飞书多人协作群（Keeper 模式）**：
   - `t=0s`：静默接单或仅原地表情回应（避免“收到，我开始处理了”类噪音）；
   - `t=1s~85s`：9 次工具调用全部写进 SQLite 心跳快照与 Tracing 面板，群里**零刷屏**；若支持卡片原地更新，则只发 1 张进度卡片并每 3 秒节流 PATCH 更新当前阶段；
   - `t=95s`：验收通过触发 `milestone(DRAFT_READY)`，群里只发出 1 张精炼飞书交互卡片（摘要 + Diff 链接 + 审批按钮）。
3. **异常卡死兜底**：
   - 若某次测试命令在 `t=40s` 死锁，心跳停止更新，超过静默阈值（如 180s）后 Watchdog 强制掐断并触发 `milestone(BLOCKED)` 推送清晰卡点，绝不让群里永远静默装死。

---

### 五、方案对比

#### 流式推送技术栈对照：Python (Keeper) vs Java (Spring Boot)

| 对比维度 | Python (`asyncio` 回调 / FastAPI SSE) | Java Spring MVC (`SseEmitter` + JDK 21 虚拟线程) | Java Spring WebFlux (`Flux<ServerSentEvent>`) |
| :--- | :--- | :--- | :--- |
| **并发连接模型** | 单线程事件循环协程，轻内存扛万级流 | 每连接一虚拟线程（Project Loom），同步写法 + 非阻塞挂载 | Reactor Netty 少量 EventLoop 线程事件驱动 |
| **编程心智成本** | 低（`async/await` + `yield` 直觉自然） | **极低**（与传统 Spring MVC/JDBC 代码无缝兼容） | 中高（需熟练掌握 Reactor 响应式操作符与背压） |
| **背压与连接清理** | 需注意客户端断开检测与生成器取消清理 | 必须注册 `onCompletion / onTimeout / onError` 防内存泄漏 | 原生支持背压（`onBackpressureBuffer/Drop`）与 `doFinally` 精准释放 |
| **适用场景** | AI 原生 Python 服务端、本地 CLI/Agent 进程 | **传统 Spring Boot 企业业务团队接入 Agent SSE 首选** | 超高并发网关层、纯响应式流式代理与消息聚合服务 |

---

### 六、工程实现

#### Java (Spring WebFlux)：分轨 SSE 流式推送 + IM 群聊单卡节流更新（防刷屏 & 防限流）

```java
// 1. Web 流式端：将统一 AgentEvent 流转为分轨 SSE，并自动附加保活心跳与断连清理
public Flux<ServerSentEvent<String>> toSseStream(Flux<AgentEvent> eventFlux) {
    Flux<ServerSentEvent<String>> events = eventFlux.map(ev -> ServerSentEvent.<String>builder()
            .id(ev.eventId())
            .event(ev.type())       // "thinking" | "tool_status" | "delta" | "milestone" | "done"
            .data(ev.toSafeJson())  // 工具参数与输出已脱敏截断
            .build());

    Flux<ServerSentEvent<String>> keepAlive = Flux.interval(Duration.ofSeconds(15))
            .map(i -> ServerSentEvent.<String>builder().comment("heartbeat").build());

    return Flux.merge(events, keepAlive)
            .takeUntil(sse -> "done".equals(sse.event()) || "error".equals(sse.event()))
            .doOnCancel(() -> log.info("SSE client disconnected, release upstream subscription"));
}

// 2. IM 群聊端防刷屏投影：普通进度事件按 2.5 秒采样节流原地更新单张卡片；关键里程碑即时推送
public Disposable bindToImGroupCard(String messageCardId, Flux<AgentEvent> eventFlux, ImCardClient imClient) {
    Flux<AgentEvent> throttledProgress = eventFlux
            .filter(ev -> "tool_status".equals(ev.type()))
            .sample(Duration.ofMillis(2500)); // 节流：不管 2.5 秒内调了多少次工具，最多 PATCH 一次卡片

    Flux<AgentEvent> immediateMilestones = eventFlux
            .filter(ev -> "milestone".equals(ev.type()) || "done".equals(ev.type()) || "error".equals(ev.type()));

    return Flux.merge(throttledProgress, immediateMilestones)
            .concatMap(ev -> imClient.patchCardAsync(messageCardId, renderCompactCard(ev)))
            .subscribe();
}
```

---

### 七、易混淆点

1. **误区：流式输出只要把 LLM 返回的 `delta.content` 原样透传给前端就行。**
   - **纠正**：现代推理模型与 Agent 的流里同时混杂着**思考片段、工具调用增量参数、敏感日志和最终正文**。必须经过后端事件分类器拆轨、脱敏、截断后再按结构化事件推送，否则用户会在界面上看到半截 JSON 或泄露的内部环境变量。
2. **误区：用 `SseEmitter` 做流式接口不配超时和回调也没关系。**
   - **纠正**：Spring MVC 默认异步超时通常只有 30 秒，Agent 跑 1 分钟就会直接抛 `AsyncRequestTimeoutException` 断流；而且若未在 `onCompletion / onError / onTimeout` 中注销上游订阅器，长连接泄漏会迅速把堆内存和上游任务槽打爆。

---

### 八、高频连续追问

1. **面试官追问**：*“那如果后台修代码跑了 2 分钟，群里用户以为机器人卡死了怎么办？”*
   - **应对思路**：有两个办法兜底：一是维护者随时可以查状态命令或看健康接口/追踪面板，立刻看到当前工单停在哪个阶段、最后一次调了什么工具、几秒前刚报过心跳；二是真卡死超过静默阈值（默认 180 秒无心跳），Watchdog 会主动掐断并把阻塞/中断原因推出来提醒人介入，不会永远装死。
2. **面试官追问**：*“用户在 Web 端流式看到一半不小心刷新了页面，重新打开怎么把已经吐出来的正文和后续还在跑的工具进度无缝接上？”*
   - **应对思路**：后端不要把流式吐字直接“发完即忘（Fire-and-Forget）”推给 HTTP 连接，而是由 Worker 先写入 **Redis Stream（或持久化事件表）**，SSE 接口只是消费该 Stream 的只读游标。页面刷新后，前端带着 `taskId`（及可选 `lastEventId`）重新订阅，服务端先快速回放已落库的增量事件快照，再无缝衔接后续实时推送，彻底解耦任务执行与浏览器连接生命周期。

---

## K-15. Python 怎么监听多聊天渠道并支持多会话并发执行？顺便讲讲 Python 里的协程和 `asyncio` 是什么关系、有什么区别？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`进阶` | **独立面经频次**：`2` 篇（携程）
- **Keeper 源码定位**：`keeper/orchestrator/worker/pool.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 先答基础概念：**协程（Coroutine）**是 Python 语言级的可暂停、可恢复函数对象，用 `async def` 定义，遇到 `await` 就主动挂起把控制权交出去，但协程对象自己不会动；**`asyncio`** 是 Python 标准库的异步调度框架，核心是**事件循环（Event Loop）**，加上 Task、异步队列、锁和非阻塞 I/O 多路复用。关系就是：**协程是干活的任务单元，`asyncio` 是调度这些任务在单线程里并发切换跑起来的发动机**。

再落到 Keeper 怎么监听多渠道和并发：我们在同一个 `asyncio` 事件循环里并发挂起飞书长连接监听、GitHub/Gitee Webhook HTTP 服务和 Watchdog 定时巡检。消息进来后不直接同步阻塞处理，而是送进异步调度器——**同一个工单会话分配独立串行车道**保证内部不乱序写冲突，**不同工单拆成前台问答池和后台修码池（后台默认最多 3 路并发，两池不互借名额）**并发推进。因为 Agent 99% 的耗时都在等模型 API、网络和子进程测试这些 I/O，用 `asyncio` 特别省内存且切换极快；至于同步阻塞的 SQLite 操作，统一卸载到后台线程池执行，绝不卡死事件循环。

如果把这套并发模型平移到 **Java 后端**，底层哲学完全一致，但 Java 提供了更强的多核并行与工程选择：过去传统 Tomcat 阻塞线程池扛不住大量 60 秒长耗时 LLM 请求，主流有两种现代解法——一是 **Spring WebFlux（Reactor Netty）**，和 Python `asyncio` 一样属于显式异步非阻塞事件循环，性能极高但需要全链路响应式编程且严禁阻塞 EventLoop；二是 **JDK 21 虚拟线程（Virtual Threads / Project Loom）**，它由 JVM 用户态调度器在遇到网络/锁阻塞时自动挂起（Unmount）载体线程，既能像 `asyncio` 一样以极低内存轻松扛住数万个 I/O 密集型 Agent 会话，又能保留直觉的同步代码写法，天然兼容传统 JDBC、事务与堆栈排错——并且同样要做好**按会话键串行隔离 + 前后台独立 Semaphore/Bulkhead 舱壁隔离**，避免后台重任务饿死前台交互。


### 一、考察点

1. **异步并发底层功底**：准确区分 Python 语言原语（Coroutine）与运行时调度引擎（`asyncio` Event Loop + OS `epoll/kqueue/IOCP` I/O 多路复用），理解单线程协作式多任务的边界与阻塞雷区。
2. **Agent 专属并发调度设计**：懂得“同会话保序串行 + 跨会话并发 + 前后台隔离舱壁（Bulkhead）”，防止后台耗时修码把前台问答彻底饿死。
3. **Python vs Java 并发栈迁移能力**：面向 Java + Agent 岗位，能清晰对比 `Python asyncio`、`Java WebFlux (Reactor)` 与 `JDK 21 虚拟线程` 的底层原理、踩坑点（如虚拟线程 `synchronized` Pinning / `asyncio` 同步阻塞）及工程选型。

---

### 二、核心概念与动机

为什么 Agent 后端天生是**极端 I/O 密集、长耗时、高连接数**的负载模型？
- 一次典型 Agent 请求耗时 30 秒，其中 **98% 以上时间都在等待**（等 LLM 首字返回、等流式吐字、等工具 HTTP/DB 返回、等沙箱子进程跑测试），真正消耗本机 CPU 的计算时间往往不到 200ms；
- **如果用传统“一请求一 OS 平台线程”模型**：每个 OS 线程默认占 ~1MB 栈内存加上内核态上下文切换开销，同时挂起 2,000 个长会话就可能吃掉 2GB 栈内存并把线程池彻底打满拒服；
- **异步协程 / 虚拟线程的价值**：把“等待 I/O 的逻辑任务”从昂贵的“操作系统内核线程”上解耦下来，在等待期间自动让出底层线程去服务其他会话，单机轻松支撑上万并发等待态会话。

---

### 三、底层实现原理

#### 1. Keeper `asyncio` 事件循环 + 前后台舱壁隔离调度架构

```mermaid
flowchart TB
    subgraph Loop["单线程 asyncio Event Loop (epoll / IOCP 非阻塞多路复用)"]
        L1["飞书长连接 Listener"]
        L2["GitHub/Gitee Webhook Server"]
        L3["Watchdog 定时巡检协程"]
        L1 & L2 --> DISP["异步调度器 (Dispatcher)"]
    end

    DISP --> LANE["按 session_id 哈希的串行车道<br/>(Per-Key Async Queue / Lock, 防同会话乱序写)"]
    LANE --> FG["前台问答池 (高优独立配额)<br/>快速响应状态查询与轻量问答"]
    LANE --> BG["后台修码池 (独立 Semaphore=3)<br/>两池不互借名额, 防后台饿死前台"]

    FG & BG -- "异步 HTTP (httpx) / 异步子进程" --> IO["OS 非阻塞 I/O (await 挂起让出 CPU)"]
    FG & BG -- "同步阻塞 SQLite / 加密库" --> TP["asyncio.to_thread() 卸载后台线程池"]
    FG & BG -- "纯 CPU 密集解析/大文本压缩" --> PP["ProcessPoolExecutor 进程池 (绕过 GIL)"]
```

#### 2. 协程与 `asyncio` 的核心协作机制
- **协程式挂起（Cooperative Multitasking）**：`async def` 调用后仅返回一个未执行的 `coroutine` 对象；将其包装为 `asyncio.Task` 注册进 Event Loop 后，Loop 在执行到 `await non_blocking_io()` 时把文件描述符注册到 OS 的 `epoll/kqueue/IOCP`，挂起当前协程栈帧并立刻切去执行下一个就绪的 Task；一旦 OS 通知该 Socket 可读，Loop 再唤醒原协程从 `await` 下一行继续跑。
- **为什么“永不阻塞事件循环”是铁律？**：因为是协作式单线程，一旦某个协程里写了同步 `requests.get()`、`time.sleep()` 或死循环算哈希，没有经过 `await` 交出控制权，整个进程里所有监听器、心跳和并发会话会**同时冻结**！

---

### 四、实例推演

#### 场景对照：高并发下 50 个前台用户提问 + 10 个后台重型修码任务同时涌入

1. **如果没有舱壁隔离（共用一个全局并发池 `max=10`）**：
   - 10 个后台修码任务瞬间占满全部 10 个槽位，每个跑 5 分钟；
   - 紧接着进来的 50 个简单状态查询/前台问答全部排队 5 分钟，用户端直接超时雪崩。
2. **引入两级隔离后（Keeper & Java 后端通用实践）**：
   - **第一级：同会话串行车道（Per-Session Keyed Lock/Queue）**：同一工单连续收到用户追问 1、追问 2 时严格保序排队，防止两个协程同时读写同一张工单状态和上下文造成并发错乱；
   - **第二级：前后台独立隔离池（Bulkhead Pattern）**：后台重型修码严格限制 `Semaphore(3)`（且配独立背压队列），前台轻量问答独享 `Semaphore(20)`，互不借用名额。哪怕后台排了 100 个重任务，前台用户查进度或提新问题依然秒级响应。

---

### 五、方案对比

#### Python `asyncio` vs Java `Spring WebFlux` vs Java `JDK 21 Virtual Threads`

| 对比维度 | **Python `asyncio`** | **Java `Spring WebFlux` (Reactor Netty)** | **Java `JDK 21+ Virtual Threads` (Project Loom)** |
| :--- | :--- | :--- | :--- |
| **底层调度模型** | 单线程用户态事件循环 + OS I/O 多路复用 | 少量固定 EventLoop 线程（通常 = CPU 核数）+ Netty 非阻塞 I/O | M:N 调度：大量轻量虚拟线程挂载在 ForkJoinPool 载体平台线程上，遇阻塞 I/O 自动 Unmount |
| **多核 CPU 利用** | 受单线程与 GIL 限制（需多进程部署如 Gunicorn/Uvicorn Workers） | **原生多核并行**（多 EventLoop 线程） | **原生多核并行**（多 Carrier 平台线程） |
| **编程范式与传染性** | `async/await` 显式染红，生态需全套异步库（`httpx/asyncpg`） | `Mono/Flux` 响应式链式编程，心智负担高，堆栈难调试 | **同步直觉代码写法**，无需染红，原生兼容 JDBC/阻塞 SDK 与清晰异常栈 |
| **最容易踩的致命坑** | 协程里误调同步阻塞函数（如 `requests` / 同步 DB）卡死整个 Loop | 在 Netty EventLoop 线程里做同步阻塞调用直接拖垮全站吞吐 | JDK 21 中在 `synchronized` 块或 JNI 内阻塞会导致 **Carrier 线程钉住（Pinning）**（JDK 21 需改用 `ReentrantLock`；JDK 24 JEP 491 已大幅缓解）；且不能用线程池思维池化虚拟线程，而应配合 `Semaphore` 限流 |
| **Agent 后端推荐定位** | Python AI 生态与本地/中小规模 Agent 编排核心 | 超高吞吐响应式 API 网关、流式 SSE 代理聚合层 | **现代 Java 后端构建高并发 Agent 服务与多工具调用编排的首选** |

---

### 六、工程实现

#### Java 21+：虚拟线程 + 按会话键串行车道 + 前后台独立 Semaphore 舱壁隔离调度器

```java
import java.util.concurrent.*;

public class VirtualThreadAgentScheduler implements AutoCloseable {
    // 1. 虚拟线程执行器：每个任务即开即用，不池化虚拟线程
    private final ExecutorService vtExecutor = Executors.newVirtualThreadPerTaskExecutor();

    // 2. 前后台独立舱壁（Bulkhead），绝不互借名额防饿死
    private final Semaphore foregroundQuota = new Semaphore(32);
    private final Semaphore backgroundQuota = new Semaphore(4);

    // 3. 按 sessionId 隔离的串行队列锁，保证同一工单/会话内部严格保序无写冲突
    //    注意：使用 ReentrantLock 替代 synchronized，避免在 JDK 21 虚拟线程上发生 Carrier Pinning！
    private final ConcurrentHashMap<String, ReentrantLock> sessionLocks = new ConcurrentHashMap<>();

    public CompletableFuture<String> submit(String sessionId, boolean isBackground, Callable<String> agentTask) {
        CompletableFuture<String> promise = new CompletableFuture<>();
        Semaphore pool = isBackground ? backgroundQuota : foregroundQuota;

        vtExecutor.submit(() -> {
            ReentrantLock sessionLock = sessionLocks.computeIfAbsent(sessionId, k -> new ReentrantLock(true));
            boolean acquiredQuota = false;
            try {
                // 先抢占对应隔离池配额（可设等待超时实现过载快速失败）
                acquiredQuota = pool.tryAcquire(10, TimeUnit.SECONDS);
                if (!acquiredQuota) {
                    promise.completeExceptionally(new RejectedExecutionException("Agent worker pool busy"));
                    return;
                }
                // 再获取同会话串行锁（不同会话完全并行，同一会话严格串行）
                sessionLock.lock();
                try {
                    promise.complete(agentTask.call());
                } finally {
                    sessionLock.unlock();
                }
            } catch (Throwable ex) {
                promise.completeExceptionally(ex);
            } finally {
                if (acquiredQuota) {
                    pool.release();
                }
            }
        });
        return promise;
    }

    @Override
    public void close() {
        vtExecutor.close();
    }
}
```

---

### 七、易混淆点

1. **误区：有了 `asyncio` 或 Java 虚拟线程，并发数就可以无限开，不需要加 `Semaphore` 限流。**
   - **纠正**：协程和虚拟线程解决的是“本机线程内存与切换开销”，但并没有消除**下游资源的硬上限**（比如上游 LLM API 的 RPM/TPM 限额、数据库连接池大小、本地磁盘与 Git Worktree 数量）。不加 `Semaphore` 直接并发起 5000 个虚拟线程调数据库或大模型，瞬间就会把下游打挂。正确做法是**“虚拟线程/协程负责廉价并发，Semaphore 负责下游背压与资源隔离”**。
2. **误区：Python 协程能自动利用多核 CPU 并行加速代码解析或大矩阵计算。**
   - **纠正**：`asyncio` 是单线程**并发（Concurrency）**而非多核**并行（Parallelism）**。它对等待网络/磁盘 I/O 有奇效，但对纯 CPU 密集型计算毫无加速效果，反而会阻塞事件循环；CPU 密集活必须卸载到 `ProcessPoolExecutor` 或 C/Rust 扩展中执行。

---

### 八、高频连续追问

1. **面试官追问**：*“如果在 `asyncio` 协程里不小心调了一个耗时 5 秒的同步阻塞函数（比如同步 `requests.get` 或死循环算哈希），会发生什么？”*
   - **应对思路**：整个事件循环会被彻底卡住 5 秒——这 5 秒内所有其他协程（包括飞书心跳、新 Webhook 接收、Watchdog 巡检、前台问答）全都得不到调度。解决办法就是**I/O 用异步客户端（如 `httpx` / 异步子进程），无法替换的同步阻塞库（如 SQLite）扔进线程池（`asyncio.to_thread`）执行，纯 CPU 密集计算丢进进程池**；线上还可以在 `asyncio` 中开启 `slow_callback_duration` 或埋点监控 `event_loop_lag_ms`，一旦单次循环抖动超 100ms 立即告警定位阻塞源头。
2. **面试官追问**：*“Java 里用虚拟线程实现类似 Keeper 的调度器时，如果用 `ThreadLocal` 透传 `trace_id` 和用户租户上下文，高并发下有什么隐患？该怎么替代？”*
   - **应对思路**：虚拟线程数量动辄上万且随请求频繁创建销毁，若在 `ThreadLocal` 中缓存大对象（如 buffer、formatter）会导致严重内存膨胀，且父子任务跨线程传播容易漏清理引发串租户污染。JDK 21+ 推荐使用 **`ScopedValue`**（不可变、作用域退出自动释放、天然支持 `StructuredTaskScope` 向子虚拟线程零拷贝继承），既安全又极其省内存。

---
