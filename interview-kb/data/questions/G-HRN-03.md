---
id: G-HRN-03
legacy_qid: null
title: Agent 自进化 / 自迭代系统应该怎么分层设计？Harness 调优与后训练（SFT/RL）的边界在哪？
tier1: general
project_id: null
module: 03-harness
subtopic: Agent 自进化与分层迭代
qtype: 技术对比题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-073
  company: 阿里云
  role: Agent开发
  round: 一面/二面
  original_phrasing: Agent 自进化的原理是什么，哪些因素会影响自进化？你是从哪里了解到自进化的？
- note_id: XHS-080
  company: 腾讯
  role: Agent算法
  round: 一面
  original_phrasing: Agent 自迭代你会怎么设计，分几层
chains: []
keeper_status: 未实现
keeper_refs: []
quanjie_ref: ''
tags:
- Agent自进化
- Harness调优
- Skill迭代
- 离线回归门控
- SFT与RL边界
oral_script: >-
  工程上谈 Agent 自进化，绝不能让线上 Agent 不经审批直接改自己的提示词、代码或 Skill，否则很容易发生“越改越偏”的模型漂移甚至安全投毒。
  我一般把自迭代拆成四层，按“成本从低到高、风险从可控到高”推进：第一层是记忆与知识沉淀（低风险，写入需准入过滤和冲突消解）；第二层是 Skill 与 Prompt 迭代（从真实成功/失败轨迹离线聚类提炼候选，必须过冻结 Benchmark 回归且不掉通过率后灰度发布）；第三层是 Harness 与工具代码迭代（补确定性护栏、Schema 校验与单测）；第四层才是模型后训练（SFT 学稳定格式与领域工具调用，RL/DPO 在可验证奖励环境下优化多步长程规划）。
  同时要坦诚边界：我自己的 Keeper 项目目前只做了静态受控 Skill 按需加载与离线评测门控，还没有做线上自动提炼 Skill 自进化的闭环。
---

### 一、考察点

1. **工程克制力**：是否把“自进化”吹成魔法，能否讲清必须有**离线评测门控 + 人类审批 + 可回滚版本**。
2. **分层归因能力**：遇到 Bad Case 知道应该改哪一层（改 Prompt/Skill、改 Harness 代码、还是上 SFT/RL）。
3. **诚实边界**：明确区分自己项目“已实现”与“未来演进方向”。

---

### 二、Agent 四层自迭代飞轮

```mermaid
flowchart TB
    T["线上/离线执行轨迹\n(成功 + 失败 Badcase)"] --> C["轨迹清洗与聚类归因"]
    C --> L1["第 1 层：Memory / 知识库\n(低成本 · 实时准入过滤)"]
    C --> L2["第 2 层：Prompt / Skill 资产\n(中成本 · 离线提炼 + 候选审查)"]
    C --> L3["第 3 层：Harness / 工具代码\n(中成本 · 确定性校验与护栏补丁)"]
    C --> L4["第 4 层：模型 SFT / RL\n(高成本 · 格式/规划分布优化)"]
    L1 & L2 & L3 & L4 --> GATE["冻结 Benchmark 回归门控\n(pass^k 不降 · 成本不升 · 安全零回退)"]
    GATE -->|"通过 + 人工审批"| REL["灰度发布与版本可回滚"]
```

---

### 三、Harness 调优 vs SFT vs RL 选型边界

| 手段 | 解决什么问题 | 典型成本 | 核心风险 |
| :--- | :--- | :--- | :--- |
| **Memory / 知识更新** | 领域新事实、用户偏好变化 | 极低 | 脏数据污染、旧记忆冲突 |
| **Skill / Prompt 迭代** | 流程规范、输出口径、领域 SOP | 低 | 过拟合单条 Badcase、Prompt 越堆越长 |
| **Harness 代码调优** | 权限、重试、死循环、并发、状态一致性 | 中 | 改动需发版、不能代替模型理解力 |
| **SFT（监督微调）** | 稳定工具调用格式、特定风格、蒸馏强模型 | 高 | 泛化退化、数据标注质量依赖极高 |
| **RL（强化学习）** | 存在可靠 Verifier 的长程探索与多步规划 | 极高 | Reward Hacking（如刷无意义工具调用） |

---

### 四、影响自进化成败的 4 个核心因素

1. **反馈信号可靠性（Verifier 质量）**：没有客观单测/规则验证器，靠同源模型自评会导致“自我感觉越来越好，实际越跑越歪”。
2. **数据多样性与防过拟合**：保留 Holdout 冻结测试集，防止候选 Skill 只修好了眼前一条 Badcase 却打挂十条老用例。
3. **版本隔离与快速回滚**：任何新 Skill/Prompt 均采用不可变版本号与 A/B 灰度，指标跌破阈值自动回切。
4. **合规与安全边界**：金融、代码库、生产运维场景严禁无审核自动上线自演化脚本。

---

### 五、Keeper 诚实边界说明

- **未实现**：Keeper **不包含**从历史成功轨迹自动提炼新 Skill 并在线自进化的闭环；当前 Skill 为受控目录中的静态手册按需加载。
- **已实现前置基础**：已具备全链路 Trace 采集与 `benchmarks/keeperbench/harness.py` 冻结配置质量门控，为未来离线受控演化提供验证基座。
