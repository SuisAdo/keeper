# 05. Memory 记忆系统

## G-MEM-01. 短期、中期/工作记忆与长期记忆如何划分？跨会话长期记忆的提取、准入筛选、表结构存储与检索重排如何设计？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`深入` | **独立面经频次**：`26` 篇（字节跳动, 字节跳动（抖音）, 小红书, 快手, 拼多多, 携程, 月之暗面（Kimi）, 百度, 科大讯飞, 网易互娱, 美团, 腾讯（IEG）, 蚂蚁集团, 阿里云, 阿里巴巴, 阿里巴巴（淘天））
- **Keeper 源码定位**：`keeper/memory_engine/consolidate/consolidator.py`、`keeper/context_engine/segments/memory.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 我会先用**“作用域 + 生命周期 + 存储介质”**把三层记忆划清，再讲长期记忆“提取 → 准入 → 存储 → 检索重排 → 注入”的完整闭环。

第一，**三层记忆划分**：
- **短期记忆（Short-term / Session Context）**：当前会话窗口内的原始对话、工具调用和即时观察，随会话结束即消亡，存在内存/会话 Checkpoint 里，解决“当前任务连贯推理”；
- **中期/工作记忆（Working Memory）**：单次长任务跨多轮沉淀的结构化状态——如当前任务计划、活跃约束账本、已验证事实和失败避坑记录，存在状态库（SQLite/PG/Redis），解决“上下文压缩后不丢任务目标”；
- **长期记忆（Long-term Memory）**：**跨会话持久复用**的信息，按认知类型再细分为三类：**语义记忆**（用户画像/偏好/稳定事实，如“偏好 Java 21 + 简洁中文回复”）、**情景记忆**（重要历史事件摘要与时间戳，如“3 月迁移过支付网关”）、**程序性记忆**（沉淀下来的 SOP、排障经验或 Skill）。

第二，**长期记忆的写入（异步提取 + 严格准入）**：
记忆提取**必须异步执行**（回合结束或会话空闲后走消息队列由小模型处理，绝不阻塞主对话延迟）。最容易踩的坑是把临时垃圾话（如“今天好累”“把这行改成红色”）全写进长期库污染未来所有会话，因此必须设**准入筛选闸门**：只准入“跨会话可复用、高置信度、有明确来源证据（`src_turn_id`）”的事实，过滤一次性任务过程噪音，且写入前必须先检索已有相似记忆，执行 **`ADD / UPDATE / NOOP / INVALIDATE`** 四元决策，防重复与冲突。

第三，**存储架构与检索重排**：
单一向量库绝对不够（向量检索对精确专有名词、时间范围、否定词和结构化属性极弱），生产级通常采用**三元混合存储**：关系型 DB（PostgreSQL/MySQL）存权威事实元数据、作用域、版本与有效期；向量索引（pgvector/Milvus）存语义向量；倒排/BM25 索引存精确关键词（复杂场景可补轻量实体关系图）。
检索时先按 `tenant_id + user_id + scope` 硬过滤并剔除已失效记录，再走 **BM25 + 向量双路召回**，最后用 **综合重排公式**（语义相关性 + 时间衰减 Recency + 重要性/访问频次 Importance + 置信度）取 Top-K，按固定预算注入上下文，绝不破坏前面的静态缓存前缀。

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

---

## G-MEM-02. 长期记忆发生冲突、过时（如“我离职了，旧的公司附近餐厅偏好失效”）或删除时，如何实现隐含语义召回、遗忘与多存储级联清理？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`11` 篇（小米, 快手, 理想汽车, 百度, 科大讯飞, 蚂蚁集团, 通义千问（阿里）, 阿里巴巴）
- **Keeper 源码定位**：`keeper/memory_engine/consolidate/consolidator.py`、`keeper/orchestrator/store.py`（状态：`演进方向`）

### 1～2 分钟面试口播

> 这道题直击长期记忆最难的三个深水区：**“隐含前提失效怎么召回”“记忆怎么自然遗忘与冲突消解”“用户删除后如何把主库、向量库、摘要和缓存彻底清理干净”**。

第一，先解百度那道经典难题：**用户以前存过“喜欢在公司附近某餐厅吃饭”，今天说“我离职了”，纯向量检索是搜不出来的**，因为“离职”和“餐厅”在向量空间离得很远。工程上靠**三层联合机制**召回隐含关联记忆：
- **写入期显式抽取“依赖前提 / 实体标签”**：存这条餐厅偏好时，不仅存文本，还由提取模型打上结构化实体/依赖前提，例如 `depends_on: [entity:current_company, location:company_area]`；
- **事件触发反向扩散查询（Impact Query Expansion）**：当识别到“离职/搬家/结婚/换技术栈”这类**高影响人生/状态变更事件**时，小模型自动生成受影响维度查询列表（如“原公司相关、通勤路线、公司附近地点/餐饮、同事关系”），并用 `entity_tags` 精确反查 + 扩展向量检索拉出全部关联旧记忆；
- **双时间轴（Bi-temporal）软失效而非物理抹除**：确认冲突后把旧餐厅偏好标记为 `status=SUPERSEDED, valid_to=now, superseded_by=离职事件ID`，保留历史审计痕迹但在线召回硬过滤 `status=ACTIVE`，彻底不再推荐。

第二，**记忆的遗忘与定期 Review 机制**：不是机械按 30 天全删，而是**分层衰减 + 定期整理（Memory Consolidation / Review）**：
- 模拟艾宾浩斯遗忘曲线，用 `decay_score = importance * exp(-λ * 未访问天数) + access_boost` 排序，长期未命中且低重要性的弱偏好自动降权归档到冷表；核心身份事实（如过敏史、姓名）标记 `pin_no_decay=true` 豁免衰减；
- 在会话空闲或每日低峰跑异步 Memory Review，对同类分片做合并、冲突裁决和过期清理。

第三，**删除后的多存储级联清理（防“幽灵记忆复活”）**：
如果只删了数据库主表，向量库、衍生摘要和 Prompt/Redis 缓存里还留着，第二天记忆又会“诈尸”。必须坚持**“主表为唯一真相源（SSOT）+ 事件驱动 Outbox 级联清理 + 摘要溯源重建”**：
- 事务内将主库记忆标为 `DELETED` 并写入 `memory_tombstone`（墓碑表）和 `outbox_events`；
- 同步立即令该用户的 Redis 记忆缓存失效（版本号递增），在线检索层加一道**墓碑过滤拦截**确保毫秒级不可见；
- 异步消费者消费 Outbox 事件，幂等删除向量库对应 `memory_id`、删除 BM25 索引，并顺着 `derived_from_memory_ids` 血缘关系找到引用过该记忆的**滚动摘要/画像文件**触发增量重算（绝不留残影）。

### 一、考察点

1. **突破纯向量盲区的架构力**：面对“离职 vs 公司附近餐厅”这种**隐含前提失效（Implicit Premise Invalidation）**难题，能否设计出“实体/前提依赖标签 + 状态变更事件扩散查询”的系统解法，而不是泛泛地说“用大模型全表扫一遍”。
2. **双时间与遗忘动力学设计**：是否懂用 `valid_from / valid_to`、衰减函数和定期 Consolidation 平衡“记住重要事”与“忘掉陈年旧账”。
3. **分布式数据一致性与隐私合规（Right to be Forgotten）**：能否像资深后端一样，用 **SSOT + Outbox 事务表 + 墓碑过滤 + 派生摘要血缘重建** 彻底解决多存储同步删除与幽灵数据复活问题。

---

### 二、核心概念与设计动机

记忆系统上线前三个月大家都在卷“怎么记得多”，上线三个月后 90% 的客诉全部来自**“记错、过时还忘不掉”**：

1. **显式冲突容易、隐式关联极难**：
   - 显式冲突：“我喜欢吃辣” → “我现在不吃辣了”，向量检索能直接捞出旧记忆覆写；
   - **隐式关联**：“我在 A 公司上班，喜欢吃公司楼下的拉面” → 半年后说“我跳槽去 B 公司了”。用户根本没提“拉面”两个字，传统 RAG 召回率为 0，下次问“中午吃什么”依然推荐早已离开的 A 公司楼下拉面。
2. **派生副本引发“记忆诈尸”**：
   - 一条记忆被写入后，往往会衍生出 4 份副本：① 关系库主记录、② 向量库 Embedding、③ 预先合并进 `USER_PROFILE.md` 或历史对话摘要里的文本、④ Redis 热缓存。用户点击“忘掉这件事”或受 GDPR/隐私合规要求删除时，漏清任意一处都会导致严重隐私与体验事故。

---

### 三、底层实现原理

下面的架构图完整展示 **隐含前提失效召回（左）** 与 **多存储事务 Outbox 级联清理（右）** 两条核心链路：

```mermaid
flowchart TB
    subgraph Implicit["1. 隐含语义冲突与过时召回 (例: 离职 -> 旧餐厅失效)"]
        Evt["新输入: '我从 A 公司离职了'"] --> Detect{"高影响状态变更识别\n(换工作/搬家/角色变动)"}
        Detect -- "命中" --> Dual["双路反向召回"]
        Dual --> D1["路径 A: 实体/前提依赖反查\nWHERE entity_tags && {'company:A', 'loc:A_office'}"]
        Dual --> D2["路径 B: 影响域扩展检索\nLLM生成扩展Query: 原公司周边餐饮/通勤/同事"]
        D1 & D2 --> Judge["冲突裁决器 (LLM + 规则)"]
        Judge --> BiTemp["双时间轴失效: status=SUPERSEDED, valid_to=now"]
    end

    subgraph Cascade["2. 删除与失效的多存储级联清理 (杜绝幽灵记忆)"]
        Del["用户删除 / 冲突失效 memory_id=M9"] --> TX["本地 ACID 事务\n1. 主表标 DELETED\n2. 写 Tombstone 墓碑\n3. 写 Outbox 删除事件"]
        TX --> Sync["同步立即生效 (< 10ms)\n递增 user_mem_ver 失效 Redis 缓存\n在线读路径查 Tombstone 实时屏蔽"]
        TX --> Async["异步 Outbox Relay (至少一次 + 幂等)"]
        Async --> C1["删 Vector DB (by memory_id)"]
        Async --> C2["删 BM25 / ES 索引"]
        Async --> C3["按血缘表定位派生摘要/画像 -> 触发增量重算"]
    end

    BiTemp --> TX
