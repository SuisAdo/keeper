# 项目专项 · 项目难点与工程实践

## K-06. 上下文压缩具体怎么做、自动触发时机是什么、怎么压才不丢关键信息？Prompt Cache 怎么把单任务成本降了 72.1%？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`13` 篇（字节跳动, 字节跳动（抖音开发）, 小红书, 快手, 智谱, 百度, 网易互娱, 美团, 通义千问（阿里）, 阶跃星辰）
- **Keeper 源码定位**：`keeper/context_engine/assembler.py`、`keeper/context_engine/segments/curator.py`、`keeper/context_engine/curator.py`、`keeper/context_engine/history_trimmer.py`、`keeper/call_efficiency/cache.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 先说**上下文压缩的触发和防丢失**。我们不按固定轮数拍脑袋压缩（因为跑一次单测日志可能就占 1 万 Token），而是先按公式算出精确的历史余额：`模型总窗口 − 预留输出上限（默认 4096） − 固定工具定义 − 阶段一系统前缀`。历史估算 Token 低于触发阈值（默认配置 60%，通用预算模型 75%，可配置）走快路径原样透传；达到阈值才触发慢路径归档整理（超时自动回落确定性裁剪，若网关仍报超窗还有就地收缩工具输出重试兜底）。
相比传统‘纯滑动窗口容易丢最早目标’和‘一次性全量摘要容易丢报错细节’，我们参考分层归档思路做了**四重保底不丢关键信息**：① 始终保护最前面几轮头部消息不裁；② 低相关旧消息**无损归档到按日磁盘文件**可回查；③ 提炼极短的**工作状态摘要**（目标 / 未决事项 / 已定决策，冲突仅留最新版）挂在系统提示词末尾；④ 硬需求与改口独立存在数据库**结构化约束状态**里每轮增量注入，永远不被裁剪挤出窗口。裁剪时把‘工具调用’和‘工具返回’整组成对删防 API 报 400，单条超长测试日志只留头尾截中间。
再说**缓存省钱**。底层 KV Cache 在模型服务端做，应用层负责把前缀稳住并做好多厂商协议适配：阶段一并发拼好不变的 5 项稳定前缀和按需加载的 Skill，把动态时间/渠道剥离到当轮用户消息且落盘前删掉；在统一调用层里，对 Anthropic 系自动放最多 4 个显式滚动断点（工具末尾、系统末尾、倒数第 2 条、最后 1 条，每处覆盖从头累计到该处的前缀），对 DeepSeek/OpenAI 系则自动剥离断点字段直接吃满服务端自动前缀缓存。在同一 DeepSeek 模型上做 36 组配对、504 次真实 API 调用（拿稳定前缀对照前缀扰动，两组均 36/36 全通），单任务估算成本降了 **72.1%**。

### 一、考察点与真实源码映射

同时命中大厂高频两道压轴题：**超长上下文压缩触发与防失忆** + **Prompt Cache 工程化降本**。

- **两阶段精确预算组装**：`keeper/context_engine/assembler.py` 中 `ContextAssembler.assemble()` 先并行执行 Phase A 构建不变的 `system_prefix`（seg1–5），构造携带运行时上下文的 `user_msg`（落盘前剥离动态时间），再将 `AssembledPrefix(system_prefix, user_msg, tool_defs)` 传入 Phase B 的 `CuratorSegmentBuilder`。
- **快慢路径 + 归档 + 兜底**：
  - `keeper/context_engine/segments/curator.py` 中 `CuratorSegmentBuilder.build()` 计算历史估算 Token；未超阈值走快路径，超阈值进入受 `max_steps` 与超时约束的慢路径，通过 `CuratorArchiveStore.archive_messages()` 将淘汰消息无损归档到磁盘，并用 `CuratorUpdateWorkingStateTool` 维护极短 `working_state`（Segment 6 挂在 System 末尾）；若超时或候选计划不合法，则走 `CuratorAssembler.fallback_plan()` 确定性回退。
  - 若 Provider 网关仍报窗口溢出，`keeper/agent/loop/main.py` 中 `AgentLoop._run_agent_loop()` 会捕获 `cls_.should_compress` 并调用 `_emergency_shrink(messages)` 就地省略旧工具大输出重试（受 `_MAX_COMPRESS_RETRIES` 限制）。
- **协议级成对裁剪**：`keeper/context_engine/history_trimmer.py` 中 `HistoryTrimmer.canonical_ids()` 做 `tool_calls ↔ tool_result` 双向闭包并裁掉首个 `user` 之前的孤立片段；`structural_errors()` 校验无 dangling call / orphan result；`trim()` 跳过 `protected_ids` 按整 Turn 组淘汰最低优先级历史。
- **多厂商 Prompt Cache 适配**：`keeper/call_efficiency/cache.py` 中 `cache_capability()` 自动识别 `PROVIDER_AUTOMATIC`（DeepSeek/OpenAI，调用 `strip_cache_control()` 剥离非法字段吃满服务端自动前缀缓存）与 `ANTHROPIC_EXPLICIT`（调用 `apply_anthropic_cache_plan()` 放置最多 4 个 `ephemeral` 断点：工具定义末尾、系统消息末尾、非系统消息尾部 2 条）。

### 二、底层实现与核心流程图

```mermaid
flowchart TB
    Start["Turn 开始"] --> PA["Phase A 并发构建稳态前缀<br/>Identity / Bootstrap / Memory / ActiveSkills / Skills"]
    PA --> User["_build_user 拼接动态时间/渠道<br/>(持久化前剥离, 不污染前缀)"]
    User --> Budget["计算历史预算<br/>Window - ReservedOutput - ToolDefs - PhaseA"]
    Budget --> Check{"历史估算 >= 触发阈值<br/>(60% / 75%)?"}
    Check -->|否: Fast Path| Pass["原样透传历史"]
    Check -->|是: Slow Path| Cur["Curator 归档 + 更新 WorkingState"]
    Cur --> Val{"CuratorAssembler.validate_candidate<br/>+ HistoryTrimmer.structural_errors?"}
    Val -->|超时/非法| Fallback["fallback_plan + HistoryTrimmer.trim<br/>保护头部 + 成对删 tool_calls/result"]
    Val -->|合法| Keep["组装 [system+seg6, *history, user]"]
    Pass --> Cache
    Fallback --> Cache
    Keep --> Cache["cache_capability 多厂商缓存规划<br/>Anthropic 4断点 / DeepSeek 自动剥离"]
    Cache --> API["LLM API 调用"]
    API -->|网关报超窗 should_compress| Shrink["_emergency_shrink 就地收缩旧工具输出重试"]
    Shrink --> API
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | 两阶段精确扣减预算组装；快慢路径分层归档 + `HistoryTrimmer` 成对闭包防 400；`_emergency_shrink` 网关超窗兜底；多厂商 Prompt Cache 协议适配（**真实 DeepSeek API 36 组配对 / 504 次调用**验证单任务估算成本下降 **72.1%**，两组均 36/36 通过）。 |
| **当前缺陷** | 触发慢路径 Curator 整理会改写 `*history` 列表并更新 Segment 6，必然导致该轮之后前缀缓存短暂重算（属于“长会话超窗止血”与“缓存复用”之间的固有权衡）；本地 token 估算在多语言混合代码场景下仍有小幅误差，依赖 `_emergency_shrink` 兜底。 |
| **未实现** | 针对图像/音频等多模态 Token 预算的精细化分级降采样裁剪（当前以文本与代码工具输出为主）；按业务重要性自动学习保护权重的在线策略。 |
| **可优化演进方向** | 引入“延迟压缩+批处理窗口”（如攒够 15%~20% 历史再一次性压缩，减少高频破坏 Prompt Cache 频率）；对超长终端输出默认落地为临时文件路径 + 摘要预览（Tool Output Offloading），大幅推迟触达压缩阈值。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“如果接入了几十个外部 MCP 工具，开启‘按需搜工具’来省工具定义的 Token，搜到新工具后塞进工具列表，不会直接把第 1 个工具缓存断点打坏吗？”*

