---
id: G-CTX-03
tier1: general
project_id: null
module: 04-context-engineering
subtopic: 上下文压缩质量评估与 Prompt/KV Cache 权衡
qtype: 技术对比题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-006
  company: 字节跳动
  role: Agent开发
  round: 一面
  original_phrasing: "对话不断增长时如何压缩上下文？怎样判断摘要没有遗漏影响后续决策的信息？"
- note_id: XHS-016
  company: 百度
  role: Agent开发
  round: 一面
  original_phrasing: "做压缩这个动作和上下文缓存有没有关系"
- note_id: XHS-035
  company: 联想
  role: AI Agent开发
  round: 二面（技术主管面）
  original_phrasing: "记忆分层短期、中期、长期分别存在哪里？用户偏好什么时候才写入长期向量库？临时对话垃圾信息怎么避免存进去？追问：多轮对话越来越长，除了滑动窗口和摘要压缩还有别的方案吗？摘要本身会不会丢失关键信息？"
chains:
- chain-context-memory
keeper_status: 已实现
keeper_refs:
- path: keeper/context_engine/curator.py
  note: 高水位迟滞触发压缩，低水位快路径透传保缓存
- path: keeper/call_efficiency/cache.py
  note: 多厂商 Prompt Cache 前缀断点适配
- path: keeper/call_efficiency/ledger.py
  note: 精确记录缓存命中率与估算费用对比
tags:
- 压缩质量评测
- 信息保真
- Prompt Cache
- KV Cache
- 迟滞压缩
title: "如何评估上下文压缩没有遗漏影响决策的关键信息？压缩动作与 Prompt / KV Cache 失效之间如何权衡？"
oral_script: |-
  这道题连着两个极高含金量的工程深水区：**第一是“怎么证明压缩没压坏决策质量”，第二是“压缩和 Prompt/KV Cache 之间相爱相杀的成本账怎么算”**。

  先答**如何评估压缩没有遗漏关键信息**。千万不能只看 ROUGE 或让模型打个主观流畅分，因为压缩服务于“后续决策不出错”，我用**四层渐进评估法**：
  1. **确定性实体与约束核对（程序零成本校验）**：提前从原历史抽取关键事实锚点（文件路径、订单 ID、最新约束词、关键报错码、失败工具名），压缩后做确定性覆盖率校验，漏掉高优先级锚点直接触发告警或回退；
  2. **任务结果反事实对照评测（Counterfactual Eval，最硬核）**：取真实长程轨迹样本，在触发压缩的节点做 A/B 对照——A 组保留全量未压缩历史继续跑完任务，B 组喂压缩后上下文继续跑，直接对比**最终任务通过率、下一步工具选择一致率（Next-Action Agreement）和重复犯错率**；
  3. **探针问答评测（Probe QA）**：离线构造针对关键决策点的必答探针（如“用户第 3 轮禁止修改的模块是什么？”“哪两个接口刚报过 403？”），测摘要后的回答准确率；
  4. **线上无声回归监控**：线上统计压缩之后 3 轮内“用户反驳/纠正率”“重复调用同一失败工具率”以及“从归档回查原文的频率”，一旦飙升说明压缩丢了关键信息。

  再答**压缩动作与 Prompt / KV Cache 失效的权衡**。Prompt Cache 依赖**严格的前缀逐字节一致**（从 `tools` → `system` → `messages[0..k]`）：**任何一次修改、删除或重排历史消息的压缩，都会从改动点开始瞬间击穿后续全部 KV Cache**，导致下一轮重新按全价 Prefill 计费！如果每轮都做滑动窗口微调，看似每次少发 1,000 Token，实则缓存命中率跌到 0%，总费用反而暴涨 3~5 倍。
  工程上破局的方法是四条铁律：
  1. **快路径透传 + 迟滞水位（Hysteresis）批量压缩**：例如 Keeper 在历史低于 60%~75% 预算时走快路径一个字不动，100% 吃满缓存；只有真正撞到高水位时才一次性批量压缩到 35%~40%，用“1 次失效”换取接下来连续 10~20 轮的高命中；
  2. **绝不把滚动摘要插在最前面的静态前缀里**：静态 System Prompt 和固定 Tools 锁死在最前面（Breakpoint 1/2），压缩产生的滚动摘要放在静态前缀之后或作为历史折叠起点，至少保住最前面几千到上万 Token 的静态系统缓存不失效；
  3. **优先外置归档与追加式掩码**：尽量在工具输出入场前就截断定型，避免事后回头改旧消息；
  4. **用真实计费账单做算账门槛**：缓存读取通常只有原价的 10%~25%，只有当“未来多轮累计省下的输入 Token 费用 + 质量收益”明确大于“一次缓存重构成本”时，压缩才是正收益。