```

核心机制详解：
1. **前提依赖建模（Premise Dependency Tagging）**：
   - 在写入长期记忆的异步提取 Prompt 中，强制要求标注 `assumptions / entity_tags`（例如把“喜欢公司附近老王牛肉面”结构化为 `{content: "...", entity_tags: ["workplace:current", "category:dining", "loc:company_nearby"]}`）。
   - 当用户触发状态跃迁（离职、搬家、换项目）时，无需昂贵的全量扫描，直接通过倒排索引 $O(1)$ 拉出所有挂载了 `workplace:current` 或旧公司实体的记忆，送给轻量判别器批量裁决失效或降级为“待确认”。
2. **分层遗忘机制（Decay + Archival + Explicit Forget）**：
   - **被动衰减**：定期计算活跃度分值 $S = w_{\text{imp}} \cdot \text{importance} + w_{\text{rec}} \cdot e^{-\lambda \Delta t} \cdot \ln(1 + \text{hits})$，低于阈值的记忆从热索引降级到冷归档（不删审计记录，但退出在线召回）；
   - **主动失效**：冲突覆盖（`SUPERSEDED`）或过期 TTL 到达（如“下周三要出差”自带 `expire_at`，到期自动失效）；
   - **显式遗忘**：用户指令“忘掉我刚才说的病史”或 UI 按钮删除，走硬删除 + 级联清理。
3. **Memory Review 改哪份文件的定位策略**（回应蚂蚁一面追问）：
   - 对文件化记忆（如 `USER.md` / `MEMORY.md` / 分主题 Markdown 文件，类似 Keeper 的 `update_section`），维护一份轻量 **Section Index Catalog（文件/章节摘要清单 + 关联实体列表）**；Review 时先按实体与章节标题定位到 1~2 个候选文件/章节，再做局部 diff 更新，并加文件锁或版本号防并发覆盖。

---

### 四、具体业务实例推演

完整推演 **百度经典例题：“我喜欢在公司附近某家餐厅吃饭” → 三个月后“我离职了”**：

1. **T0（3 个月前入库）**：
   - 提取记录 `M_102`：
     - `content`: `"用户喜欢在公司附近的老李面馆吃午饭"`
     - `entity_tags`: `["employer:company_x", "geo:workplace_nearby", "pref:dining"]`
     - `status`: `ACTIVE`, `valid_from`: `2026-01-10`, `valid_to`: `NULL`
2. **T1（3 个月后用户说“我上周从 X 公司离职了”）**：
   - 异步写入管线识别到 `StateTransitionEvent(type="JOB_CHANGE", invalidated_entities=["employer:company_x", "geo:workplace_nearby"])`；
   - **精确反查**命中 `M_102`（老李面馆）、`M_088`（通勤坐 10 号线）、`M_115`（同事张工负责支付网关）；
   - **小模型批处理裁决**：
     - `M_102`（公司附近餐饮）与 `M_088`（原通勤路线）依赖前提已崩塌 → `status = SUPERSEDED, valid_to = 2026-04-10, reason = "已从 X 公司离职"`；
     - `M_115`（原同事张工信息）改为历史情景事实 `“前东家 X 公司同事张工曾负责支付网关”`；
3. **T2（后续新对话与删除清理）**：
   - 用户问“中午吃什么”，在线检索过滤 `status = ACTIVE`，`M_102` 不再被召回；
   - 如果用户进一步在设置里彻底删除 `M_102`，主库写墓碑 + Outbox，同步令 Redis 失效、异步清理 pgvector 向量并重算引用过 `M_102` 的“饮食偏好摘要卡片”，保证零残留。

---

### 五、方案对比与设计取舍

| 隐含失效召回方案 | 召回完整度 | Token/计算成本 | 延迟 | 适用规模 |
| :--- | :--- | :--- | :--- | :--- |
| **纯向量 Top-K 对比** | 极低（跨语义鸿沟搜不到） | 低 | 低 | 仅能处理显式冲突（“喜欢吃辣 vs 不吃辣”） |
| **全量记忆丢给大模型扫一遍** | 极高 | 极高（记忆超 200 条即爆炸） | 高 | 仅适合极小型个人记忆（< 100 条） |
| **实体/前提标签 + 状态变更扩展召回（推荐）** | 高（结构化精确 + 语义兜底） | 低（按需定向捞取 10~30 条） | 中低（异步执行） | 中大型生产级长期记忆系统 |
| **完整知识图谱（Graphiti / Neo4j 双时间图）** | 极高（多跳关联天然可达） | 运维与建模成本高 | 中 | 高客单 B 端 / 强多跳关系推理场景 |

---

### 六、工程实现

下面用 Java 展示 **删除/失效的 Outbox 事务级联清理 + 摘要血缘重建** 的核心代码：

```java
@Transactional
public void deleteMemoryWithCascade(String tenantId, String userId, String memoryId, String reason) {
    // 1. 主表(SSOT)软删 + 写墓碑，保证在线读路径毫秒级屏蔽
    int updated = memoryRepo.markDeleted(tenantId, userId, memoryId, reason, Instant.now());
    if (updated == 0) return;
    tombstoneRepo.upsert(tenantId, userId, memoryId);

    // 2. 查出血缘表：哪些派生摘要/画像引用过这条记忆
    List<String> affectedSummaryIds = lineageRepo.findSummariesReferencing(memoryId);

    // 3. 写 Outbox 事件（与主表同事务原子提交，绝不丢清理消息）
    outboxRepo.insert(OutboxEvent.of(
        "MEMORY_DELETED",
        Map.of("tenantId", tenantId, "userId", userId,
               "memoryId", memoryId, "affectedSummaryIds", affectedSummaryIds)
    ));

    // 4. 事务提交后立刻递增缓存版本号，使旧 Redis 缓存与热摘要瞬间失效
    TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
        @Override public void afterCommit() {
            redisTemplate.opsForValue().increment("mem:ver:" + tenantId + ":" + userId);
        }
    });
}

