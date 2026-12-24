---
id: G-MEM-01
tier1: general
project_id: null
module: 05-memory
subtopic: 记忆分层与长期记忆提取、准入、存储、检索全链路
qtype: 底层原理题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
- note_id: SEED-001
  company: 小红书
  role: Agent 与全栈方向
  round: 二面
  original_phrasing: "Agent 中的 Memory 信息如何进行提取、存储和检索？"
- note_id: XHS-002
  company: 美团
  role: Agent开发
  round: 一面
  original_phrasing: "Agent开发中，知识维护、记忆模块（短期/长期记忆）你是怎么考虑设计的？"
- note_id: XHS-004
  company: 网易互娱
  role: Agent开发
  round: 未知
  original_phrasing: "记忆如何设计的，长期记忆怎么设计、加载、召回、总结、更新？了解主流Agent的记忆管理方法吗？"
- note_id: XHS-006
  company: 字节跳动
  role: Agent开发
  round: 一面
  original_phrasing: "短期上下文与长期 Memory 分别保存什么？如何避免把所有历史信息持续塞进窗口？"
- note_id: XHS-007
  company: 阿里巴巴
  role: AI应用开发
  round: 二面
  original_phrasing: "讲讲上下文压缩和记忆管理：记忆怎么提取，整体怎么设计？"
- note_id: XHS-015
  company: 快手
  role: Agent研发
  round: 一面
  original_phrasing: "memory 模块是你在设计吗？讲一下"
- note_id: XHS-016
  company: 百度
  role: Agent开发
  round: 一面
  original_phrasing: "上下文记忆体系里，短期记忆和长期记忆分别指什么"
- note_id: XHS-019
  company: 蚂蚁集团
  role: 智能体与大模型应用工程
  round: 一面/二面
  original_phrasing: "memory 模块介绍与 memory 注入机制"
- note_id: XHS-026
  company: 拼多多
  role: AI Agent研发
  round: 一面
  original_phrasing: "有没有区分短期记忆和长期记忆，什么情况下会压缩"
- note_id: XHS-038
  company: 月之暗面（Kimi）
  role: Agent开发
  round: 一面
  original_phrasing: "长期记忆怎样实现？哪些内容值得写入长期记忆，怎样筛选？记忆提取是否异步执行？向量召回有哪些问题？"
chains:
- chain-context-memory
keeper_status: 已实现
keeper_refs:
- path: keeper/memory_engine/consolidate/consolidator.py
  note: 异步记忆整合、去重、证据溯源与分节更新
- path: keeper/context_engine/segments/memory.py
  note: 上下文记忆段按相关性按需注入
tags:
- 记忆分层
- 长期记忆
- 准入筛选
- 混合检索重排
- 异步提取
title: "短期、中期/工作记忆与长期记忆如何划分？跨会话长期记忆的提取、准入筛选、表结构存储与检索重排如何设计？"
oral_script: |-
  我会先用**“作用域 + 生命周期 + 存储介质”**把三层记忆划清，再讲长期记忆“提取 → 准入 → 存储 → 检索重排 → 注入”的完整闭环。

  第一，**三层记忆划分**：
  - **短期记忆（Short-term / Session Context）**：当前会话窗口内的原始对话、工具调用和即时观察，随会话结束即消亡，存在内存/会话 Checkpoint 里，解决“当前任务连贯推理”；
  - **中期/工作记忆（Working Memory）**：单次长任务跨多轮沉淀的结构化状态——如当前任务计划、活跃约束账本、已验证事实和失败避坑记录，存在状态库（SQLite/PG/Redis），解决“上下文压缩后不丢任务目标”；
  - **长期记忆（Long-term Memory）**：**跨会话持久复用**的信息，按认知类型再细分为三类：**语义记忆**（用户画像/偏好/稳定事实，如“偏好 Java 21 + 简洁中文回复”）、**情景记忆**（重要历史事件摘要与时间戳，如“3 月迁移过支付网关”）、**程序性记忆**（沉淀下来的 SOP、排障经验或 Skill）。

  第二，**长期记忆的写入（异步提取 + 严格准入）**：
  记忆提取**必须异步执行**（回合结束或会话空闲后走消息队列由小模型处理，绝不阻塞主对话延迟）。最容易踩的坑是把临时垃圾话（如“今天好累”“把这行改成红色”）全写进长期库污染未来所有会话，因此必须设**准入筛选闸门**：只准入“跨会话可复用、高置信度、有明确来源证据（`src_turn_id`）”的事实，过滤一次性任务过程噪音，且写入前必须先检索已有相似记忆，执行 **`ADD / UPDATE / NOOP / INVALIDATE`** 四元决策，防重复与冲突。

  第三，**存储架构与检索重排**：
  单一向量库绝对不够（向量检索对精确专有名词、时间范围、否定词和结构化属性极弱），生产级通常采用**三元混合存储**：关系型 DB（PostgreSQL/MySQL）存权威事实元数据、作用域、版本与有效期；向量索引（pgvector/Milvus）存语义向量；倒排/BM25 索引存精确关键词（复杂场景可补轻量实体关系图）。
  检索时先按 `tenant_id + user_id + scope` 硬过滤并剔除已失效记录，再走 **BM25 + 向量双路召回**，最后用 **综合重排公式**（语义相关性 + 时间衰减 Recency + 重要性/访问频次 Importance + 置信度）取 Top-K，按固定预算注入上下文，绝不破坏前面的静态缓存前缀。
