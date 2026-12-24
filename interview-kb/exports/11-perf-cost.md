# 11. Agent 性能优化与成本控制

## G-PRF-01. Prompt Cache / KV Cache 底层原理是什么？为什么有时“输入变短了费用反而增加”？如何系统提高命中率并控制 Agent 单任务成本？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`深入` | **独立面经频次**：`11` 篇（小米, 小红书, 携程, 智谱, 网易, 网易互娱, 美团, 腾讯, 蚂蚁国际, 通义千问（阿里））

### 1～2 分钟面试口播

> Prompt Cache 在推理引擎底层（如 vLLM 的 PagedAttention Prefix Caching、SGLang 的 RadixAttention）复用的是 **Prefill 阶段计算出的 Transformer 各层 Key/Value 矩阵（KV Cache）**。由于自回归大模型采用因果注意力（Causal Mask），位置 $t$ 的 K、V 状态只依赖于前面 $1 \dots t$ 的 Token 序列——因此只要前后两次请求的**前 $N$ 个 Token 序列一字不差（字节级/Token 级严格前缀匹配）**，推理引擎就可以直接把缓存好的 KV 块加载回来，跳过漫长的 Prefill 矩阵计算，从而同时大幅降低 **TTFT（首字延迟）**和 **输入 Token 计费**（主流云厂商缓存命中输入通常便宜 50%～90%）。

这就直接解释了一个非常经典、面试官极爱考的反直觉现象：**“为什么有时我把中间历史裁剪了、输入变短了，总费用反而变贵了？”**
核心原因就是**前缀缓存击穿（Prefix Cache Invalidation）**！举个最直观的账：假设你原上下文有 20,000 Token，其中前 18,000 Token 是命中的历史前缀，缓存读取单价只有原价的 10%，折算等效计费只有 $18000 \times 0.1 + 2000 = 3800$ 单位；如果你为了省 Token，在上下文前部删除或改写了 3,000 Token（比如顺手压缩了早期的工具返回、或者把一个动态时间戳/动态 Skill 插在了前面），虽然总长度缩成了 17,000 Token，但从修改点往后的缓存全部作废，这 17,000 Token 全部按 100% 原价重算（某些显式缓存厂商还额外收 1.25x 写入费），折算计费飙升到 17,000+ 单位——**长度减了 15%，账单反而暴涨 4 倍多！**

因此提高 Prompt Cache 命中率的核心心法是**“动静分层 + 只追加不修改（Append-Only Prefix）”**：
1. **静态置顶、动态置底**：System Prompt、完整稳定的 Tool Schemas、项目规范文档全部固定在最前面；会变化的时间戳、当前工单状态、动态 RAG/记忆片段统一追加到尾部用户消息区；
2. **稳定序列化顺序**：工具列表、JSON Key 按字母序确定性排序，避免字典乱序导致同义不同字节；
3. **低频批量压缩而非每轮滑动删除**：滑动窗口每轮删掉最老 1 条消息相当于每轮都毁掉整条缓存，应改成高水位批量压缩或只在安全边界触发，平时严格只往历史末尾 append；
4. **工具动态加载不改写前缀**：不要在对话中途往 `tools` 头部增删定义，可通过 `tool_result` 返回按需文档或采用尾部声明。

再放大到整个 Agent 单任务成本控制，我会打组合拳：**Cache 复用保底（降输入单价）+ 工具输出分层截断（防单次日志撑爆）+ 大小模型分层（路由/摘要/压缩用小模型）+ 步数/Token 硬预算与循环熔断（杜绝失控烧钱）+ 确定性工具结果短时缓存（如重复查询同一接口/代码快照）**。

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

---

## G-PRF-02. 原本 5 分钟完成的 Agent 任务突然退化到 15～20 分钟，你会沿全链路排查哪些环节？找到慢点后如何证明优化真有效？

- **来源类型**：`真实面经归纳题` | **题型**：`故障排查题` | **难度**：`深入` | **独立面经频次**：`7` 篇（MiniMax, 字节跳动, 得物, 快手, 携程, 美团）

### 1～2 分钟面试口播

> 遇到原本 5 分钟的 Agent 任务突然退化到 15～20 分钟，最忌讳凭直觉直接改 Prompt 或加机器。我的第一反应是**拉出该任务的 Trace 瀑布图（Span 耗时拆解）和正常基线做对比**，先把多出来的 10～15 分钟精确归到四大维度里的哪一个：

