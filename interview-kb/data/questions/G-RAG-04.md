---
id: G-RAG-04
legacy_qid: null
title: GraphRAG 与知识图谱 / Ontology 建模如何与普通向量 RAG 协同？如何权衡成本与版本冲突？
tier1: general
project_id: null
module: 08-rag
subtopic: GraphRAG 与 Ontology 领域建模
qtype: 技术对比题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-047
  company: 字节跳动（剪映 CapCut）
  role: AI Agent开发（实习）
  round: 二面
  original_phrasing: DAG 工作流知识图谱背景与实现思路？是供人检索还是供给大模型生成新 DAG 工作流？
- note_id: XHS-060
  company: 阿里云
  role: AI应用研发
  round: 二面
  original_phrasing: 是否了解知识图谱中的 Ontology？
- note_id: XHS-068
  company: 通义千问（阿里）
  role: Agent开发（社招P7）
  round: 一面
  original_phrasing: 为什么选择 Neo4j 来实现这套方案？
chains: []
keeper_status: 未实现
keeper_refs: []
quanjie_ref: ''
tags:
- GraphRAG
- 知识图谱
- Ontology
- Neo4j
- RAG选型
oral_script: >-
  普通向量 RAG 擅长“语义相似的局部片段召回”，但一旦遇到跨文档多跳关系、全局总结（比如“总结近半年影响支付链路的全部配置变更”）或者工作流节点依赖，单纯 Top-K 切片就会漏掉关键路径。
  GraphRAG 通过在离线阶段用 Ontology（本体）定义实体类型、关系和属性约束，让大模型辅助抽取草稿并经人工/规则校验消歧后写入图库（如 Neo4j），在线查询时按意图做路由器分流：事实点查走 BM25+向量混合检索，多跳依赖/全局归纳走图遍历或社区摘要，最后通过 RRF 融合并按文档版本号和生效时间硬过滤掉旧版冲突规范。
  但 GraphRAG 建图 Token 成本高、实体消歧难、维护复杂，所以绝不该每个 Query 都盲目走图——工程上一定要按问题类型动态路由，并用离线召回率和延迟成本做 ROI 评估。
---

### 一、考察点

1. **边界判断能力**：能否说清 GraphRAG 真正比向量 RAG 强的场景（多跳关联、依赖推理、全局摘要），而不是盲目堆新技术。
2. **Ontology（本体）与抽取治理**：如何控制 LLM 抽图谱产生的实体冗余、同义词分裂与关系幻觉。
3. **成本与时效取舍**：建图成本高、文档日更且新旧版本冲突时，如何增量维护并过滤过期节点。

---

### 二、核心架构与混合路由流程

```mermaid
flowchart LR
    Q["用户 Query"] --> R["意图路由器\n(规则/轻量模型)"]
    R -->|"单跳事实 / 精确条款"| V["混合向量链路\nBM25 + Dense"]
    R -->|"多跳关系 / 依赖 / 全局归纳"| G["GraphRAG 链路\nNeo4j 子图遍历 / 社区摘要"]
    V --> F["RRF 融合 + 版本/TTL 硬过滤\n(剔除 deprecated 旧规范)"]
    G --> F
    F --> RR["Rerank + 带出处注入 LLM"]
```

---

### 三、普通 RAG vs GraphRAG vs 混合路由对比

| 维度 | 普通向量 RAG | GraphRAG（图谱 + 社区摘要） | 混合路由（推荐） |
| :--- | :--- | :--- | :--- |
| **擅长问题** | 局部事实检索、FAQ | 多跳关系、影响面分析、全局归纳 | 兼顾两类 |
| **建库成本** | 低（切块 + Embedding） | 高（LLM 抽实体/关系 + 消歧 + 社区聚类） | 中（仅核心域建图） |
| **增量更新** | 简单（按文档 ID 增删） | 较难（需处理孤儿节点、关系失效与版本链） | 核心实体强维护 |
| **在线延迟** | 低（20–100ms） | 中高（图查询 + 子图裁剪/摘要） | 按路由按需付出 |
| **典型误召风险** | 缺少跨段关系 | 配套节点（如 B 伴随 A）误塞进工作流 | 用关系白名单约束 |

---

### 四、Ontology 建模与实体消歧落地要点

- **先定 Ontology Schema，再让 LLM 抽草稿**：明确规定允许的实体标签（`Service`、`ConfigKey`、`WorkflowNode`、`Policy`）和关系边（`DEPENDS_ON`、`SUPERSEDES`、`REQUIRES`），严禁模型自由发明关系名。
- **语义消歧三步走**：规范化归一化（大小写/别名词典） → 向量相似度候选召回（`cos > 0.88`） → 轻量模型/人工复核合并，避免“支付宝”与“Alipay”分裂成两个孤点。
- **新旧版本冲突治理**：图边与文档块均附带 `version`、`effective_from`、`status (active|deprecated)`，检索阶段做**前置属性过滤**，并用 `SUPERSEDES` 边显式追踪替代关系。
- **诚实工程边界**：Keeper 面向代码仓库检索，代码结构实时变化且需精确符号定位，因此采用 **Agentic Search**（目录浏览 + 正则/关键词现查），**未**构建 Neo4j/GraphRAG。

---

### 五、高频追问与延伸

1. **追问**：*“只需要 A 节点，图谱却经常顺带拉出强相关的 B 节点，误塞进生成的工作流怎么办？”*
   - **应对**：图谱检索只提供“候选拓扑与证据”，不直接决定最终执行节点；给关系边区分 `REQUIRES`（硬依赖）与 `CO_OCCURS`（弱共现），并在最终组装后加一层静态 Schema/入参出参/成环校验。
2. **追问**：*“工作流/文档资产从几百涨到上万，图遍历爆炸怎么防？”*
   - **应对**：限制最大跳数（如 `max_hop <= 2`）、按边权与度数剪枝屏蔽超级节点（Super Node），并对高频子图模式做预计算缓存。