---

### 一、考察点

1. **记忆分层清晰度**：能否清晰区分短期上下文（Context）、中期工作状态（Working Memory）与长期记忆（Semantic / Episodic / Procedural），并说明每层的存储介质与生命周期。
2. **准入与防污染意识**：是否回答到 Kimi/联想高频痛点——“哪些值得存、怎么防止临时垃圾对话污染长期记忆、是否异步提取”。
3. **存储与检索工程深度**：能否指出纯向量检索的缺陷（专有名词不准、时间/否定语义失灵、难做精确更新删除），并设计出落地的表结构与多维重排策略。

---

### 二、核心概念与设计动机

很多团队最初做长期记忆的方式非常粗糙：把所有历史聊天按 chunk 切块全塞进向量库，每次用户发新消息就拿 Query 去搜 Top-5 塞进 Prompt。上线一周就会翻车：
1. **垃圾记忆淹没真正偏好**：用户上周随口说“帮我写个 mock 金额 9999”，结果本周做真实报表时向量库把“9999”召回出来造成幻觉；
2. **向量召回语义误杀**：向量相似度分不清“我喜欢喝咖啡”和“我戒咖啡了”（两句话余弦相似度高达 0.9+），也搜不准精确工号/项目代号；
3. **主链路变慢且不可控**：同步调大模型提取记忆，每轮回复凭空多等 2 秒。

因此，现代 Memory 引擎（如 Mem0、Letta/MemGPT、Zep 以及 Keeper 的 `memory_engine`）都将记忆系统拆解为**“异步提炼与准入写入管线（Write Path）”**和**“硬过滤 + 混合召回 + 多维重排注入管线（Read Path）”**两条独立链路。

---

### 三、底层实现原理

完整的长期记忆读写架构如下：

```mermaid
flowchart TB
    subgraph ReadPath["在线读路径 (低延迟 < 80ms, 注入前执行)"]
        Q["当前用户 Query + 会话上下文"] --> Rewrite["轻量实体/查询改写 (可选)"]
        Rewrite --> Filter["硬过滤: tenant_id / user_id / scope / status=ACTIVE"]
        Filter --> R1["向量召回 (语义相似)"]
        Filter --> R2["BM25 / 精确实体召回"]
        R1 & R2 --> Fuse["RRF 融合 + 多维重排\n(相关性 + 时间衰减 + 置信度 + 重要性)"]
        Fuse --> Inject["预算截断 Top-K -> 注入动态记忆段"]
    end

    subgraph Storage["权威存储层 (主从同步)"]
        PG["主事实表 (PostgreSQL / SQLite)\n权威真相源 + 版本 + 有效期 + 溯源"]
        VEC["向量索引 (pgvector / Milvus)"]
        FTS["全文倒排索引 (BM25 / ES)"]
        PG -. "异步/事务同步" .-> VEC
        PG -. "异步/事务同步" .-> FTS
    end

    subgraph WritePath["离线/异步写路径 (MQ 解耦, 零主链路延迟)"]
        Turn["会话回合结束 / 空闲触发"] --> Extract["小模型抽取候选记忆 + 绑定 src_msg_id"]
        Extract --> Gate{"准入闸门\n1. 非一次性过程噪声?\n2. 跨会话可复用?\n3. 置信度 >= 阈值?"}
        Gate -- "拒绝" --> Drop["丢弃 / 仅留原始归档日志"]
        Gate -- "通过" --> Match["检索 Top-K 已有相似记忆"]
        Match --> Decide{"冲突与去重决策\nADD / UPDATE / NOOP / INVALIDATE"}
        Decide --> PG
    end

    PG <--> Filter
```