**应对思路**：如果直接往 `tools` 数组里动态增删 schema 确实会立刻击穿第 1 个工具缓存断点。所以 Keeper 绕开了这个坑：开启渐进式工具披露时，发给模型的原生 `tools` 列表严格锁死为“核心常驻工具 + 搜索工具 + 转发调用工具”不变；冷门工具放在本地 BM25 索引里，检索出的 schema 作为普通 `tool_result` 追加在对话尾部，再通过转发工具调用，保住前缀缓存。不过离线质量门控实测发现普通工具量下开启虽省 92.9% 工具定义 Token，但通过率微降、延迟升高，因此**工具按需披露默认关闭**（注意区分：**Local Skill 按名按需读取是默认开启的**）。

**面试官追问 2（真实压力追问 — 百度一面 XHS-016）**：*“做上下文压缩这个动作，和 Prompt Cache 缓存命中率之间其实有矛盾，你工程上怎么平衡？”*

**应对思路**：非常敏锐——只要修改了历史前缀（比如每轮都滑动删掉最旧一条消息），服务端 Prefix Cache 就会每轮全部失效，反而比不压缩更贵！工程上有三条平衡原则：① **尽量晚触发、低频大块压缩**：设置 60%/75% 高水位阈值，低于阈值走 Fast Path 严格 append-only，连续十几轮吃满缓存；一旦触发则一次性归档大段低相关历史，换取后续多轮重新稳定命中缓存。② **动静分离**：不变的 System Prefix（Phase A）和 Tools 定义永远排最前，动态 Working State 放在 System 末尾（Segment 6），实时时间放 User 消息且落盘剥离。③ **先压单条大输出、少动历史结构**：单条超长测试日志先头尾截断，从源头延缓触发全局压缩。

