---
id: G-PRF-01
tier1: general
project_id: null
module: 11-perf-cost
subtopic: Prompt Cache / KV Cache 底层原理、反直觉计费陷阱与成本治理
qtype: 底层原理题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
  - note_id: SEED-001
    company: 小红书
    role: Agent 与全栈方向
    round: 二面
    original_phrasing: Prompt Cache 是什么？它为什么能够提升模型调用效率？如何提高缓存命中率？
  - note_id: XHS-008
    company: 腾讯
    role: Agent开发
    round: 一面
    original_phrasing: 实际做过哪些 Token 优化？提高 KV Cache 命中效率，还能采用哪些方法呢？
  - note_id: XHS-010
    company: 美团
    role: Agent开发
    round: 一面/二面/三面
    original_phrasing: 【二面】大规模部署时 Token 成本怎么控制？Agent 生成代码并在沙箱执行，安全怎么设计？
  - note_id: XHS-029
    company: 小米
    role: 全栈开发（Agent方向）
    round: 未知
    original_phrasing: Agent 单次调用成本多少？Token 成本从哪些维度做优化？缓存策略怎么设计？哪些结果可缓存？缓存多久？
  - note_id: XHS-033
    company: 携程
    role: Agent开发
    round: 一面
    original_phrasing: 控制 agent 的成本的方法
chains:
  - chain-eval-cost
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - Prompt Cache
  - KV Cache
  - Prefix Caching
  - 成本优化
  - TTFT
title: Prompt Cache / KV Cache 底层原理是什么？为什么有时“输入变短了费用反而增加”？如何系统提高命中率并控制 Agent 单任务成本？
oral_script: |
  Prompt Cache 在推理引擎底层（如 vLLM 的 PagedAttention Prefix Caching、SGLang 的 RadixAttention）复用的是 **Prefill 阶段计算出的 Transformer 各层 Key/Value 矩阵（KV Cache）**。由于自回归大模型采用因果注意力（Causal Mask），位置 $t$ 的 K、V 状态只依赖于前面 $1 \dots t$ 的 Token 序列——因此只要前后两次请求的**前 $N$ 个 Token 序列一字不差（字节级/Token 级严格前缀匹配）**，推理引擎就可以直接把缓存好的 KV 块加载回来，跳过漫长的 Prefill 矩阵计算，从而同时大幅降低 **TTFT（首字延迟）**和 **输入 Token 计费**（主流云厂商缓存命中输入通常便宜 50%～90%）。

  这就直接解释了一个非常经典、面试官极爱考的反直觉现象：**“为什么有时我把中间历史裁剪了、输入变短了，总费用反而变贵了？”**
  核心原因就是**前缀缓存击穿（Prefix Cache Invalidation）**！举个最直观的账：假设你原上下文有 20,000 Token，其中前 18,000 Token 是命中的历史前缀，缓存读取单价只有原价的 10%，折算等效计费只有 $18000 \times 0.1 + 2000 = 3800$ 单位；如果你为了省 Token，在上下文前部删除或改写了 3,000 Token（比如顺手压缩了早期的工具返回、或者把一个动态时间戳/动态 Skill 插在了前面），虽然总长度缩成了 17,000 Token，但从修改点往后的缓存全部作废，这 17,000 Token 全部按 100% 原价重算（某些显式缓存厂商还额外收 1.25x 写入费），折算计费飙升到 17,000+ 单位——**长度减了 15%，账单反而暴涨 4 倍多！**

  因此提高 Prompt Cache 命中率的核心心法是**“动静分层 + 只追加不修改（Append-Only Prefix）”**：
  1. **静态置顶、动态置底**：System Prompt、完整稳定的 Tool Schemas、项目规范文档全部固定在最前面；会变化的时间戳、当前工单状态、动态 RAG/记忆片段统一追加到尾部用户消息区；
  2. **稳定序列化顺序**：工具列表、JSON Key 按字母序确定性排序，避免字典乱序导致同义不同字节；
  3. **低频批量压缩而非每轮滑动删除**：滑动窗口每轮删掉最老 1 条消息相当于每轮都毁掉整条缓存，应改成高水位批量压缩或只在安全边界触发，平时严格只往历史末尾 append；
  4. **工具动态加载不改写前缀**：不要在对话中途往 `tools` 头部增删定义，可通过 `tool_result` 返回按需文档或采用尾部声明。

  再放大到整个 Agent 单任务成本控制，我会打组合拳：**Cache 复用保底（降输入单价）+ 工具输出分层截断（防单次日志撑爆）+ 大小模型分层（路由/摘要/压缩用小模型）+ 步数/Token 硬预算与循环熔断（杜绝失控烧钱）+ 确定性工具结果短时缓存（如重复查询同一接口/代码快照）**。