**长期记忆准入筛选的四条硬标准**（哪些该写、哪些绝不写）：
1. **跨会话复用价值**：用户稳定偏好（语言风格、技术栈、忌口）、客观长期事实（岗位、所在团队、常用仓库规范）、经验证的 SOP 经验 → **准入**；
2. **过滤一次性过程噪音（Process-Only Filter）**：单次调试中的临时变量、寒暄、未确认的猜测、仅限本次任务的临时要求 → **拒绝写入长期记忆**（参考 Keeper `consolidator.py` 中的 `_is_process_only_episode` 过滤逻辑）；
3. **可溯源性（Evidence Provenance）**：每条长期记忆必须携带来源消息 ID（`src_msg_id`）和提取时间，无来源证据的“模型脑补条”直接丢弃（参考 `_drop_bullets_without_src`）；
4. **结构化与原子化**：一条记忆只表达一个独立事实（如拆成“所在城市：杭州”和“饮食忌口：不吃香菜”两条，而不是揉成一段 300 字日记），方便后续精确更新与单条遗忘。

**纯向量召回的四大痛点与解法**：
- **痛点 1：专有名词/精确代号不准** → 补 BM25 全文召回与实体标签精确匹配；
- **痛点 2：极性/否定语义盲区**（“喜欢 X”与“讨厌 X”向量极近）→ 结构化三元组 `(Subject, Predicate, Object)` + 冲突时显式 `INVALIDATE` 旧记录；
- **痛点 3：时间盲区**（半年前旧结论分数高于昨天的最新变更）→ 重排加入时间衰减因子 $\exp(-\lambda \Delta t)$ 并标注 `valid_from / valid_to`；
- **痛点 4：隐含关联召回不到**（说“我离职了”和“公司附近餐厅”字面向量不近）→ 引入实体图谱/隐含依赖标签（详见 `G-MEM-02`）。

---

### 四、具体业务实例推演

以 **“一位后端工程师连续使用 Coding Agent 三周”** 为例：
- **第 1 天会话**：用户说：“以后生成代码都用 Java 21 Record，别用 Lombok，今天先把 `OrderController` 的超时改成 5s。”
  - **短期记忆**：包含完整的 `OrderController` 修改代码和编译日志；
  - **异步提取 + 准入闸门**：
    - 候选 A：`用户代码风格偏好：优先使用 Java 21 Record，禁用 Lombok` → **跨会话稳定偏好，置信度 0.95 → `ADD` 写入语义记忆**；
    - 候选 B：`把 OrderController 超时改成 5s` → **单次任务操作过程 → 拒绝写入长期偏好库**（仅记入按日情景历史日志）。
- **第 10 天新会话**：用户说：“帮我新建一个 `UserProfileDTO`。”
  - **在线读路径**：按 `user_id + scope=global/repo_A` 过滤并召回候选 A，按固定预算注入上下文记忆段；模型无需用户重复叮嘱，直接生成基于 Java 21 `record` 的 DTO。
- **第 20 天新会话**：用户说：“这个老项目 JDK 还是 11，在这个仓库里先用 Lombok 吧。”
  - **作用域分层更新**：不覆盖 `scope=global` 的偏好，而是在 `scope=repo:legacy-order` 写入更高优先级的局部规则“该仓库 JDK 11，允许使用 Lombok”，检索注入时按 `repo > global` 优先级覆盖。

> **Keeper 工程对照与务实取舍**：Keeper 在 `keeper/memory_engine/consolidate/consolidator.py` 中实现了带文件锁并发保护、过程噪音过滤、证据溯源校验与语义去重的记忆整合引擎，并通过 `keeper/context_engine/segments/memory.py` 做按节相关性注入；但经过离线消融评测发现，在通用短任务/独立仓库任务中盲目开启长期记忆反而可能引入噪声干扰，因此 Keeper 采用**能力完备、配置默认按需开启**的务实策略（这也正好回应“记忆不是越多越好”的工程原则）。

---

### 五、方案对比与设计取舍

| 维度 | 短期记忆（Session Context） | 中期/工作记忆（Working Memory） | 长期记忆（Long-term Memory） |
| :--- | :--- | :--- | :--- |
| **保存内容** | 原汁原味的本轮对话与工具观测 | 任务计划、活跃约束、已验证事实、失败避坑 | 跨会话用户偏好、客观事实、历史事件、SOP |
| **生命周期** | 单次会话（秒~小时） | 单次长任务生命周期（分钟~天） | 跨会话持久化（周~年，带衰减/失效） |
| **存储介质** | 内存 + Checkpoint 归档 | 关系型 DB / Redis（强结构化） | 主事实表（PG）+ 向量索引 + BM25 + 可选图谱 |
| **读写时机** | 每步同步读写 | 每步校验与增量更新 | 读：回合前低延迟召回；写：**回合后异步提取** |
| **核心挑战** | 窗口限制、Context Rot、Prompt Cache | 改口冲突覆盖、断点续跑一致 | 准入防污染、隐含过时冲突、多存储级联删除 |

---

### 六、工程实现

下面给出生产级 **PostgreSQL + pgvector 权威记忆表结构** 与 **Java 混合检索多维重排逻辑**：