**第一维度是“步数膨胀了（循环次数变多）”**：原本 12 步收敛的任务突然跑了 40 步。常见原因是模型版本静默更新、Prompt/Tool 描述微调导致模型陷入“反复试错/语义循环”、外部工具报错格式变了模型看不懂而反复重试，或者上下文压缩把关键约束压丢了引发返工。

**第二维度是“单次 LLM 调用变慢了”**：看每一步的 `TTFT`（首字延迟）和 `TPOT`（每 Token 生成时间）以及输出长度。TTFT 暴增重点查三件事：① **Prompt Cache 命中率是不是骤降了**（导致每次都要全量 Prefill）；② 上下文体积是不是因为某个工具没截断被瞬间撑爆；③ 上游模型 API 是不是触发了 429 限流重试、队列排队或推理侧抖动。TPOT 慢或总生成变长，则检查是不是意外开启了过高的 Reasoning/Thinking 深度，模型在思考区写了上万字废话。

**第三维度是“工具执行与外部 I/O 变慢了”**：原本 1 秒的搜索/DB/沙箱编译突然拖成 40 秒，或者原本可以并发执行的 5 个只读工具被退化成了串行执行；也可能是沙箱冷启动、网络 DNS/代理超时或下游微服务慢查询。

**第四维度是“调度排队与系统资源争抢”**：看任务真正进入 Worker 执行前的 `queue_wait_ms`——是不是并发池满了（比如被几个卡死的长任务占满槽位）、异步事件循环里不小心引入了同步阻塞调用、或者宿主机 CPU/磁盘 I/O 打满。

找到根因并做完优化后，**绝不能只拿一两条跑得快的 Case 报喜**，必须用严谨的对照实验证明真有效：在**固定评测数据集（覆盖短/中/长及边界任务，至少数十到上百条）、锁定模型版本与温度、控制并发水位**的条件下，做优化前后的 A/B 对照或消融实验，同时报告四个核心指标——**端到端耗时分位数（P50 / P90 / P99，防平均数掩盖长尾）**、**分阶段 Span 耗时缩减归因（证明确实是改动的那个环节变快，而不是上游 API 凑巧不卡了）**、**任务成功率与质量评分（确保没有靠牺牲正确率换速度）**以及**单任务 Token 成本**，必要时跑多轮求置信区间或统计显著性检验，彻底排除模型随机波动。

### 一、考察点

1. **全链路系统排障方法论**：能否像资深 SRE/后端工程师一样，用公式 $T_{\text{total}} = T_{\text{queue}} + \sum_{i=1}^{N} (T_{\text{LLM},i} + T_{\text{tool},i} + T_{\text{overhead},i})$ 拆解耗时，不遗漏步数、LLM、工具、调度四层。
2. **Agent 特有慢因敏感度**：知道 Prompt Cache 击穿、思考链过长、工具串行化、隐藏重试风暴、步数膨胀等 Agent 专属性能杀手。
3. **科学验证意识**：懂得区分“客观性能提升”与“LLM 随机波动 / 上游网络抖动”，会看 P50/P95/P99 与质量-速度帕累托前沿。

---

### 二、核心概念与动机

传统微服务一次请求耗时突增，往往集中在单次慢 SQL、GC 停顿或下游 RT 上升；而 Agent 任务是一个**动态循环状态机**，端到端耗时由**乘法效应**放大：
$$T_{\text{E2E}} = T_{\text{queue\_wait}} + \sum_{k=1}^{\text{Steps}} \Big( T_{\text{retry},k} + \text{TTFT}_k + L_{\text{out},k} \times \text{TPOT}_k + T_{\text{tools},k} \Big)$$
哪怕单个环节只慢了一点点，乘上 25 步循环再加上几轮失败重规划，5 分钟任务就会瞬间膨胀到 20 分钟。因此排查的第一原则永远是：**先拆 `Steps`（次数）与 `Latency per Step`（单步耗时），再拆 `Queue / LLM / Tool` 三大占比**。

---

### 三、底层实现原理

```mermaid
flowchart TD
    A["告警: 端到端耗时 5min -> 18min"] --> B["拉取 Trace 瀑布图对比基线"]
    B --> C1{"Steps 步数是否飙升?<br/>(如 10步 -> 35步)"}
    B --> C2{"Queue Wait 是否飙升?<br/>(排队 > 2min)"}
    B --> C3{"单步 LLM 耗时是否飙升?"}
    B --> C4{"单步 Tool 耗时是否飙升?"}

    C1 -- "是" --> D1["查轨迹: 死循环/工具反复报错/<br/>压缩丢约束导致返工/模型漂移"]
    C2 -- "是" --> D2["查调度: Worker池打满/前后台抢占/<br/>Watchdog未回收僵尸任务/事件循环阻塞"]
    C3 -- "是" --> D3["拆 TTFT / TPOT / Retry / OutputLen:<br/>Cache命中率骤降? 上下文未截断膨胀?<br/>429限流退避? Thinking过长?"]
    C4 -- "是" --> D4["查工具: 并行退化串行? 沙箱冷启动?<br/>下游DB/API慢查询? 测试套件全量重跑?"]
```

