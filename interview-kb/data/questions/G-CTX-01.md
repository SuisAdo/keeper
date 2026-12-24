---
id: G-CTX-01
tier1: general
project_id: null
module: 04-context-engineering
subtopic: Context Engineering 本质与大窗口预算治理
qtype: 底层原理题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-005
  company: 字节跳动
  role: Agent开发
  round: 二面
  original_phrasing: "上下文压缩策略是什么？"
- note_id: XHS-016
  company: 百度
  role: Agent开发
  round: 一面
  original_phrasing: "用 LLM 做压缩，除了这种方式之外还有别的吗"
- note_id: XHS-021
  company: 字节跳动
  role: AI Agent后端
  round: 一面/二面/三面汇总
  original_phrasing: "超长上下文冗余怎么优化处理；ReAct 推理机制原理与落地细节。"
- note_id: XHS-023
  company: 小红书
  role: AI Coding方向
  round: 一面
  original_phrasing: "目前有哪些主流的上下文摘要与压缩策略？"
- note_id: XHS-032
  company: 携程
  role: Agent开发
  round: 一面
  original_phrasing: "context engineering 和 prompt engineering 的区别"
chains:
- chain-context-memory
keeper_status: 已实现
keeper_refs:
- path: keeper/context_engine/assembler.py
  note: 两阶段上下文组装与前缀稳定性治理
- path: keeper/context_engine/curator.py
  note: 基于精确 Token 预算的快慢路径归档与整理
- path: keeper/context_engine/history_trimmer.py
  note: 确定性预算裁剪器
tags:
- Context Engineering
- Prompt Engineering
- 上下文腐烂
- 预算治理
- 上下文压缩
title: "Context Engineering 与 Prompt Engineering 的本质区别是什么？百万 Token 大窗口时代为何仍必须做上下文压缩与预算治理？"
oral_script: |-
  先回答第一个区别：**Prompt Engineering 关注的是“怎么把一句话/一段静态指令写好”（单轮、静态、文本技巧层），而 Context Engineering 关注的是“在多轮动态执行过程中，如何用有限的 Token 预算，把最恰当的系统指令、工具定义、记忆、外部检索和历史轨迹精准组装进模型窗口，并动态清理噪声”（多轮、动态、系统工程层）**。形象地说，Prompt Engineering 是在“写好考题”，而 Context Engineering 是在“为大模型打造一套操作系统级的内存管理机制（分配、分页、换入换出与缓存）”。

  再回答第二个高频拷打：**“现在模型都支持 128K 甚至 1M Token 窗口了，全塞进去不行吗？为什么还必须压缩？”**
  工程实践和评测明确证明，大窗口绝不等于“随便塞”，必须治理的原因有四个硬约束：
  1. **Context Rot（上下文腐烂 / 注意力稀释）**：Transformer 的自注意力本质上要在所有 Token 间分配权重，一旦塞进几万字无关日志、过时代码、冲突的旧需求，模型会出现“Lost in the Middle（中间迷失）”，指令遵循率、工具选型准确率和推理质量会**远在窗口塞满前就断崖式下跌**；
  2. **成本呈平方级增长**：一个 20 步的 Agent 任务，如果不裁剪每步膨胀的观察结果，累积输入 Token 会达到数百万级，即便有缓存也吃不消；
  3. **TTFT（首字延迟）飙升**：Prefill 计算量随上下文长度线性到超线性增长，500K 输入光首字响应就要等十几秒，交互体验彻底崩坏；
  4. **上下文污染（Context Poisoning）**：早期试错的错误假设、用户后来撤回的旧要求如果原样留在窗口里，会持续诱导模型走歪。

  所以真正的治理不是“等撞窗了才做一次性大摘要”，而是**精确 Token 预算模型 + 分层治理策略**：静默保留稳定前缀保缓存、高信噪比动态内容按需注入（Skill/工具/检索渐进加载）、工具大输出入场即头尾截断、低相关历史归档外置而非全量塞窗口。
---

### 一、考察点