---

### 一、考察点

1. **LLM 推理底层理解**：能否从 Causal Attention（因果掩码）推导出 KV Cache 为什么必须是**严格前缀匹配（Exact Prefix Match）**，而不能任意跳过中间段落复用。
2. **反直觉财务建模能力**：能否用具体数字算明白“输入变短费用反增”的根本账目（缓存击穿 + 写入溢价 vs 90% 读取折扣）。
3. **系统级 Agent 成本治理**：不只停留在“精简 Prompt”，而是覆盖前缀稳定性、工具列表稳定性、截断、路由、缓存与预算熔断的全栈优化。

---

### 二、核心概念与动机

Agent 与普通单轮 Chatbot 最大的成本差异在于**多步工具循环的平方级输入膨胀**：
- 一个 15 步的 Coding Agent 任务，每一步都要把 `System Prompt + Tool Definitions + 前面所有轮次的思考/工具调用/工具输出` 重新发给 LLM 一次。
- 如果每轮平均新增 2,000 Token、固定前缀 8,000 Token，15 轮累计发送的输入 Token 总量为：
  $$\sum_{i=0}^{14} (8000 + 2000i) = 15 \times 8000 + 2000 \times \frac{14 \times 15}{2} = 330{,}000\text{ tokens}$$
- 其中绝大多数内容（超过 85%）在上一轮刚刚算过一遍！如果没有高命中的 Prompt Cache，多步 Agent 根本无法在商业上规模化运行。

---

### 三、底层实现原理

#### 1. Causal Attention 与 Prefix KV Cache 击穿原理

```mermaid
flowchart TB
    subgraph Hit["高命中率设计 (Append-Only 严格前缀对齐)"]
        direction LR
        H1["[Block 1: 静态 System + 稳定 Tool Schemas]<br/>✅ KV Cache HIT"] --> H2["[Block 2: 历史 Turn 1..N (只追加不改)]<br/>✅ KV Cache HIT"] --> H3["[Block 3: 新 Turn N+1 + 动态时间/状态]<br/>⚡ 仅计算新增 Prefill"]
    end

    subgraph Miss["反面教材: 前缀被破坏 (输入变短但全量重算)"]
        direction LR
        M1["[Block 1: System 末尾插入了当前秒级时间戳]<br/>❌ 第1块即失配!"] --> M2["[Block 2: 裁剪变短后的历史 Turn]<br/>❌ 级联全部 MISS (100% 原价重算)"] --> M3["[Block 3: 新 Turn N+1]<br/>❌ MISS"]
    end
```

- **为什么改一个字后面全作废？**
  在 Transformer 每一层的 Self-Attention 中，第 $t$ 个 Token 的表示 $h_t$ 经过注意力聚合了所有 $1 \dots t$ 的信息（$\text{Attn}(q_t, K_{1:t}, V_{1:t})$）。只要位置 $p$ 的 Token 发生增、删、改，从 $p$ 开始的所有后续位置 $p, p+1, \dots, L$ 的 Key/Value 向量在数学上全部改变，因此推理引擎的块级哈希树（如 RadixTree / Block Hash，每块通常 16～64 Tokens）会从 $p$ 所在块起全部 Miss。
- **缓存 TTL 与粘性路由**：
  - 云端自动/显式缓存通常有 **5 分钟（或扩展 1 小时）的闲置 TTL**，每次命中会刷新 TTL；
  - 自建多副本推理集群（vLLM / SGLang）必须搭配 **Prefix-Aware Routing（前缀感知路由 / 会话粘性路由）**，把同一个 `session_id` 或相同前缀哈希的请求路由到同一台 GPU 节点，否则轮询负载均衡打到另一台机器同样白白 Miss！

