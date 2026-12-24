---
id: G-BKD-01
tier1: general
project_id: null
module: 14-java-agent-backend
subtopic: SSE vs WebSocket、Server-Worker 多副本、Leader 选举防脑裂与高并发限流
qtype: 工程实践题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-006
    company: 字节跳动
    role: Agent开发
    round: 一面
    original_phrasing: Agent 前端流式展示选择 SSE 还是 WebSocket？两者分别适合什么交互场景？
  - note_id: XHS-019
    company: 蚂蚁集团
    role: 智能体与大模型应用工程
    round: 一面/二面
    original_phrasing: 并发，怎么测试的，失败怎么定义的，后续优化思路
  - note_id: XHS-024
    company: 小红书
    role: 日常研发偏后端（Coding Agent + 后端）
    round: 一面
    original_phrasing: 为什么要设计多副本和 Leader 选举？Leader 故障如何接管？如果发生网络分区，出现两个 Leader，如何避免任务重复执行？
  - note_id: XHS-033
    company: 携程
    role: Agent开发
    round: 一面
    original_phrasing: agent 高并发场景遇到过吗？解决方法
chains:
  - chain-java-agent-backend
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - SSE
  - WebSocket
  - Leader选举
  - 防脑裂FencingToken
  - 高并发限流降级
title: Agent 前端流式展示选 SSE 还是 WebSocket？高并发下 Server-Worker 多副本架构如何做 Leader 选举、防脑裂任务重复执行与限流降级？
oral_script: |
  这道题横跨了 Agent 前后端通信与分布式后端架构两个高频深水区，我拆成三块来答。

  **第一块：前端流式展示选 SSE 还是 WebSocket？**
  绝大多数文本/卡片对话型 Agent（包括中间工具调用状态推送）首选 **SSE（Server-Sent Events）**，而不是一上来就上 WebSocket。因为 Agent 交互天然是“客户端发一次请求、服务端持续推几十秒增量事件”的单向流，SSE 基于标准 HTTP/1.1 或 HTTP/2，天然穿透企业代理和负载均衡、自带 `EventSource` 断线自动重连和 `Last-Event-ID` 断点续传，服务端连接状态也轻得多；即便用户中途想点“停止”或发“审批确认”，只需发一个独立的 REST `POST /cancel` 或 `/approve` 控制接口即可，没必要为了偶尔一次上行控制强行维护全双工长连接。只有在**真正高频双向实时交互**场景——比如全双工语音/视频实时打断、多人协同画布编辑、交互式云端终端（PTY）——才必须选 **WebSocket（或 WebRTC）**。

  **第二块：高并发 Server-Worker 多副本、Leader 选举与防脑裂重复执行。**
  生产里要把**无状态接入层（Gateway/SSE Server）**、**调度协调层（Scheduler）**和**执行层（Worker 池）**拆开，通过消息队列（Kafka / Redis Streams）和持久状态机解耦。为什么要给调度协调层做多副本 + Leader 选举？因为定时巡检、超时任务回收（Watchdog）、任务分派协调需要单点权威决策避免重复扫描，但单副本一挂就全站停摆，所以部署多副本并通过 **etcd / ZooKeeper 租约（Lease）或 Raft** 选出唯一 Active Leader；一旦 Leader 宕机租约到期，Standby 副本在秒级抢占新任期接管调度。

  但分布式系统最经典的坑是**网络分区导致“双 Leader 脑裂”**（旧 Leader 只是 GC 卡顿或断网了，自己以为还是 Leader，把同一个任务又派发了一次）。**绝对不能只靠“谁持有分布式锁”来防重**，必须落两道铁闸：第一道是 **单调递增 Fencing Token（纪元号 / `epoch`）**：每次选主生成严格递增的 `leader_epoch`（如 `etcd revision`），下发任务和写数据库状态时都必须带上 `epoch`，底层数据库或 Worker 拒绝一切 `epoch < current_epoch` 的旧 Leader 僵尸指令；第二道是 **状态机唯一键 + 幂等消费（CAS）**：任务表以 `(task_id, step_no)` 或 `execution_id` 建唯一索引，Worker 领单和写外部副作用前做原子 CAS（`WHERE status='PENDING' AND version=?`）并透传 `idempotency_key`，哪怕真发了两条消息也只会真正执行一次。

  **第三块：Agent 高并发压测与限流降级。**
  Agent 高并发的瓶颈往往不在 CPU，而在**长连接 FD 耗尽、同步阻塞线程打满、以及上游 LLM 的 RPM/TPM 限流**。后端架构上用 **Java 21 虚拟线程 / Spring WebFlux（或 Python asyncio）** 扛住万级流式连接；入口按**租户 + 模型池做双层令牌桶限流（同时限制 QPS 和预估 TPM）**；突发流量走消息队列异步削峰 + 前后台隔离池；遇到上游模型 429/超时时触发**熔断器 + 跨厂商/多 Key 轮询 + 降级至轻量模型或缓存回答**；压测时要重点定义清晰失败口径（不仅看 HTTP 5xx，还要把 TTFT 超 SLA、流中途断连、工具超时熔断、格式校验失败都计入端到端失败率）。
---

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