---

### 一、考察点

1. **决策导向的评测思维**：能否跳出传统 NLP 文本摘要指标（BLEU/ROUGE），从 **“实体保真 + 下一步动作一致性 + 最终任务通过率 + 线上反驳率”** 证明压缩没损决策质量。
2. **KV Cache 底层计费与前缀机制理解**：是否真正理解“改旧历史 = 击穿前缀缓存 = 输入变短费用反增”这一反直觉生产现象。
3. **定量权衡建模能力**：能否清晰讲出“迟滞水位批量压缩（Hysteresis）”“分层前缀布局”“缓存断点保护”等落地工程方案。

---

### 二、核心概念与设计动机

很多团队上线上下文压缩后会遇到两个令人抓狂的诡异现象：

1. **“摘要看着挺通顺，任务通过率却掉了 15%”**：LLM 写出来的摘要文字优雅，却悄悄抹掉了一个关键约束（如“不要动数据库表结构”）或一个失败工具记录，导致后续决策彻底跑偏。
2. **“开了滑动窗口压缩，Token 数降了 20%，月底 API 账单反而涨了 2 倍”**：因为滑动窗口每轮都在把最老的第 1 条消息删掉，导致整段 `messages` 前缀偏移，服务端 KV Cache 每轮 100% Miss，从原本 1 折缓存价退化成每轮 10 折全价 Prefill。

这两个问题的本质，要求工程师把上下文压缩当作一个**“信息保真度（Quality） × 缓存命中率（Cache Hit Rate） × 延迟（Latency）”的多目标最优化问题**来度量与设计。

---

### 三、底层实现原理

下图展示了 **每轮滑动微压缩（反模式）** 与 **迟滞水位批量压缩 + 静态前缀锁死（最佳实践）** 在 KV Cache 前缀命中上的本质差异：

```mermaid
flowchart TB
    subgraph Bad["反模式: 每轮滑动窗口 / 频繁改写旧摘要"]
        B1["Turn N: [Sys | M1 | M2 | M3 | M4]"] --> B2["Turn N+1: 删 M1 -> [Sys | M2 | M3 | M4 | M5]"]
        B2 --> B3["结果: M2 位置前移 -> 从 M2 起 KV Cache 100% 击穿! 每轮全价重算 Prefill"]
    end

    subgraph Good["最佳实践: 分层锁死前缀 + 迟滞水位批量压缩"]
        G1["Static Prefix (锁死不动): Tools + Stable System Prompt -> 跨全会话 100% 命中"]
        G1 --> G2["Turn 1..12 (快路径 < 70% 水位): 纯 Append 追加 -> 每轮仅新消息全价, 历史 90%+ 命中缓存"]
        G2 --> G3["Turn 13 (撞 70% 高水位): 一次性批量压缩至 35% -> 仅本轮失效一次历史缓存"]
        G3 --> G4["Turn 14..25 (恢复快路径): 在新基线上继续纯 Append -> 连续 12 轮重新吃满缓存!"]
    end
```