---

### 四、实例推演

#### 算一笔账：“输入从 20K 缩短到 15K，为什么费用暴涨 3 倍？”

假设某模型计费口径（典型 Anthropic / OpenAI / DeepSeek 风格比例简化）：
- 普通未命中输入（Cache Miss）：`1.0x` 基准价
- 缓存写入（部分厂商显式缓存）：`1.25x`（自动缓存厂商如 OpenAI/DeepSeek 为 `1.0x`）
- 缓存命中读取（Cache Hit）：`0.1x`（90% 折扣）

**方案 A（保前缀 Append-Only，输入总长 20,000 tokens）**：
- 前 18,000 tokens 命中缓存：$18{,}000 \times 0.1 = 1{,}800$ 计费单位
- 新增 2,000 tokens 写入：$2{,}000 \times 1.25 = 2{,}500$ 计费单位
- **本轮总输入费用**：$4{,}300$ 计费单位。

**方案 B（每轮滑窗删除最早 5,000 tokens，或顺手把已展开的 Skill 正文从前文删掉，输入变短为 15,000 tokens）**：
- 前缀在第 1 块之后即发生位移/删除，仅剩 3,000 tokens 静态 System 命中：$3{,}000 \times 0.1 = 300$
- 剩余 12,000 tokens 全部缓存击穿重新写入：$12{,}000 \times 1.25 = 15{,}000$
- **本轮总输入费用**：$15{,}300$ 计费单位！
- **结论**：上下文缩短了 25%，**本轮成本反而暴涨了 3.56 倍，且首字延迟 TTFT 同步恶化**。

> **同理陷阱**：
> 1. 在 System Prompt 里写 `当前时间：2026-10-12 14:05:32` → 每秒都在破坏整个缓存！正确做法是把精确到秒的时间放到**最新一条 User 消息末尾**（或者在 System 里只放按天不变的日期）。
> 2. 每次请求都根据当前 Query 动态增删 `tools[]` 列表 → 只要 `tools` 字段在前缀里变化，整段对话缓存瞬间归零。

---

### 五、方案对比

#### Agent 体系化成本优化五板斧（按 ROI 从高到低排序）

| 优化维度 | 典型降本幅度 | 副作用风险 | 核心落地手段 |
| :--- | :--- | :--- | :--- |
| **1. Prompt Cache 前缀治理** | 输入成本降 **50%–80%** | 极低（几乎纯收益） | 静态前置、动态后置、确定性序列化、Append-Only、高水位批量压缩、推理侧前缀粘性路由 |
| **2. 工具输出分层截断** | 降 **20%–50%** | 低（需保首尾报错行） | 单次工具返回设硬上限（如 8KB/2K tokens），原文落盘按行号按需二次读取，防止 5 万字日志污染后续全部轮次 |
| **3. 大小模型路由分工** | 降 **30%–60%** | 中（需防效果掉点） | 意图分类、Query 改写、上下文摘要、记忆提取走低价小模型，旗舰模型专攻核心决策 |
| **4. 预算与循环熔断护栏** | 消除 **100% 失控长尾账单** | 极低 | 单任务硬上限（`max_steps`、`max_cost_usd`、`max_tokens`）+ 死循环检测提前熔断 |
| **5. 应用层结果与语义缓存** | 高重复场景降 **15%–40%** | 中（需防陈旧脏数据） | 对幂等只读工具（查天气/查文档/查固定 Commit 代码）做短 TTL 精确缓存；高频 FAQ 可做高阈值（≥0.95）语义缓存（注意带租户/ACL 键隔离） |

---

### 六、工程实现

#### Python：高缓存命中率的消息前缀组装器 + 成本实时预算护栏