```sql
CREATE TABLE agent_long_term_memory (
    memory_id       VARCHAR(64) PRIMARY KEY,
    tenant_id       VARCHAR(64) NOT NULL,
    user_id         VARCHAR(64) NOT NULL,
    scope_key       VARCHAR(128) NOT NULL DEFAULT 'global', -- global / repo:xxx / project:yyy
    memory_type     VARCHAR(24) NOT NULL, -- SEMANTIC / EPISODIC / PROCEDURAL
    entity_tags     TEXT[] NOT NULL DEFAULT '{}', -- 实体标签如 {"company:acme", "food"}，支撑隐含关联
    content         TEXT NOT NULL,
    embedding       VECTOR(1536),
    confidence      REAL NOT NULL DEFAULT 0.8,
    importance      REAL NOT NULL DEFAULT 0.5,
    access_count    INT NOT NULL DEFAULT 0,
    status          VARCHAR(16) NOT NULL DEFAULT 'ACTIVE', -- ACTIVE / SUPERSEDED / DELETED
    superseded_by   VARCHAR(64),
    src_session_id  VARCHAR(64) NOT NULL,
    src_msg_id      VARCHAR(64) NOT NULL,
    valid_from      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    valid_to        TIMESTAMP,
    last_accessed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    version         INT NOT NULL DEFAULT 1 -- 乐观锁防并发覆盖
);
CREATE INDEX idx_mem_scope_active ON agent_long_term_memory (tenant_id, user_id, scope_key) WHERE status = 'ACTIVE';
```

```java
// 多维融合重排：RRF 语义/关键词分 + 时间衰减 + 重要性 + 作用域优先级
public List<MemoryItem> hybridRetrieveAndRerank(String tenantId, String userId,
                                                String repoScope, String query, int topK) {
    // 1. 双路召回（均强制携带 tenant/user/scope/ACTIVE 硬过滤）
    List<ScoredMem> vecHits = memoryRepo.vectorSearch(tenantId, userId, List.of(repoScope, "global"), query, 20);
    List<ScoredMem> bm25Hits = memoryRepo.bm25Search(tenantId, userId, List.of(repoScope, "global"), query, 20);

    // 2. RRF 融合 + 时间衰减 (半衰期 30 天) + 置信度/作用域加权
    Map<String, Double> rrfScores = computeRrf(vecHits, bm25Hits, /*k=*/ 60);
    Instant now = Instant.now();

    return mergeCandidates(vecHits, bm25Hits).stream()
        .sorted(Comparator.comparingDouble((MemoryItem m) -> {
            double rel = rrfScores.getOrDefault(m.id(), 0.0);
            double days = Math.max(0, Duration.between(m.lastAccessedAt(), now).toDays());
            double recency = Math.exp(-0.023 * days); // ~30 天衰减至 0.5
            double scopeBoost = m.scopeKey().equals(repoScope) ? 1.25 : 1.0;
            return -(rel * 0.55 + recency * 0.20 + m.importance() * 0.15 + m.confidence() * 0.10) * scopeBoost;
        }))
        .limit(topK)
        .toList();
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：把“长期记忆”和“企业 RAG 知识库”混为一谈**
   - **区分**：RAG 是**静态/低频变更的共享领域文档库**（公司制度、API 文档、代码库）；Memory 是**随交互动态演化的个体/会话专属状态与经验**（写频率高、强个性化、强时效冲突与遗忘需求）。
2. **避坑二：把动态检索出来的长期记忆每轮塞进静态 System Prompt 最前面**
   - **后果**：每轮 Query 变了，召回的 Top-5 记忆就变，直接把后面整个上下文的 Prompt Cache 全部击穿。
   - **正确做法**：会话级稳定画像可在会话启动时一次性加载进静态区；随 Query 动态召回的记忆，应放在缓存断点之后的独立段落或当轮用户消息上下文中。
3. **避坑三：只写不删、只增不改**
   - **后果**：记忆库半年膨胀出几千条互相打架的旧偏好，检索准确率断崖下跌。必须配套冲突消解、衰减遗忘与级联清理（详见 `G-MEM-02`）。

---

### 八、连续追问与延伸

1. **追问 1**：用户以前存过“喜欢在公司附近某餐厅吃饭”，今天突然说“我离职了”，这两句话字面完全不挨着，你怎么把那条旧偏好召回出来并标记失效？用户要求彻底删除一条记忆时，摘要/向量/缓存怎么级联清理？（→ 详见 `G-MEM-02`）
2. **追问 2**：多租户、多代码仓库并发使用时，Memory 怎么防串扰、防并发覆盖？面试官质疑“你这个记忆模块到底有没有用”时怎么用消融实验证明？（→ 详见 `G-MEM-03`）
3. **追问 3**：把这整套记忆系统画成完整的系统设计图（含离线/在线服务边界、扩展性）怎么讲？（→ 详见 `SD-01`）