#### 四大慢因环节的量化诊断信号

| 排查层级 | 必查监控字段 | 典型异常特征 | 对应高频根因 |
| :--- | :--- | :--- | :--- |
| **1. 调度排队层** | `queue_wait_ms`、`active_workers`、`event_loop_lag_ms` | 任务提交 3 分钟后才出现第一个 LLM Span | 后台重任务占满池子饿死新任务；同步阻塞 I/O 卡死协程事件循环 |
| **2. 轨迹步数层** | `total_steps`、`unique_tool_calls`、`tool_error_rate` | `total_steps` 翻倍，重复调同一工具或频繁重试 | 语义死循环；上游工具返回错误提示不清；压缩丢核心需求引起反复改代码 |
| **3. LLM 推理层** | `ttft_ms`、`tpot_ms`、`cached_ratio`、`retry_count`、`reasoning_tokens` | `cached_ratio` 从 80% 跌到 5%；`retry_count > 0`；`reasoning_tokens` 暴增 | 有人在 System 前缀加了动态字段打穿 Cache；API 429 触发退避等待；工具大输出未截断；推理深度配置错误 |
| **4. 工具执行层** | `tool_duration_ms`、`parallel_batch_size`、`sandbox_boot_ms` | 多个只读读文件工具首尾相连呈阶梯状串行；单次命令耗时 120s | 丢失并发批处理调度；沙箱容器未预热每次重装依赖；每次小改动都跑全量集成测试而非增量单测 |

---

### 四、实例推演

#### 真实排障还原：某 Coding Agent 修复耗时从 4.5 分钟退化到 17 分钟

1. **拉取 Trace 瀑布图对比**：
   - 基线（4.5 min）：`queue=2s`，`steps=14`，`LLM 总计=130s`，`Tool 总计=138s`；
   - 异常（17.2 min）：`queue=5s`，`steps=28`（翻倍），`LLM 总计=680s`（暴涨 5 倍），`Tool 总计=347s`（涨 2.5 倍）。
2. **深挖 LLM 暴涨 5 倍**：
   - 查 `cached_ratio`：基线 78%，异常仅 **9%**！追查发现前一天新上线的功能把“当前剩余步数 `step=k/30`”插进了 System Prompt，导致每轮前缀必变，不仅每轮重算 30K Prefill（TTFT 从 1.2s 飙升到 14s），还因高 TPM 消耗频繁触发厂商 429 限流重试！
3. **深挖 Steps 翻倍与 Tool 涨 2.5 倍**：
   - 查工具轨迹：原本一次 `pytest tests/test_auth.py` 只需 6 秒，但模型改错一处配置后，测试报错日志高达 80KB 未截断塞进上下文，淹没了原始需求，模型又改跑全量 `pytest`（每次 90 秒）连续跑了 3 遍。
4. **精准修复与验证**：
   - 把动态步数移至尾部上下文（Cache 命中率恢复 82%）；工具输出接入头尾分层截断（8KB 上限）；默认先跑定向单测，仅最终验收跑全量；
   - 50 条回归样本固定基线实测：P50 从 16.4min 降至 3.8min，P95 从 21.0min 降至 6.1min，单任务成本降 68%，且任务验收通过率从 76% 提升至 84%。

---

### 五、方案对比

#### 如何科学证明“优化真的有效”（防伪优化对照表）

| 验证维度 | 伪验证（面试大忌） | 科学验证（大厂标准） |
| :--- | :--- | :--- |
| **样本选择** | 挑 2 个原本最慢的 Case 跑一遍变快了就宣布成功 | 固定 **Benchmark 回归集（≥50 条，含高频/长尾/难例）**，上线前离线全跑 + 上线后灰度 A/B |
| **耗时口径** | 只看单次耗时或算术平均值 | 看 **P50 / P90 / P99 分位数** + **分 Span 拆解对比**（确认提速正好来自优化目标 Span） |
| **质量守恒** | 只汇报“快了 60%”，绝口不提准确率 | 必须同步汇报 **Pass Rate / 质量分**，证明速度提升不是以“偷工减料/提前截断/掉成功率”为代价 |
| **波动控制** | 跑 1 次就下结论（可能只是晚上 API 不堵了） | 锁定模型版本与参数，同时间段交替跑 A/B 或多次重复（`pass@k / mean±std`）排除网络与采样随机性 |