```python
import json
from dataclasses import dataclass
from typing import Any


@dataclass
class CostTracker:
    input_price_per_m: float = 2.0
    cached_input_price_per_m: float = 0.2
    output_price_per_m: float = 8.0
    max_budget_usd: float = 0.50
    spent_usd: float = 0.0

    def record_usage(self, prompt_tokens: int, cached_tokens: int, completion_tokens: int) -> None:
        uncached = max(prompt_tokens - cached_tokens, 0)
        cost = (
            uncached * self.input_price_per_m
            + cached_tokens * self.cached_input_price_per_m
            + completion_tokens * self.output_price_per_m
        ) / 1_000_000
        self.spent_usd += cost

    @property
    def is_exceeded(self) -> bool:
        return self.spent_usd >= self.max_budget_usd


def build_cache_friendly_payload(
    static_system_prompt: str,
    tools: list[dict[str, Any]],
    append_only_history: list[dict[str, Any]],
    dynamic_runtime_context: dict[str, Any],
    latest_user_message: str,
) -> dict[str, Any]:
    """
    严格遵守【静态前置 + 稳定排序 + 动态尾挂】原则，最大化 Prefix KV Cache 命中率。
    """
    # 1. 工具定义按名称排序，并保证内部 Schema key 序列化稳定
    stable_tools = sorted(tools, key=lambda t: t["function"]["name"])
    stable_tools = json.loads(json.dumps(stable_tools, sort_keys=True, ensure_ascii=False))

    # 2. System 仅含绝对静态内容，不掺杂秒级时间戳、随机 trace_id 或易变状态
    messages: list[dict[str, Any]] = [{"role": "system", "content": static_system_prompt}]

    # 3. 历史轮次保持只追加不篡改（绝不在旧消息中间删改字符）
    messages.extend(append_only_history)

    # 4. 易变的运行时上下文（当前时间、实时余额、动态召回片段）全部尾挂到最新一轮
    runtime_block = json.dumps(dynamic_runtime_context, ensure_ascii=False, sort_keys=True)
    messages.append(
        {
            "role": "user",
            "content": f"<runtime_context>\n{runtime_block}\n</runtime_context>\n\n{latest_user_message}",
        }
    )
    return {"messages": messages, "tools": stable_tools}
```

---

### 七、易混淆点

1. **误区：把对话里不用的工具输出或折叠的 Skill 从早期历史消息里实时删掉，能立刻省钱。**
   - **纠正**：单轮看上下文短了，但只要修改了前缀中间节点，就会立刻触发后续全部历史缓存 Miss。如果剩余轮次不多（比如只剩 1～2 轮），删除带来的缓存重建成本远大于省下来的几千 Token 费用！应该测算盈亏平衡点，只在高水位或明确开启新阶段时做一次批量压缩。
2. **误区：语义缓存（Semantic Cache）可以随便套在所有 Agent 问答上。**
   - **纠正**：多轮强上下文依赖的对话、带实时数据/权限隔离的查询（如“帮我查我的订单状态”）**严禁跨用户语义缓存**。缓存键必须包含 `tenant_id + acl_hash + knowledge_version`，且仅适用于确定性高、重复度高的无状态高频问答或只读工具调用。

---

### 八、高频连续追问

1. **追问**：*“你们怎么监控 Prompt Cache 命中率？如果某天上线后缓存命中率从 80% 骤降到 15%，怎么快速定位是谁破坏了前缀？”*
   - **思路**：每次 LLM 调用都记录 `cached_tokens / prompt_tokens`（即 Cache Hit Ratio）以及前缀各分段的 SHA-256 指纹（`system_hash`、`tools_hash`、`history_prefix_hash`）。命中率骤降时，对比同一会话连续两轮的分段哈希：若 `system_hash` 变了，肯定是有人塞进了动态变量；若 `tools_hash` 变了，是工具顺序抖动或中途增删工具；若前两者都没变，则是请求间隔超过了 5 分钟 TTL 或负载均衡把同一会话打散到了不同推理副本。
2. **追问**：*“除了单次请求省 Token，高并发全量开放时，推理基础设施层怎么配合扛成本和吞吐？”*
   - **思路**：① 自建推理集群开启 **Prefix Caching + Prefix-Aware 路由**（如 SGLang Router / vLLM LMCache + KV 分层卸载到主机内存/SSD）；② 高峰期按业务 SLA 分级做 **Batch/异步离线任务错峰执行**（很多厂商 Batch API 半价）；③ 针对高频固定子任务（分类/提取）用大模型蒸馏数据微调小模型替代，实现单位算力成本数量级下降。