---

## K-09. 做 Agent 优化经常出现“省了一堆 Token 其实变笨了”，你怎么用评测证明架构真有效？线上工单报错卡住怎么查？

- **来源类型**：`项目衍生题` | **题型**：`工程实践题` | **难度**：`进阶` | **独立面经频次**：`0` 篇
- **Keeper 源码定位**：`benchmarks/keeperbench/harness.py`、`keeper/tracing/trace.py`、`keeper/orchestrator/store.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 我专门搭了离线对比评测来避免凭感觉调优。每次跑实验前先把题目、配置和验证规则锁定防中途改参数，跑挂的试验必须留在分母里不准挑好的报；判断优化成不成立时，把‘跑没跑完、数据干不干净、能不能算正向优化’分开核查，硬规矩是**质量必须不掉**（通过率不能降、乱调工具不能涨），省钱看的是**‘每修好一个任务总共花多少钱’**。比如之前测‘按需隐藏冷门工具’，虽然工具定义 Token 一下省了 **92.9%**，但因为多出搜工具回合导致通过率略降、耗时变长，直接被质量门槛拦下来不默认开启。
排查问题靠双层记录：控制面有 SQLite 审计表，执行面有全链路脱敏 Tracing 与本地可视化看板（本地轻量顺序追加写日志，落盘前统一屏蔽密钥，1,000 组对比测得额外耗时 P95 只有 **2.25ms**）。研发调优和排障时按三步两分钟就能锁死根因：先查工单详情看状态、阻塞原因和单测退出码；路由或权限异常去查收件箱审计记录；模型失忆、缓存突然失活或工具慢，直接按会话号打开本地可视化看板，对照相邻两轮实际拼出来的系统前缀、历史消息、工具耗时与缓存读写用量一眼锁死。

### 一、考察点与真实源码映射

考察是否具备**数据驱动的 Agent Eval 工程方法论**（防止“省 Token 但降智”的假优化），以及**生产级可观测与排障分层设计**。

- **防作弊/防刷榜 Eval Harness**：`benchmarks/keeperbench/harness.py` 中 `run()` → `_run_comparison_block()` → `_execute_trial()` → `_write_trial_and_pair_summaries()`：
  - 配对对照（Control vs Treatment）使用同一冻结题集与验证规则；跑挂/超时的 trial 强制留在分母，禁止剔除坏样本；
  - 将“运行完整性（跑没跑完）”“数据有效性（缓存/工具证据是否干净）”与“质量门控（通过率不降 + 按成功任务均摊的真实成本下降）”分离核查。
- **低开销全链路 Tracing**：`keeper/tracing/trace.py` 中：
  - `@trace.instrument("keeper.event" / "keeper.router" / "keeper.verifier" / "keeper.watchdog")` 与 `span()` 上下文管理器通过 `contextvars` 自动构建父子 Span 树，跨异步边界由 `attach()` 续接原 `trace_id`；
  - 所有公开 Span 操作（`set`、`artifact`、`event`、`error`、`checkpoint`、`cancel`）严格 **no-throw**，禁用或写入失败静默降级 `_NoopSpan`，确保观测系统绝不反杀主业务；1,000 组对比实测额外耗时 P95 为 **2.25ms**。
- **控制面与观测面解耦**：`keeper/orchestrator/store.py` 负责工单状态、策略审计与版本化 Artifact（恢复唯一事实源）；Tracing JSONL 只负责深度性能/上下文排障，丢日志零影响恢复。

### 二、底层实现与核心流程图

```mermaid
flowchart TB
    subgraph Eval["KeeperBench 配对门控评测 (harness.py)"]
        Spec["冻结题集 + 配置 + 验证脚本"] --> Pair["_run_comparison_block<br/>Control vs Treatment 配对运行"]
        Pair --> Raw["保留全部 Trial (含超时/失败在分母)"]
        Raw --> Gate{"三层门控核查<br/>1.完整性 2.证据洁净度 3.质量不降 & 单成功成本降"}
        Gate -->|不通过 e.g. 工具按需披露| Reject["拒绝默认开启<br/>(省92.9%定义Token但通过率微降)"]
        Gate -->|通过 e.g. Prompt Cache| Ship["合入默认配置<br/>(真实API 504次调用降本72.1%)"]
    end

    subgraph Debug["线上工单排障三步定位"]
        S1["1. 查 SQLite 工单表<br/>status / blocked_reason / verifier exit_code"] --> S2["2. 查入站与策略审计表<br/>admission_verdict / policy_action"]
        S2 --> S3["3. 按 session_key 查 Trace Span 树<br/>对比相邻两轮 System前缀 / History / Cache Read / Tool耗时"]
    end