---

### 六、工程实现

#### Python：自动对比基线与异常 Trace 耗时归因脚本核心逻辑

```python
from collections import defaultdict
from dataclasses import dataclass


@dataclass
class Span:
    kind: str  # "queue" | "llm" | "tool" | "overhead"
    name: str
    duration_ms: float
    cached_tokens: int = 0
    prompt_tokens: int = 0
    retries: int = 0
    is_error: bool = False


def diagnose_latency_regression(baseline_spans: list[Span], slow_spans: list[Span]) -> dict:
    """对比基线与退化轨迹，自动输出分维度耗时增量归因。"""
    def summarize(spans: list[Span]) -> dict:
        by_kind = defaultdict(float)
        llm_calls = 0
        cached_sum = 0
        prompt_sum = 0
        retries = 0
        tool_errors = 0
        for s in spans:
            by_kind[s.kind] += s.duration_ms
            retries += s.retries
            if s.kind == "llm":
                llm_calls += 1
                cached_sum += s.cached_tokens
                prompt_sum += s.prompt_tokens
            elif s.kind == "tool" and s.is_error:
                tool_errors += 1
        return {
            "total_ms": sum(by_kind.values()),
            "by_kind": dict(by_kind),
            "llm_steps": llm_calls,
            "cache_hit_ratio": round(cached_sum / max(prompt_sum, 1), 3),
            "total_retries": retries,
            "tool_errors": tool_errors,
        }

    b, s = summarize(baseline_spans), summarize(slow_spans)
    deltas = {
        k: round((s["by_kind"].get(k, 0) - b["by_kind"].get(k, 0)) / 1000.0, 2)
        for k in ("queue", "llm", "tool", "overhead")
    }
    dominant = max(deltas.items(), key=lambda kv: kv[1])[0]
    return {
        "total_delta_sec": round((s["total_ms"] - b["total_ms"]) / 1000.0, 2),
        "dominant_bottleneck": dominant,
        "delta_by_kind_sec": deltas,
        "step_ratio": round(s["llm_steps"] / max(b["llm_steps"], 1), 2),
        "cache_ratio_change": (b["cache_hit_ratio"], s["cache_hit_ratio"]),
        "retry_change": (b["total_retries"], s["total_retries"]),
        "tool_error_change": (b["tool_errors"], s["tool_errors"]),
    }
```

---

### 七、易混淆点

1. **误区：把“端到端耗时变慢”简单等同于“模型推理变慢”。**
   - **纠正**：很多真实线上案例里，单次模型推理速度一点没变，真正导致 5 分钟变 20 分钟的是**重试/步数翻倍**、**只读工具退化为串行执行**或**Worker 并发池被积压队列塞满**。必须先看 Trace 瀑布图，拿数据定位再动手。
2. **误区：用均值（Average Latency）汇报性能优化效果。**
   - **纠正**：Agent 耗时分布极度右偏（少数死循环或限流重任务能把均值拉高一倍）。看性能回归和优化收益必须以 **P50、P90、P99** 为主，同时单列超长尾任务（>阈值）的占比变化。

---

### 八、高频连续追问

1. **追问**：*“如果发现慢点就是外部工具串行调用（比如查 6 个文件/调 5 个只读接口），怎么安全改成并行？哪些工具绝对不能并行？”*
   - **思路**：把工具元数据分为**纯只读幂等（Read-only）**和**写/状态变更（Write/Side-effect）**两类。模型单轮吐出多个 `tool_calls` 时，调度器把连续的只读批次放进有界并发池（如 `asyncio.Semaphore(8)`）并发执行，按原始 `tool_call_id` 顺序收集结果拼回消息；一旦遇到写工具（改文件、跑写库命令、发外部请求），立即作为**并发屏障（Barrier）**等待前置只读完成并严格串行执行。
2. **追问**：*“Workflow 里如果某个子 Agent 节点挂了或者严重超时，怎么兜底避免整个任务直接白跑 15 分钟？”*
   - **思路**：① 每个节点设合理软/硬超时与局部 Checkpoint，挂掉不丢前面已完成节点的产物；② 瞬时网络/限流故障走有限次数指数退避重试；③ 非核心增强节点（如额外图表/辅助校验）允许**优雅降级跳过**并标注降级提示；④ 核心节点不可恢复时切备用模型/备用工具，或保留现场进入人工接管状态，绝不静默丢弃前序工作。

---