**成本权衡的数学直觉**（以常见缓存读取折扣 $r = 0.1$，即缓存命中仅收 10% 原价为例）：
- 设当前历史长度为 $H$ Token，单轮新增 $\Delta$ Token，剩余预计还需跑 $K$ 轮：
  - **不压缩（持续 Append）** 未来 $K$ 轮近似成本：$C_{\text{keep}} \approx \sum_{i=1}^{K} \big(r \cdot (H + (i-1)\Delta) + 1.0 \cdot \Delta\big)$；
  - **立即压缩到 $\alpha H$**（如 $\alpha = 0.4$）未来 $K$ 轮近似成本（含压缩当轮 1 次全价重构 + 摘要调用成本 $C_{\text{sum}}$）：
    $$C_{\text{compact}} \approx C_{\text{sum}} + 1.0 \cdot \alpha H + \sum_{i=2}^{K} r \cdot (\alpha H + (i-1)\Delta) + K \cdot \Delta$$
- 可以直观看出：**如果剩余轮数 $K$ 很小（例如任务马上要结束）或压缩触发太勤（每 2 轮压一次），那一次 $1.0 \cdot \alpha H$ 的全价重构成本根本赚不回来！** 只有当 $H$ 足够大、压缩比 $(1-\alpha)$ 足够高、且压缩后能稳定再跑多轮（$K \ge 6 \sim 10$）或为了防止 Context Rot 保质量时，批量压缩才划算。

---

### 四、具体业务实例推演

以 **一个 18 轮的 Coding Agent 长任务** 为例（假设静态前缀 6K Token，每轮工具交互新增 3K Token，缓存命中价为原价的 10%）：

- **方案 A：每轮只留最近 6 轮的滑动窗口**
  - 第 7 轮到第 18 轮，每轮删掉最早 1 轮，历史区（约 18K Token）每轮都 0% 缓存命中；
  - 仅历史区重算 Prefill 就消耗 `12 轮 × 18K × 1.0 = 216K` 等效全价 Token，且早期需求丢失。
- **方案 B：迟滞水位批量压缩（Keeper 思路）**
  - 第 1~10 轮历史从 3K 涨到 30K，未触达水位，**100% 纯追加透传**，历史部分全部 1 折缓存价，等效全价 Token 极低；
  - 第 11 轮触达高水位（如 30K），一次性将早期 8 轮无损归档到磁盘、提炼 2K 结构化摘要，压缩后历史降为 8K；仅第 11 轮为新 8K 支付一次全价重算（8K 等效全价 Token）；
  - 第 12~18 轮继续纯追加，再次连续 7 轮吃满 1 折缓存；
  - 静态前缀（6K Tools + System）全程位于缓存断点 1/2，**18 轮 100% 命中零失效**。
- **质量验证**：拿 36 条真实多轮长轨迹离线回放，对比“全量历史”与“第 11 轮批量压缩”在后续步骤的**最终测试通过率**和**下一步工具一致率**，确认差异在 1% 以内才放行上线。

---

### 五、方案对比与设计取舍

| 评估压缩质量的方法 | 测什么 | 成本 | 局限性 | 适用阶段 |
| :--- | :--- | :--- | :--- | :--- |
| **确定性锚点覆盖检查** | 精确 ID、路径、数字、硬约束、失败工具名是否保留 | 极低（纯正则/AST） | 测不出语义逻辑是否扭曲 | **线上实时门禁 + 每次压缩后必检** |
| **探针问答评测（Probe QA）** | 压缩后模型能否答对关于历史决策的关键问题 | 中（离线固定题集） | 问答对不完全等于行动对 | 压缩 Prompt/小模型选型迭代期 |
| **反事实轨迹对照（Next-Action & Pass Rate）** | 同一个断点，压缩前 vs 压缩后继续跑完任务的通过率差 | 较高（需跑真实轨迹） | 耗时较长 | **发版前离线 Benchmark 回归（金标准）** |
| **线上代理指标监控** | 压缩后 3 轮内重复报错率、用户纠正率、归档回查率 | 极低（埋点统计） | 存在滞后性 | 生产灰度与长期健康度监控 |

---

### 六、工程实现