```

### 三、工程边界矩阵

| 维度 | 当前状态与诚实口径 |
| :--- | :--- |
| **已实现** | `benchmarks/keeperbench/harness.py` 配对实验框架与三层门控；`keeper/tracing/trace.py` 全链路脱敏追踪（P95 2.25ms 额外开销）；SQLite 审计表与 Tracing 严格解耦；基于评测结果真实否决了“工具按需披露默认开启”。 |
| **当前缺陷** | Tracing 当前以本地顺序追加 JSONL 文件为主，海量历史 Trace 缺乏远程集中索引与 SQL/全文聚合检索；CI 尚未接入每日定时真实 LLM 回归跑批（主要依赖离线确定性测试 + 手动触发真实 API 评测）。 |
| **未实现** | OpenTelemetry (OTLP) 标准 Exporter 对接企业 APM（如 Jaeger / Langfuse / SLS）；自动 Badcase 聚簇分析与在线灰度 A/B 流量分流。 |
| **可优化演进方向** | 为 `keeper/tracing` 增加可插拔 OTLP Sink 对接集中式观测平台；建立“PR 必跑离线确定性门禁 + 夜间低成本真实 LLM Golden Set 回归”的双轨评测体系（见 K-20）。 |

### 四、高频连续追问与应对

**面试官追问 1（原题）**：*“如果服务断电崩溃瞬间，最后一条 Tracing 日志没来得及写到硬盘丢了，会影响工单崩溃恢复吗？”*

**应对思路**：完全不影响。架构上严格遵循 **“观测流与业务状态源分离”**：`keeper/tracing/trace.py` 明确声明优先保证不拖垮主流程（no-throw，不承诺强持久化），而重启恢复 100% 读取 `OrchestratorStore` 的 SQLite WAL 事务表（工单状态、有效约束、Artifact 路径），丢一条 Trace 最多看不到崩溃前最后一步的毫秒耗时，不影响 5/5 孤儿工单恢复。

**面试官追问 2（真实压力追问 — 美团 / 网易互娱）**：*“你们的 Tracing 用本地 JSONL 文件存，跑久了日志几十 GB 怎么排查？怎么防止大段工具输出把磁盘打满或把 API Key 写进日志？”*

**应对思路**：三层防护：① **脱敏**：Tracing 落盘前经过统一敏感字段屏蔽（API Key / Token / Authorization Header 掩码），且 `WorkerPool._action()` 在心跳中不存命令正文和长文本，只存路径或参数哈希；② **截断与外置 Artifact**：Span 属性对长文本做限长摘要（如 `_snippet` / 200 字符预览），大块 Prompt/Diff 作为独立按轮 Artifact 存放，避免单条 JSONL 膨胀到 MB 级；③ **演进短板坦诚说明**：当前单机版缺乏自动按天轮转归档与 ES/ClickHouse 索引，生产集群化必须接入 OTLP + 日志轮转保留策略（如热数据 7 天 + 冷存 OSS）。

---
