---
id: KC-01-kv-cache
title: Prompt Cache 与 KV Cache 底层原理及 Agent 前缀工程速查卡
summary: 系统拆解 Transformer 推理层 KV Cache（Prefill/Decode 与 Prefix Caching）与模型 API 层 Prompt Cache 的关系、命中条件、常见破坏陷阱及 Agent 上下文稳定前缀设计规范。
---

### 一、本质区分：KV Cache vs Prompt Cache

| 维度 | KV Cache（推理引擎层） | Prompt Cache（LLM API 计费与服务层） |
| :--- | :--- | :--- |
| **所在层次** | Transformer 推理引擎（vLLM / SGLang / TensorRT-LLM）显存/内存管理 | 模型供应商网关 + 分布式推理集群（Anthropic / OpenAI / DeepSeek） |
| **物理对象** | 自回归解码时为历史 Token 计算并缓存的各层 Key/Value 投影张量（`K, V` 维度 `L × d`） | 跨请求复用的前缀 KV Block（底层基于 RadixAttention / PagedAttention Prefix Sharing） |
| **解决的问题** | 单次生成中 Decode 阶段避免对前面 Token 重复做 `O(N²)` Prefill 计算 | 同一会话/多轮 Agent Loop 中，避免每轮重复计算数万 Token 的 System Prompt、Tool Schema 与历史前缀 |
| **生命周期** | 默认单请求结束即释放（开启 APC/RadixCache 后按 LRU 驻留 HBM/DRAM） | 按厂商 TTL 驻留（如 Anthropic 5min/1h、DeepSeek/OpenAI 自动缓存数分钟至小时级） |
| **经济收益** | 降低单请求 TTFT（首字延迟）与显存算力开销 | 命中部分输入费用直降 **75%～90%**（不同厂商定价不同），同时显著缩短 TTFT |

### 二、为什么前缀只要变 1 个字符就全线失效？

Transformer 因果自注意力（Causal Self-Attention）满足**严格前缀依赖**：第 `i` 个 Token 的隐藏状态与 KV 向量依赖第 `1 ... i` 个全部前置 Token。

1. **Block 级哈希链匹配**：推理引擎（如 vLLM Automatic Prefix Caching）将 Token 序列按固定页大小（如 16/64 tokens/block）切块，每个 Block 的 Key 是 `hash(parent_block_hash, current_block_tokens)`。
2. **雪崩失效效应**：一旦 System Prompt 开头插入了秒级动态时间戳 `Current time: 2026-12-23 11:05:12`，或者每轮动态增删第 2 个 Tool Schema，第 1 个变更 Block 及其之后**全部几万 Token 的哈希链都会失配**，退化为全量重新 Prefill。
3. **“输入变短，费用反增”悖论**：若每轮滑动窗口直接从头部裁掉最早 2 条消息，虽然总输入 Token 少了 10%，但从第 1 条历史消息起前缀全部错位，缓存命中率从 90% 暴跌到 10%，实际账单与 TTFT 反而飙升 3～5 倍。

### 三、主流厂商缓存机制适配对比

| 厂商 / 引擎 | 缓存模式 | 最小起缓阈值 | 工程适配关键点 |
| :--- | :--- | :--- | :--- |
| **Anthropic (Claude)** | 显式断点标记（`cache_control: {"type": "ephemeral"}`），最多 4 个断点 | 1024 / 2048 tokens（按模型） | 断点依次放在：① 静态 Tool 定义末尾；② 稳定 System Prompt 末尾；③ 长期记忆/只读背景末尾；④ 历史对话倒数第 2 轮（滚动前移） |
| **DeepSeek / OpenAI** | 自动前缀匹配（Automatic Prefix Caching），无需手动加标记 | 64 / 1024 tokens | 严控前缀字节级确定性：固定工具排序、固定 JSON 键序、把动态内容全部推到尾部 `user` 消息或运行时附录 |
| **自建 vLLM / SGLang** | Prefix Caching / RadixAttention + Session Sticky Routing | Block 粒度（16～64 tokens） | 网关层必须按 `session_id` / `prefix_hash` 做一致性哈希路由（Prefix-Aware Routing），否则打到不同推理副本会 0 命中 |

### 四、Agent 稳定前缀四层排布铁律

```mermaid
flowchart LR
    L1["层1: 静态工具目录<br/>(固定字典序 + Schema稳定)"] --> L2["层2: 稳定 System Prompt<br/>(角色/规则/约束, 零时间戳)"]
    L2 --> L3["层3: 只读会话历史<br/>(Append-Only, 批量归档而非逐轮头裁)"]
    L3 --> L4["层4: 动态尾部注入<br/>(当前时间/状态账本/本轮 User 输入)"]
```

1. **剥离动态变量**：时间戳（至多精确到日期或放到尾部 `user` 块）、随机数、trace_id、动态技能正文严禁出现在头部 System Prompt。
2. **海量工具不改头部 Schema**：用稳定不变的 `tool_search` 元工具 + 按需把召回的工具说明注入尾部 `tool_result` 或会话消息，而不是每轮改写 `tools` 数组。
3. **批量压缩而非逐轮头裁**：历史上下文采用 Append-Only，达到高水位（如 75%）时一次性归档回落到低水位（如 60%），让两次压缩之间的 10～20 轮保持高命中。
4. **可验证口径参考**：在 Keeper 项目中，通过两阶段上下文组装剥离动态字段并按厂商适配缓存策略，504 次真实 DeepSeek 配对测试较前缀扰动方案实现单任务成本下降 **72.1%**。