下面用 Java 实现 **压缩后确定性事实锚点校验器** 与 **迟滞水位 + 缓存收益门控决策器**：

```java
public class CompactionQualityAndCacheGate {

    // 1. 确定性关键事实锚点校验：防止摘要丢失路径、订单/工单ID、生效约束、失败工具名
    public AnchorCheckResult verifyAnchors(Set<String> requiredAnchors, String compactedSummary,
                                           List<ChatMessage> retainedTail) {
        String fullText = compactedSummary + "\n" + retainedTail.stream()
            .map(ChatMessage::content).collect(Collectors.joining("\n"));
        List<String> missing = requiredAnchors.stream()
            .filter(anchor -> !fullText.contains(anchor))
            .toList();
        return new AnchorCheckResult(missing.isEmpty(), missing);
    }

    // 2. 迟滞水位（Hysteresis）触发决策：避免高频压缩打穿 Prompt Cache
    public boolean shouldTriggerCompaction(int historyTokens, int availableBudget,
                                           int turnsSinceLastCompact, double cacheReadDiscount) {
        double ratio = (double) historyTokens / availableBudget;
        // 硬红线：超过 85% 必须压缩，防 400 超窗
        if (ratio >= 0.85) return true;
        // 冷却期保护：刚压缩完 4 轮内绝不再次压缩，保证能连续吃满缓存摊薄重构成本
        if (turnsSinceLastCompact < 4) return false;
        // 常规迟滞水位：只有涨到 70% 以上才一次性批量压缩到 ~35%
        if (ratio < 0.70) return false;

        // 粗算未来 6 轮缓存账：确认批量压到 35% 后的净 Token 成本优于继续硬撑
        double projectedKeepCost = 6 * (historyTokens * cacheReadDiscount);
        double projectedCompactCost = (historyTokens * 0.35 * 1.0) + 5 * (historyTokens * 0.35 * cacheReadDiscount);
        return projectedCompactCost < projectedKeepCost || historyTokens > 48_000; // 超过 48K 优先防 Context Rot
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：把压缩后的摘要写进 `System Prompt` 的最开头**
   - **后果**：每压一次就顺带把静态 System Prompt 和 Tools 的 KV Cache 全打穿。
   - **正确做法**：静态不变部分（Tools + 角色定义 + 长期规则）永远放最前；压缩摘要放在静态前缀末尾的独立段（甚至作为紧邻历史的折叠消息），保住前缀缓存。
2. **避坑二：只用“压缩率（压掉了 80% Token）”作为 KPI 考核压缩模块**
   - **后果**：压得越狠丢信息越多，模型被迫多跑 5 轮重新查文件、重新踩坑，端到端总 Token 反而更高。
   - **正确做法**：以 **“端到端任务成功率不降前提下的总账单费用（含缓存命中）与总耗时”** 作为北极星指标。
3. **避坑三：忽略不同模型厂商 Prompt Cache 协议差异**
   - **真相**：Anthropic 需要显式打最多 4 个 `cache_control` 断点（如 Keeper 的 `keeper/call_efficiency/cache.py` 自动放在工具尾、系统尾、倒数第 2 条、最后 1 条）；OpenAI / DeepSeek 则是服务端自动最长前缀匹配，如果把 Anthropic 的扩展字段透传给 OpenAI/DeepSeek 网关反而可能报错，必须在调用层按厂商自动适配。

---

### 八、连续追问与延伸

1. **追问 1**：Prompt Cache 的底层 KV Cache 原理是什么？除了压缩，还有哪些隐蔽操作（比如在 System Prompt 放当前秒级时间、动态改工具列表）会打穿缓存？（→ 详见 `G-PRF-01`、`K-17`）
2. **追问 2**：把上下文摘要交给小模型做，小模型漏掉关键信息时怎么设计回退机制？（→ 详见 `G-PRM-02`）
3. **追问 3**：单次会话内的压缩已经搞定，那跨会话的长期用户偏好和经验知识该如何建库、检索和更新？（→ 详见 `G-MEM-01`、`SD-01`）