1. **范式升级认知**：能否从“静态写提示词”跃迁到“把 Context Window 当作受限 RAM 进行动态内存管理”的系统工程视角。
2. **反直觉追问应答**：面对“1M 窗口时代压缩是不是过时了”的灵魂拷问，能否从 **注意力信噪比（Context Rot）、成本、Prefill 延迟、冲突污染** 四个维度给出硬核论据。
3. **非 LLM 压缩手段掌握度**：除了“让 LLM 做摘要”，是否熟悉纯规则截断、外置归档引用（Offloading）、工具按需披露、结构化状态替代冗长对话等低成本、确定性压缩手段。

---

### 二、核心概念与设计动机

如果把 LLM 比作 CPU，**Context Window 就是 CPU 的 L1/RAM 工作内存**。早期的 Prompt Engineering 只需要关心单次调用里如何措辞（角色设定、Few-shot、CoT 提示）；但在长程 Agent 任务中，每一次工具调用、每一次检索、每一次多轮追问都会往这块有限的“工作内存”里灌入新字节。

实验与线上生产数据共同揭示了 **Context Rot（上下文腐烂）现象**：
- **标称窗口 ≠ 有效推理窗口**：很多标称 128K/1M 的模型，做“大海捞针”简单召回能过，但做**多跳推理、严格遵循 10 条约束、从 40 个工具里精准选参**时，上下文一旦超过 30K~60K 且混杂大量噪声，准确率就会显著下滑。
- **冗余噪声的边际伤害是负的**：多塞 2 万字无关日志，不仅白花钱，还会主动稀释掉前面关键系统约束和用户核心目标的注意力权重。

因此，Context Engineering 的核心目标是：**在每一步推理前，以最小的有效 Token 集合，最大化模型做出正确决策的信息信噪比，同时兼顾 Prompt Cache 复用率**。

---

### 三、底层实现原理

Context Engineering 将整个上下文窗口划分为**固定静态区、按需注入区、滚动工作区与输出预留区**，并通过“精确预算公式 + 四大治理原语（Write / Select / Compress / Isolate）”进行动态调度：

```mermaid
flowchart TB
    Total["模型总窗口 Total Window (如 128K)"] --> Split["精确预算切分"]

    Split --> R1["1. 固定预留区\nMax Output Tokens (如 4096~8192)"]
    Split --> R2["2. 静态稳定前缀区 (锁死保 Prompt Cache)\nSystem Identity + 固定核心 Tool Schemas"]
    Split --> R3["3. 动态状态与按需注入区\nActive Skills + 工作状态摘要 + 结构化约束账本"]
    Split --> R4["4. 滚动对话与观察预算区\nAvailable History = Total - R1 - R2 - R3"]

    R4 --> Check{"当前历史 Token >= 触发阈值 (如 60%~75%)?"}
    Check -- "否 (快路径)" --> Pass["原样透传 (100% 吃满历史前缀缓存)"]
    Check -- "是 (慢路径治理)" --> Ops["分层治理原语"]

    Ops --> O1["Offload 外置归档: 超大文件/旧回合存盘仅留指针"]
    Ops --> O2["Trim 确定性截断: 工具输出留头尾 + 成对淘汰旧组"]
    Ops --> O3["Compact 结构化摘要: 保留目标/约束/失败结论"]
    Ops --> O4["Isolate 隔离执行: 脏探索交给 SubAgent 只回摘要"]
```

**除 LLM 摘要之外的五大非 LLM 上下文压缩/治理策略**（回应百度高频追问）：
1. **入场确定性截断（Head/Tail Truncation）**：对超长工具输出（单测日志、SQL 全表）在进入上下文前直接代码截断，0 LLM 成本。
2. **外置文件系统/存储引用（Context Offloading）**：把 50KB 的搜索结果或 API 响应写到临时文件/对象存储，上下文里只放 `artifact_path + 前 20 行预览 + 行数`，模型需要哪段再按行号精准 `read_file`。
3. **工具结果观测屏蔽（Observation Masking）**：将 5 轮以前已经消化完毕的旧 `tool` 正文替换为极短占位符（如 `[omitted: 8420 chars from grep_logs]`），保留调用结构与结论，实测在很多 Coding Benchmark 上效果媲美甚至优于 LLM 摘要且零延迟。
4. **结构化状态替换冗长过程（State Ledger）**：把多轮讨价还价的原始对话提炼成几行结构化 JSON/Markdown 状态（如当前活跃约束、已改文件清单），避免反复塞原始聊天记录。
5. **SubAgent 上下文隔离（Context Isolation）**：把需要读 30 个文件、试错 15 轮的脏调研丢给独立 SubAgent，主 Agent 窗口只接收最终 500 字调研报告。

