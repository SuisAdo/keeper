---
id: G-PRM-03
legacy_qid: null
title: temperature / top_p 如何影响输出？为何 temperature=0 仍不完全确定？Prompt 灰度 A/B 与负向约束如何治理？
tier1: general
project_id: null
module: 10-prompt-llm
subtopic: 采样确定性、Prompt 灰度与负向约束
qtype: 底层原理题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-048
  company: 字节跳动（剪映）
  role: AI Agent开发（全栈组）
  round: 二面
  original_phrasing: 负向 Prompt 和“不要重复调用工具”这样的简单声明有什么区别？怎么验证它是否有效？
- note_id: XHS-051
  company: 阿里巴巴（淘天）
  role: AI应用开发
  round: 一面
  original_phrasing: 了解大模型参数 temperature、top_p 吗？temperature 设为 0 时，固定输入输出是否一定完全相同，为什么？
- note_id: XHS-055
  company: 小红书
  role: Agent开发（实习）
  round: 一面
  original_phrasing: 大模型传哪些参数，控制随机性的参数叫什么？设置的 MaxToken 数够吗，怎么缩短上下文？
- note_id: XHS-064
  company: 百度
  role: Agent开发
  round: 二面
  original_phrasing: 项目里Prompt如何管理？版本灰度、A/B实验怎么做，优质Prompt沉淀方式，防范Prompt注入的方案
- note_id: XHS-082
  company: 阶跃星辰
  role: Agent研发
  round: 未知
  original_phrasing: 如何让大模型不使用先验知识
chains: []
keeper_status: 综合
keeper_refs: []
quanjie_ref: ''
tags:
- temperature
- top_p
- Prompt灰度
- A/B实验
- 负向约束
oral_script: >-
  先说采样参数：temperature 在 Softmax 前缩放 logits，越低分布越尖锐、越保守；top_p 做核采样，只从累计概率达 P 的最小词集合里抽样，工程上通常只调其中一个（例如工具调用/JSON 抽取设 temperature=0，创意发散再适当放高）。
  但就算 temperature 设成 0，固定输入输出也不一定 100% 字节级一致，主要有四个工程原因：一是 GPU 浮点归约与矩阵乘法不满足严格结合律（批次大小、动态批处理变化会导致微小精度差，翻盘近乎平票的 top-2 token）；二是 MoE 专家路由与并行调度波动；三是推理服务多副本与硬件差异；四是 API 网关侧静默热更新或量化差异。
  至于 Prompt 治理，生产上必须把 Prompt 当代码做版本管理、灰度放量和成对 A/B 评测，并且记住：“别做 X”这类负向声明往往反而激活 X 的注意力，更有效的做法是把负向约束改写为“条件-替代动作 + 反例 few-shot + 代码层硬拦截”。
---

### 一、考察点

1. **推理底层常识**：理解 Softmax 温度缩放、核采样，以及 GPU 数值非确定性为何打破 `temp=0` 的绝对一致。
2. **Prompt 工程化成熟度**：脱离“写句严厉咒语”，建立版本化、灰度、A/B 评测与负向约束转正的体系。

---

### 二、为什么 `temperature = 0` 仍可能输出不同？

1. **GPU 浮点非结合性（核心原因）**：`(a + b) + c != a + (b + c)`；线上推理引擎做 Continuous Batching 时，每次和你拼在同一批里的并发请求数量和长度不同，Attention/Linear 归约顺序变化引起 `1e-4` 量级 logits 抖动。一旦前两名 Token 概率几乎相等，Greedy Argmax 就会翻盘，并从此自回归分叉出完全不同的后文。
2. **MoE（混合专家）容量与负载均衡**：部分 MoE 服务在高并发时发生 Token Dropping 或 Routing 边界微扰。
3. **跨节点/多硬件/量化差异**：不同 GPU 型号（如 H100 vs A100）、FP8/INT8 算子差异。
4. **服务端版本静默更新**：API 别名（如 `latest`）背后权重或 System 模板微调。

> **工程应对**：评测需用 **固定快照模型版本 + 多次重跑（`pass@k` / `pass^k`）看均值与方差**；业务一致性靠**结构化 Schema + 幂等校验 + 代码规则兜底**，不要赌 `temp=0` 永远一样。

---

### 三、负向 Prompt vs 有效约束 vs 代码硬护栏

| 约束方式 | 示例 | 效果与局限 |
| :--- | :--- | :--- |
| **空泛负向声明** | “绝对不要重复调用工具” | 容易触发“粉红大象效应”，无具体替代路径，长对话后易失效 |
| **结构化正向替代 + 反例** | “若某工具已返回相同参数且失败，禁止再次原样调用；必须先切换工具 B 或向用户澄清” | 清晰可操作，需配合 Badcase 回归验证提升率 |
| **代码层硬护栏（最可靠）** | 拦截相同 `(tool, norm_args)` 连续调用并返回引导错误/熔断 | 100% 确定生效（如 Keeper 的 Watchdog 循环检测） |

---

### 四、Prompt 版本管理与灰度 A/B 流程

```mermaid
flowchart LR
    V1["Prompt v1.2 (线上基线)"] --> REG["版本仓 Git + 变量 Schema 校验"]
    V2["Prompt v1.3 (候选改动)"] --> REG
    REG --> OFF["离线冻结集配对评测\n(至少 3 次重复跑均值+方差)"]
    OFF -->|"通过质量门控"| CAN["按租户/会话哈希 5% → 20% → 100% 灰度"]
    CAN --> MON["在线观测: 成功率 / 工具错率 / Token / 延迟"]
    MON -->|"异常退化"| RB["1 秒回滚至 v1.2"]
```

---

### 五、高频追问与延伸

1. **追问**：*“如何尽量让大模型‘不使用先验知识’，只严格根据我给的文档回答？”*
   - **应对**：① 明确边界指令 + 拒答标准（“资料未提及请固定回答‘无法确认’”）；② **反事实注入测试**（故意把文档事实改成虚构值，验证模型是否忠实复述）；③ **强制句级 Citation 引用**并用代码核验引用原文片段是否真实存在；④ 降低 `temperature` 并做后置 NLI / Judge 忠实度门控。