// 异步消费者（幂等执行多存储清理 + 摘要重算）
public void handleMemoryDeletedEvent(MemoryDeletedEvent evt) {
    vectorStore.deleteByMemoryId(evt.memoryId());   // 幂等删除向量索引
    bm25Store.deleteByMemoryId(evt.memoryId());     // 幂等删除全文索引
    for (String summaryId : evt.affectedSummaryIds()) {
        // 拉取该摘要剩余的 ACTIVE 源记忆重新生成摘要，彻底清除被删事实的文字残影
        List<MemoryItem> remaining = memoryRepo.findActiveBySummaryId(summaryId);
        summaryService.rebuildSummaryAtomically(summaryId, remaining);
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：直接物理 `DELETE` 旧冲突记忆，丢掉时间线上下文**
   - **问题**：用户问“我去年在 X 公司时常去哪吃饭”时，物理删除会导致彻底失忆；且无法审计为什么一条偏好突然消失。
   - **正确做法**：**冲突过时用双时间软失效（`SUPERSEDED + valid_to`），用户隐私合规删除才做物理擦除 + 级联重建**。
2. **避坑二：异步删向量库失败就静默不管**
   - **后果**：向量库里残留脏向量，尽管主库已删，如果读路径直接拿向量库 payload 拼上下文，就会发生“幽灵记忆复活”。
   - **正确做法**：① 读路径强制回主库校验 `status=ACTIVE`（或查 Tombstone）；② 写路径必须走 Outbox 重试 + 每日对账巡检脚本扫描孤儿向量。
3. **避坑三：忘记清理派生摘要（Derived Summary）**
   - **真相**：就算删了主表和向量库，如果该条记忆早已被揉进 `USER_PROFILE_SUMMARY` 文本里，模型每次开场还是会读到它。**必须维护 `summary_id <-> source_memory_id` 的血缘映射**。

---

### 八、连续追问与延伸

1. **追问 1**：多租户、多代码仓库或 Git 分支切换时，如何做好 Memory 作用域隔离和并发写入防覆盖？怎么用消融实验证明记忆真的有效？（→ 详见 `G-MEM-03`）
2. **追问 2**：多 Agent 协作时，如果一个子 Agent 产生幻觉把错误结论写进了公共记忆库，怎么防止污染扩散？（→ 详见 `G-MAG-02`）
3. **追问 3**：如何从头构建包含隔离、提取、冲突消解和评测的完整企业级 Memory 系统设计？（→ 详见 `SD-01`）

---

## G-MEM-03. 多租户/多仓库场景下 Memory 如何做作用域隔离与并发写入防覆盖？如何通过消融实验证明记忆模块真正有效？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`2` 篇（联想, 蚂蚁集团）
- **Keeper 源码定位**：`keeper/memory_engine/consolidate/consolidator.py`、`keeper/orchestrator/store.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这道题考两个决定记忆系统能不能进大厂生产的硬核问题：**第一是“怎么隔离和防并发写坏”，第二是“怎么拿硬数据证明记忆不是负优化”**。

先讲**多级作用域隔离与防串扰**。我把 Memory 设计成**四层嵌套命名空间（Namespace Hierarchy）**：
`L1 租户/团队级（Tenant）` → `L2 用户级（User，如语言偏好）` → `L3 仓库/项目级（Repo，如技术栈、构建命令、代码规范）` → `L4 分支/工单级（Branch / Ticket，如本次重构临时约定）`。
防串扰靠三条硬规则：
1. **硬前置过滤（Hard Pre-filter）**：检索向量库和主库时，绝不能先搜 Top-K 再过滤，必须在查询条件里强制绑定 `tenant_id = ? AND scope_key IN (允许的层级集合)`；切换仓库时把 `repo_A` 从上下文作用域剔除，物理上不可能召回 `repo_A` 的记忆；
2. **分支与 Commit 绑定**：像 Coding Agent 切到新分支后，分支级记忆绑定 `repo_id + branch_name`（合并后可按需晋升到 `repo` 级或自动归档）；
3. **低层覆盖高层（Shadowing）**：注入时按 `Branch > Repo > User > Tenant` 明确标明优先级，例如“仓库级要求用 JDK 11”自动覆盖“用户全局偏好用 JDK 21”。

再讲**并发写入防覆盖**（比如同一用户开了两个窗口或两个子 Agent 同时触发异步记忆整合）：
- **存储层**：单机文件存储用进程/文件互斥锁（像 Keeper `MemoryStore.locked()` 使用线程锁 + `fcntl` 文件锁）；分布式数据库用 **按 `(tenant_id, scope_key)` 分区的 CAS 乐观锁（`version = version + 1`）** 或 **Redis 分布式锁 + 单分区顺序消费队列**，冲突时重新加载最新快照再做 Merge，严禁“读-改-全量覆写”导致丢更新（Lost Update）；
- **结构层**：把整块大记忆拆成**原子事实行**（行级更新互不打架），避免多人/多任务抢写同一个大 JSON。

最后讲**如何用消融实验证明记忆模块真正有效**。很多团队做完记忆只看“能不能搜出来”，但现实中**乱塞记忆反而常导致任务成功率下降（噪声污染）**——这也是为什么我在 Keeper 里测完发现通用短任务开启默认长期记忆没带来净收益时，坦诚设为默认关闭。要科学证明有效，必须做**控制变量消融实验（Ablation Study）**：
- 构造至少三类跨会话基准集：**偏好遵循集**（历史提过的风格/禁忌）、**跨会话多跳推理集**（依赖历史状态变更，如 LoCoMo / LongMemEval 思路）、**抗干扰负样本集**（切换仓库/不相关历史，测误召回伤害）；
- 固定同一模型、同一随机种子与 Prompt，对比 **No-Memory（无记忆） vs Raw-RAG（裸切块向量） vs Full-Memory（准入+冲突消解+作用域隔离）**，看四个核心指标：**任务完成率/偏好遵循率、用户重复纠错轮次、误召回导致的幻觉率（负向代价）、以及端到端 Token/延迟开销**，同时做多轮采样统计显著性检验（排除随机波动）。

### 一、考察点

1. **多租户与代码仓库隔离严谨度**：是否具备企业级数据安全意识（`tenant_id` 强前置隔离防止跨租户泄露），并针对 Coding Agent 场景讲清“切仓库/切分支后如何防召回脏记忆”。
2. **后端并发控制硬功底**：遇到两个会话或两个 SubAgent 同时整合修改同一用户记忆时，能否给出 **行级原子化 + 乐观锁 CAS / 分区串行队列** 的标准后端方案。
3. **科学实验与诚实工程思维**：能否设计出包含**正样本 + 负样本（抗干扰）+ 统计显著性**的消融实验，并意识到“记忆也可能是负优化”。

---

### 二、核心概念与设计动机

在多租户企业平台和 Coding Agent 场景中，Memory 系统面临三大真实工程风险：

1. **跨租户/跨项目泄露与串扰**：
   - 安全层面：一旦向量检索未做前置租户过滤，A 客户的私有记忆可能泄露给 B 客户，属于 P0 安全事故；
   - 体验层面：开发者刚在 Python 仓库写完 `pytest`，切到 Java 仓库时 Agent 却把“运行 pytest、遵循 PEP8”的记忆召回出来，严重干扰编码。
2. **并发写覆盖（Lost Update）**：
   - 用户同时在飞书和 IDE 两个窗口对话，或者 Multi-Agent 两个 Worker 几乎同时结束触发 `after_turn` 记忆更新。若采用“读整份 `MEMORY.md` → LLM 合并 → 写回”，后完成的写入会直接把前一个写入的记忆静默抹掉。
3. **“自嗨式”记忆设计**：
   - 缺乏严格消融实验验证，仅凭 2 个手工 Demo 就觉得记忆有效；上线后其实因为误召回噪声、Token 增加和缓存失效，整体任务成功率不升反降。

---

### 三、底层实现原理

下面的架构图展示了 **四级命名空间作用域隔离 + 并发写入防覆盖管线 + 消融评测矩阵**：

```mermaid
flowchart TB
    subgraph Scope["1. 四级作用域层次与查询前置隔离"]
        S1["L1 Tenant/Org (企业合规/共享规范)"] --> S2["L2 User (个人通用偏好)"]
        S2 --> S3["L3 Repo/Project (代码库技术栈/构建规范)"]
        S3 --> S4["L4 Branch/Ticket (当前分支/工单临时约定)"]
        Query["请求上下文: tenant=T1, user=U9, repo=R2, branch=feat-pay"] --> PreFilter["强制 Pre-Filter 集合\n{T1:org, T1:U9, T1:R2, T1:R2:feat-pay}\n(物理屏蔽 R1 及其他分支)"]
    end

    subgraph Concurrency["2. 并发写入防覆盖 (防 Lost Update)"]
        W1["并发会话 A / Worker 1"] --> MQ["按 hash(tenant_id + scope_key) 分区路由"]
        W2["并发会话 B / Worker 2"] --> MQ
        MQ --> Consumer["同分区单消费者串行整合\n+ DB 乐观锁 version CAS 兜底"]
        Consumer --> RowDB["原子行级存储 (每条事实独立 Row, 避免整文件覆写)"]
    end

    subgraph Eval["3. 三维消融实验矩阵 (证真 + 防负优化)"]
        E1["Baseline: 无 Memory"]
        E2["对照 A: 原始历史向量 RAG"]
        E3["对照 B: 完整 Memory (准入+冲突+隔离)"]
        E1 & E2 & E3 --> Metrics["核心指标:\n1. 跨会话任务/偏好遵循率 ↑\n2. 用户重复提醒轮次 ↓\n3. 跨仓库误召回翻车率 ↓\n4. 净 Token & 延迟开销"]
    end
```

核心工程细节点：
1. **为什么向量检索必须做 Pre-filtering（前置过滤）而不是 Post-filtering（后置过滤）**？
   - 如果先全库搜 Top-20 再按 `repo_id` 过滤，可能 Top-20 全是另一个大仓库的记忆，过滤完直接剩 0 条（召回塌陷），且存在越权风险；
   - 必须在向量索引内部用**分区（Partition / Collection per Tenant）+ 带标量索引的 Filtered ANN（如 pgvector/Milvus/Qdrant 的 pre-filter）**，确保物理隔离与召回率双达标。
2. **分支切换的生命周期治理**：
   - 分支级记忆标记 `scope_key = repo:{id}:branch:{name}`；
   - 切分支时上下文只绑定当前分支，旧分支记忆立即静默不可见；
   - 当 PR 合并到主干时，触发钩子把分支内可复用的架构决策晋升（Promote）为 `repo:{id}` 级记忆，其余临时调试上下文随分支归档清理。

---

### 四、具体业务实例推演

以 **“蚂蚁/联想面试追问：如何设计一场让人信服的 Memory 消融实验？”** 为例，给出一套可直接落地的实验设计方案：

1. **数据集构建（共 120 组多会话轨迹，分 4 个子集，每组跑 3 次取均值 + 置信区间）**：
   - **子集 1（稳定偏好遵循，30 组）**：第 1 次会话声明 3 条编码/格式偏好，第 2~4 次新会话不重提，测偏好遵循率；
   - **子集 2（冲突与更新，30 组）**：第 2 次会话推翻第 1 次会话的框架选型或工作地点，第 3 次会话测是否严格按最新值执行（检出“旧记忆复活”）；
   - **子集 3（跨仓库抗干扰负样本，30 组）**：在 `repo_python` 写入大量规范后切到 `repo_java` 提需求，测是否发生跨仓误召回导致代码报错；
   - **子集 4（无记忆依赖普通任务，30 组）**：测开启记忆后是否因为额外上下文噪声导致原有任务成功率下降（**负向回归守门**）。
2. **实验组对照**：
   - `G0`：无长期记忆（仅当前会话）；
   - `G1`：全量历史直接切块塞向量库（朴素 RAG 记忆）；
   - `G2`：仅准入筛选，无冲突更新与作用域隔离；
   - `G3`：完整方案（准入筛选 + 冲突更新 + 四级作用域隔离）。
3. **典型结论解读（讲出工程洞察）**：
   - 若 `G3` 在子集 1/2 显著领先 `G0`（例如遵循率 +35%、用户重复纠正次数下降 60%），在子集 3 误召回率接近 0%（远优于 `G1/G2`），且在子集 4 回归跌幅 < 1%、新增成本可控，才能宣布记忆模块**真正有效且可全量上线**；反之若子集 4 出现明显掉点，就必须像 Keeper 一样收紧注入阈值或改为按场景按需开启。

---

### 五、方案对比与设计取舍

| 并发写防覆盖方案 | 实现复杂度 | 吞吐性能 | 防丢更新保障 | 适用环境 |
| :--- | :--- | :--- | :--- | :--- |
| **进程内锁 + `fcntl` 文件锁** | 低 | 单机足够 | 单机强保障（如 Keeper 本地模式） | 单机 CLI / 本地 Coding Agent |
| **DB 乐观锁（`version` CAS）+ 重试** | 中 | 高（无锁阻塞） | 强（冲突时重读再 Merge） | 读多写少、中低冲突云端服务 |
| **按 `(tenant, scope)` 分区 MQ 串行消费** | 中高 | 极高（不同用户全并行，同作用域严格串行） | 极强（天然顺序化，省去反复 CAS 重试与重复调 LLM） | **高并发多租户云端 Agent 平台（推荐）** |
| **整表悲观行锁（`SELECT FOR UPDATE`）** | 低 | 低（LLM 提取耗时 1~2s 会把 DB 连接池打满） | 强，但极易拖垮数据库 | **绝对反模式！严禁在事务内持锁调 LLM** |

---

### 六、工程实现

下面用 Java 展示 **作用域安全解析 + 绝不持 DB 锁调 LLM 的乐观锁 CAS 写入** 核心实现：

```java
public class ScopedMemoryWriter {
    private final MemoryRepository repo;
    private final ConflictResolverLlm resolver;

    // 1. 构造强隔离作用域链（优先级从高到低：Branch > Repo > User > Tenant）
    public List<String> buildAllowedScopes(RequestContext ctx) {
        List<String> scopes = new ArrayList<>();
        if (ctx.branch() != null) scopes.add("repo:" + ctx.repoId() + ":branch:" + ctx.branch());
        if (ctx.repoId() != null) scopes.add("repo:" + ctx.repoId());
        scopes.add("user:" + ctx.userId());
        scopes.add("tenant:" + ctx.tenantId());
        return scopes;
    }

    // 2. 并发安全合并：事务外调 LLM 决策，事务内按 version 做 CAS 原子提交
    public void upsertWithOptimisticLock(String tenantId, String scopeKey, CandidateMemory cand) {
        for (int attempt = 0; attempt < 3; attempt++) {
            // 步骤 A：无锁读取候选冲突记录（携带当前 version）
            List<MemoryRow> existing = repo.findSimilarActive(tenantId, scopeKey, cand.embedding(), 5);

            // 步骤 B：在数据库事务之外调用小模型裁决 ADD / UPDATE / NOOP，绝不长时间占 DB 连接
            MergeDecision decision = resolver.decide(cand, existing);
            if (decision.isNoop()) return;

            // 步骤 C：短事务内执行 CAS 更新（WHERE memory_id = ? AND version = ?）
            try {
                if (decision.isAdd()) {
                    repo.insertNew(tenantId, scopeKey, decision.newRow());
                    return;
                }
                int rows = repo.updateWithVersionCas(
                    decision.targetMemoryId(), decision.expectedVersion(), decision.updatedContent()
                );
                if (rows == 1) return; // CAS 成功
                // rows == 0 说明并发被其他任务改过，退避后重读最新快照重新 Merge
            } catch (DuplicateKeyException ignored) {
                // 幂等冲突，进入下轮重读
            }
        }
        throw new ConcurrentMemoryConflictException("记忆并发更新重试超限，已转入死信队列稍后补偿");
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：在数据库事务里拿着 `SELECT ... FOR UPDATE` 行锁去调大模型做记忆合并**
   - **后果**：一次 LLM 调用耗时 1~3 秒，并发一上来瞬间耗尽数据库连接池并引发雪崩超时。
   - **正确做法**：**“读快照（无锁）→ 事务外调 LLM → 短事务 CAS 提交（冲突重试）”**，或者通过 MQ 按 `scope_key` 哈希分区在应用层串行化。
2. **避坑二：消融实验只测“记住了的 Positive Case”，不测“切项目/无关问题的 Negative Case”**
   - **真相**：记忆系统最大的隐藏成本不是“没召回”，而是“误召回（False Positive）把原本能做对的题带偏了”。消融评测必须包含抗干扰负样本。
3. **避坑三：向量库分片只按 `user_id` 没带 `tenant_id`**
   - **后果**：B 端 SaaS 里同一个自然人可能跨多个企业租户，没按 `tenant_id` 强隔离会导致企业间数据越权。

---

### 八、连续追问与延伸

1. **追问 1**：既然讲到了消融实验和统计显著性，如何构建一套完整的 Agent Benchmark、解决 LLM-as-a-Judge 同源偏误？（→ 详见 `G-EVL-01`、`SD-10`）
2. **追问 2**：在多 Agent 并发修改代码或共享记忆时，除了记忆锁，文件工作区和外部资源争抢怎么隔离？（→ 详见 `G-MAG-02`、`K-07`）
3. **追问 3**：把记忆系统和企业级多租户高并发 Java 后端结合时，缓存、队列和权限体系怎么统一设计？（→ 详见 `SD-01`、`SD-09`）

---