---

### 四、具体业务实例推演

以 **“多轮 Coding Agent 修复一个微服务内存泄漏问题”** 为例，对比“不治理硬塞大窗口”与“Context Engineering 预算治理”：

- **硬塞 200K 大窗口方案**：
  - 每次 `grep` 和 `mvn test` 原文塞进历史，第 12 步上下文涨到 140K Token；
  - 第 2 步用户说过“不能升级 Netty 大版本，只修连接池泄漏”，但该约束埋在 120K 噪声中间，模型在第 14 步“失忆”，直接顺手升级了 Netty 版本；
  - 20 步累计消耗超过 180 万输入 Token，单次 Prefill 等待 8 秒以上。
- **Context Engineering 治理方案（以 Keeper 架构为例）**：
  - **两阶段组装**（`keeper/context_engine/assembler.py`）：阶段一固定 5 项稳定前缀不动以保住缓存，动态时间戳等放入用户消息且落盘前剥离；
  - **精确预算公式**：`Available_History = Model_Window - Max_Output - Tool_Schemas - Stable_System_Prefix`；
  - **快慢双路径**（`keeper/context_engine/curator.py`）：低于阈值（默认配置 60%，通用预算模型 75%）走快路径直接透传保缓存；达到阈值时把早期低相关回合无损归档到按日磁盘文件，系统末尾挂载精简工作状态，并由 `history_trimmer.py` 做确定性兜底裁剪；
  - **约束外置**：用户“禁止升级 Netty”存入独立结构化约束账本，永远不随旧历史被稀释或裁掉。

---

### 五、方案对比与设计取舍

| 维度 | Prompt Engineering | Context Engineering |
| :--- | :--- | :--- |
| **核心对象** | 单条指令文案、角色设定、Few-shot 样例 | 整个窗口内所有动态信息源（历史、工具、记忆、检索、状态） |
| **时间维度** | 静态、编译期编写为主 | 动态、每轮运行期实时计算预算与装配 |
| **核心手段** | 措辞优化、思维链提示、输出格式模板 | 预算分配、缓存前缀锁定、Offloading、截断、归档、SubAgent 隔离 |
| **解决的痛点** | 模型听不懂需求、输出格式不规范 | 长程失忆、Context Rot、Token 爆炸、Prompt Cache 击穿 |
| **工程归属** | 偏算法/业务调优 | 偏系统架构与 Runtime 基础设施 |

| 压缩策略 | 成本与延迟 | 信息保真度 | 对 Prompt Cache 影响 | 适用时机 |
| :--- | :--- | :--- | :--- | :--- |
| **头尾规则截断** | 0 成本、0ms | 高（报错/退出码多在头尾） | 无（入场即定型，不改历史） | 每次工具返回入场前必做 |
| **外置归档（Offload）** | 极低 | 极高（原文无损可随时回查） | 仅写入指针，稳定友好 | 超大文件、检索大结果集 |
| **Observation Masking** | 0 LLM 成本 | 高（保留动作轨迹与近期现场） | 改写旧历史会触发一次重算 | 需大幅减负且不愿花摘要钱时 |
| **LLM 结构化摘要** | 中（可用小模型） | 中高（存在摘要失真风险） | 压缩触发当轮会失效一次前缀 | 触达高水位阈值（60%~75%）批量归档 |
| **SubAgent 隔离** | 独立消耗子上下文 | 高（主窗口零污染） | 主 Agent 前缀完全不受污染 | 深搜、代码调研、批量文档阅读 |

---

### 六、工程实现

下面用 Java 实现一个精确的 **上下文预算计算器与分层压缩策略调度器**：

```java
public class ContextBudgetManager {
    private final TokenEstimator estimator;
    private final double slowPathRatio; // 例如 0.70，低于此水位走快路径保缓存

    public BudgetPlan plan(int modelWindow, int maxOutputTokens,
                           PromptPrefix stablePrefix, List<ChatMessage> history) {
        int fixedCost = maxOutputTokens
            + estimator.count(stablePrefix.systemPrompt())
            + estimator.count(stablePrefix.toolSchemas());
        int availableHistory = Math.max(2048, modelWindow - fixedCost);
        int currentHistoryTokens = estimator.countMessages(history);

        // 1. 快路径：未达水位线，绝不轻易篡改历史，保住最大 Prompt Cache 命中率
        if (currentHistoryTokens < availableHistory * slowPathRatio) {
            return BudgetPlan.fastPath(history, availableHistory - currentHistoryTokens);
        }

        // 2. 慢路径 Level 1：确定性 Observation Masking（先脱去早期已消化的超长工具正文，0 LLM 成本）
        List<ChatMessage> masked = maskOldToolObservations(history, /*keepRecentTurns=*/ 4);
        if (estimator.countMessages(masked) < availableHistory * 0.80) {
            return BudgetPlan.masked(masked);
        }

        // 3. 慢路径 Level 2：归档早期低相关回合到外部存储 + 小模型提炼结构化工作摘要 + 成对裁剪兜底
        return BudgetPlan.compactAndArchive(history, availableHistory);
    }

    private List<ChatMessage> maskOldToolObservations(List<ChatMessage> history, int keepRecentTurns) {
        int cutoffIdx = findRecentTurnStartIndex(history, keepRecentTurns);
        List<ChatMessage> out = new ArrayList<>(history.size());
        for (int i = 0; i < history.size(); i++) {
            ChatMessage m = history.get(i);
            if (i < cutoffIdx && m.isToolRole() && m.content().length() > 600) {
                out.add(m.withContent("[archived tool output: " + m.content().length()
                    + " chars, artifact_id=" + m.artifactId() + "]"));
            } else {
                out.add(m);
            }
        }
        return out;
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：按“固定对话轮数（如保留最近 10 轮）”做压缩**
   - **问题**：闲聊 10 轮可能只有 800 Token，而跑 2 轮单测日志就能直接吃掉 40,000 Token；按轮数既可能过早丢信息，也可能来不及压就报 400。
   - **正确做法**：必须以 **精确 Token 预算水位** 为准，而非轮数。
2. **避坑二：每轮都悄悄改一下前面历史来做“微压缩”**
   - **问题**：看似省了几百 Token，实际每一轮都打穿服务端 Prompt Cache 前缀，导致计费暴涨 3~5 倍（典型的“越省越贵”）。
   - **正确做法**：**设迟滞水位（Hysteresis）**——平时只追加不动历史吃满缓存，撞到 65%~75% 水位才一次性批量压缩到 35%~40%，压缩后再连续多轮享受缓存。
3. **避坑三：迷信“单靠 LLM 摘要就能解决一切”**
   - **问题**：LLM 摘要不仅花钱花时间，还容易把精确的文件路径、错误行号、数字 ID 改写失真。
   - **正确做法**：确定性手段（入场截断、外置引用、Observation Masking、结构化账本）打头阵，LLM 摘要做补充。

---

### 八、连续追问与延伸

1. **追问 1**：真正触发上下文压缩时，具体应该保留哪些信息、丢弃哪些内容？如何保证 `tool_call` 和 `tool_result` 成对不被切断，以及工具试错轨迹不丢失？（→ 详见 `G-CTX-02`）
2. **追问 2**：压缩完了，怎么量化评估摘要没有遗漏影响决策的关键信息？压缩触发频率和 Prompt/KV Cache 失效到底怎么算账权衡？（→ 详见 `G-CTX-03`）
3. **追问 3**：把旧对话压掉后，跨会话需要长期记住的用户偏好和项目规范应该放哪里？（→ 详见 `G-MEM-01`）
