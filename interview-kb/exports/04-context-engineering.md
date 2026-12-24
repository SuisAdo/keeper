# 04. Context Engineering 上下文工程

## G-CTX-01. Context Engineering 与 Prompt Engineering 的本质区别是什么？百万 Token 大窗口时代为何仍必须做上下文压缩与预算治理？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`进阶` | **独立面经频次**：`13` 篇（华为（2012实验室）, 字节跳动, 小红书, 快手, 携程, 智谱, 百度, 美团, 腾讯（WXG））
- **Keeper 源码定位**：`keeper/context_engine/assembler.py`、`keeper/context_engine/curator.py`、`keeper/context_engine/history_trimmer.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 先回答第一个区别：**Prompt Engineering 关注的是“怎么把一句话/一段静态指令写好”（单轮、静态、文本技巧层），而 Context Engineering 关注的是“在多轮动态执行过程中，如何用有限的 Token 预算，把最恰当的系统指令、工具定义、记忆、外部检索和历史轨迹精准组装进模型窗口，并动态清理噪声”（多轮、动态、系统工程层）**。形象地说，Prompt Engineering 是在“写好考题”，而 Context Engineering 是在“为大模型打造一套操作系统级的内存管理机制（分配、分页、换入换出与缓存）”。

再回答第二个高频拷打：**“现在模型都支持 128K 甚至 1M Token 窗口了，全塞进去不行吗？为什么还必须压缩？”**
工程实践和评测明确证明，大窗口绝不等于“随便塞”，必须治理的原因有四个硬约束：
1. **Context Rot（上下文腐烂 / 注意力稀释）**：Transformer 的自注意力本质上要在所有 Token 间分配权重，一旦塞进几万字无关日志、过时代码、冲突的旧需求，模型会出现“Lost in the Middle（中间迷失）”，指令遵循率、工具选型准确率和推理质量会**远在窗口塞满前就断崖式下跌**；
2. **成本呈平方级增长**：一个 20 步的 Agent 任务，如果不裁剪每步膨胀的观察结果，累积输入 Token 会达到数百万级，即便有缓存也吃不消；
3. **TTFT（首字延迟）飙升**：Prefill 计算量随上下文长度线性到超线性增长，500K 输入光首字响应就要等十几秒，交互体验彻底崩坏；
4. **上下文污染（Context Poisoning）**：早期试错的错误假设、用户后来撤回的旧要求如果原样留在窗口里，会持续诱导模型走歪。

所以真正的治理不是“等撞窗了才做一次性大摘要”，而是**精确 Token 预算模型 + 分层治理策略**：静默保留稳定前缀保缓存、高信噪比动态内容按需注入（Skill/工具/检索渐进加载）、工具大输出入场即头尾截断、低相关历史归档外置而非全量塞窗口。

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

---

## G-CTX-02. 上下文压缩时应该保留哪些信息、丢弃哪些内容？如何保证 tool_call 与 tool_result 成对不被切断且工具失败轨迹不丢？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`10` 篇（字节跳动（抖音）, 小红书, 月之暗面（Kimi）, 淘天（阿里）, 百度, 网易互娱, 腾讯元宝, 通义千问（阿里））
- **Keeper 源码定位**：`keeper/context_engine/history_trimmer.py`、`keeper/context_engine/curator.py`、`keeper/orchestrator/store.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 上下文压缩绝不能用“一刀切滑动窗口”或“裸写一句请帮我总结一下”，否则必然踩中四个线上大坑：**破坏 `tool_call/tool_result` 配对报 API 400、忘掉最早的硬约束、把失败试错删干净导致下一轮重复踩坑、以及把精确数字/路径摘要失真**。

我按**“信息分层分级 + 原子单元成对裁剪 + 负向经验摘要保留”**三套机制来做：
第一，**保留与丢弃的优先级分级**：
- **永不丢弃（Pinned / 外置保底）**：用户的初始目标、最新生效的硬约束（存在独立结构化约束账本里，冲突时覆盖旧值只留最新）、精确事实锚点（订单号、文件路径、行号、API 错误码、已修改文件清单，禁止模糊改写）以及最近 2~4 轮完整热现场；
- **提炼保留（转为结构化工作状态）**：关键中间结论，尤其是**失败试错轨迹（Negative Trace）**——比如百度面经问的“调 A/B/C 失败、调 E 成功”，绝不能把失败全删干净，必须把“已排除路径：A 报权限不足、B 缺字段、C 超时，有效路径：E”写入结构化 `tried_and_failed` 槽位，否则下一轮模型会反复再去调 A/B/C；
- **优先裁掉或外置归档**：冗长的原始工具输出（几万字日志、大段已读源码）、早期寒暄/重复探索过程、已过时的旧版文件快照；如果是**多模态上下文**（文本 + 图片 + 视频帧 + 工具日志），优先降级或裁掉**早期高 Token 密度的非活跃视觉帧/原始大图**（转为简洁文字描述 + 图片 URI），其次裁掉旧工具长文本，最后才动核心文本指令。

第二，**如何保证 `tool_call` 与 `tool_result` 绝对不被切断**？绝不能按单条 message 下标裁，而是在代码层先把历史切分成**不可分割的原子组（Atomic Turn / Tool Group）**——一条 `assistant(tool_calls=[c1,c2])` 及其后续所有匹配的 `tool(call_id=c1/c2)` 必须绑定为同一个原子块，**要留全留、要删全删**；裁剪完再跑一遍结构一致性校验（检查无孤立 `tool`、无未闭合 `tool_calls`、且开头合法），像 Keeper 的 `history_trimmer.py` 就是用这种确定性原子组裁剪彻底杜绝 400。

### 一、考察点

1. **信息分级与事实保真**：是否区分“过程噪声”与“不可失真的硬事实（ID/路径/数字/约束）”，避免摘要把精确事实揉成糊涂账。
2. **工具失败轨迹（Negative Evidence）意识**：能否直击痛点——把失败尝试直接删光会让 Agent “健忘并原地重试”，必须把失败原因浓缩为“避坑清单”。
3. **API 协议级工程严谨度**：是否写过真实的成对裁剪算法，处理过 `assistant` 带多个并发 `tool_calls`、`tool` 乱序或孤立消息导致 OpenAI/Anthropic 报 400 的问题。
4. **多模态预算排序思维**：面对图文混合超窗（Kimi 高频题），能否按“Token 密度 × 当前任务相关性 × 可重建性”排定裁剪顺序。

---

### 二、核心概念与设计动机

主流 LLM API（OpenAI、Anthropic、DeepSeek、Gemini）对消息序列有严格的协议约束：
- 每条包含 `tool_calls` 的 `assistant` 消息，后面必须紧跟对应每一个 `tool_call_id` 的 `tool` 消息；
- 不能存在没有前导 `assistant(tool_calls)` 的孤立 `tool` 消息。

如果按 `messages[-20:]` 简单切片，哪怕刚好切在 `assistant(tool_calls)` 和 `tool` 中间，下一轮请求就会立刻触发 `HTTP 400 InvalidRequestError`。另一方面，如果在压缩时只追求“短”而采用自由文本摘要，还会引发三类致命业务事故：
1. **事实漂移**：把 `user_id=104928`、`src/auth/jwt.py:L142` 摘要成“某用户的鉴权文件”，模型后续直接编造路径；
2. **负向记忆丢失**：删掉“已尝试方案 A/B 均报错”的记录，模型在新一轮再次盲目尝试 A/B，陷入跨轮死循环；
3. **多模态撑爆**：1 张高分辨率截图就能吃掉 1,000~2,000 Token，10 张早期操作截图如果不降级成文字描述，瞬间吞光整个对话窗口。

---

### 三、底层实现原理

完整的 **原子分组 + 优先级评分 + 结构化事实/失败槽位保护** 流程如下：

```mermaid
flowchart TD
    Hist["原始 Messages 序列"] --> Group["Step 1: 确定性原子分组 (Atomic Grouping)"]
    Group --> G1["Group 0: 头部锚点 (首轮目标) -> Pinned"]
    Group --> G2["Group 1..k: 早期探索组 (Assistant + 全量配对 Tool)"]
    Group --> G3["Group k+1..n: 最近热窗口 (近 2-4 轮) -> Protected"]

    G2 --> Extract["Step 2: 结构化抽取 (强制分槽防失真)"]
    Extract --> Slot1["Hard Facts 槽位: 精确 ID / 路径 / 行号 / 版本 (原样拷贝)"]
    Extract --> Slot2["Constraints 槽位: 生效需求与改口 (新覆盖旧)"]
    Extract --> Slot3["Negative Trace 槽位: 失败工具 + 报错原因 + 有效替代方案"]
    Extract --> Slot4["Artifacts 槽位: 归档文件/图片 URI 指针 (无损可回查)"]

    G2 --> Prune["Step 3: 按优先级整组淘汰/降级"]
    Prune --> Rule["淘汰顺序: 1.早期高耗图/视频帧(转文字) -> 2.早期已消化工具组 -> 3.普通旧对话"]
    Rule --> Verify{"Step 4: 结构校验器 (Structural Validator)"}
    Verify -- "检查无孤立 tool / 无悬空 tool_calls / Token <= 预算" --> Out["输出合法精简 Context"]
```

**四个关键机制拆解**：
1. **强制分槽摘要（Schema-enforced Compaction）**：绝不让模型写散文摘要，必须按固定 JSON/Markdown 模板输出：
   - `goal`: 原始最终目标；
   - `active_constraints`: 当前生效的硬限制（明确标注已作废的旧要求）；
   - `verified_facts`: 精确实体键值表（文件路径、订单号、接口名、版本号，要求 verbatim 逐字保留）；
   - `tried_and_failed`: **专门保护失败轨迹**，格式为 `[工具名/参数摘要] -> [失败原因] -> [结论：不再重试或需先满足条件 X]`；
   - `completed_actions` & `next_pending`: 已完成与待办步骤。
2. **多模态上下文裁剪排序（Kimi 高频题）**：
   - 计算“信息性价比 = 相关性 / Token 占用”；
   - **最先裁/降级**：历史轮次中已处理完的**高分辨率图片、PDF 渲染页、视频抽帧**（先降分辨率或替换为 `caption + image_uri`，绝不保留 10 轮前的原始视觉 Token）；
   - **其次裁**：早期超长纯文本工具日志（保留错误摘要 + 归档指针）；
   - **最后裁**：早期普通文本对话；
   - **最后保留**：当前轮多模态输入、系统硬指令、结构化事实与失败避坑表。
3. **工具失败轨迹双保险**：对于“第一轮试 A/B/C 失败、E 成功，第二轮防重犯”：
   - 短期内把 `A/B/C 失败原因 + E 有效` 固化进 Working State 的 `tried_and_failed`；
   - 如果某工具是系统性不可用（如接口下线或无权限），Runtime 直接将其写入本会话的**临时熔断/提示列表**，连尝试都不让模型再试。

---

### 四、具体业务实例推演

还原 **百度一面真实场景**：第一轮用户查数据，模型依次调用：
- `query_es_logs(index="order")` → 失败：`403 Forbidden (无 ES 读权限)`
- `query_hive_table(tbl="dwd_order")` → 失败：`Timeout (>30s)`
- `call_legacy_rpc(id=8821)` → 失败：`MethodDeprecated`
- `query_tidb_readonly(sql="SELECT ... WHERE id=8821")` → **成功**，返回订单明细。

进入第二轮用户追问“顺便查下这笔订单关联的物流单号”：
- **错误压缩方式**：直接把第一轮 4 次工具调用全删掉，只留“用户查订单 8821 → 助手给出订单明细”。结果第二轮模型因为不知道 ES 无权限、Hive 超时，又把 ES/Hive 挨个调一遍，浪费 40 秒还报错。
- **正确压缩方式**：归档原始超长返回，并在工作状态摘要中注入精简结构化片段：
  ```markdown
  ### Verified Facts
  - order_id: 8821, warehouse_id: WH-09
  ### Tried & Failed (Do Not Repeat)
  - query_es_logs: 403 权限不足（当前会话不可用）
  - query_hive_table: 查询超时（实时查询禁用）
  - call_legacy_rpc: 接口已废弃
  ### Working Route
  - 查订单/关联实时明细直接走 `query_tidb_readonly`
  ```
  第二轮模型一眼锁定 `query_tidb_readonly`，1 步精准命中，零试错。

> **Keeper 工程对照**：Keeper 的 `HistoryTrimmer`（`keeper/context_engine/history_trimmer.py`）通过 `_turn_groups()` 与 `canonical_ids()` 将历史按完整回合与工具调用对分组，配合 `structural_errors()` 强制校验配对完整性；同时 `CuratorArchiveStore`（`keeper/context_engine/curator.py`）将移出窗口的消息无损写入按日磁盘文件，避免彻底丢失细节。

---

### 五、方案对比与设计取舍

| 保留/裁剪维度 | 简单滑动窗口 | 纯自由文本摘要 | 原子成对裁剪 + 分槽结构化摘要 + 外置归档（推荐） |
| :--- | :--- | :--- | :--- |
| **`tool_call/result` 合法性** | 极易切半报 400 | 丢弃原始结构 | **100% 成对原子进出，零 400** |
| **精确事实（ID/路径/报错码）** | 超出窗口直接丢失 | 极易被改写或模糊化 | **Hard Facts 独立槽位逐字保留 + 外置可回查** |
| **失败试错经验（避坑）** | 容易滑出窗口导致重复试错 | 摘要常只写成功结论丢掉失败 | **`tried_and_failed` 强制槽位显式保留** |
| **多模态窗口消耗** | 旧图占满大量 Token | 难以还原视觉细节 | **旧图优先降级为文字描述 + URI 指针** |
| **实现复杂度** | 低 | 中 | 中高（需确定性分组器 + 结构化摘要 Schema） |

---

### 六、工程实现

下面用 Java 实现生产级 **原子工具组成对分组器 + 结构校验器**，保证任何裁剪都绝对不会切断 `tool_call` 与 `tool_result`：

```java
public class AtomicHistoryTrimmer {

    public record AtomicGroup(List<ChatMessage> messages, int tokens, int priority, boolean pinned) {}

    // 1. 将扁平消息流切分为不可拆分的原子组（assistant(tool_calls) + 全部匹配 tool 返回）
    public List<AtomicGroup> groupAtomically(List<ChatMessage> messages, int keepHead, int keepTailGroups) {
        List<List<ChatMessage>> rawGroups = new ArrayList<>();
        int i = 0;
        while (i < messages.size()) {
            ChatMessage cur = messages.get(i);
            if (cur.isAssistant() && !cur.toolCalls().isEmpty()) {
                List<ChatMessage> group = new ArrayList<>();
                group.add(cur);
                Set<String> expectedIds = cur.toolCalls().stream()
                    .map(ToolCall::id).collect(Collectors.toSet());
                i++;
                // 吞并紧随其后、属于本次调用的全部 tool 返回
                while (i < messages.size() && messages.get(i).isTool()
                       && expectedIds.contains(messages.get(i).toolCallId())) {
                    group.add(messages.get(i));
                    expectedIds.remove(messages.get(i).toolCallId());
                    i++;
                }
                // 仅当调用组闭合完整时保留；若有残缺悬空调用，宁可整组丢弃也不发给 API 触发 400
                if (expectedIds.isEmpty()) {
                    rawGroups.add(group);
                }
            } else if (cur.isTool()) {
                // 孤立的 tool 消息直接跳过清理，防止 400
                i++;
            } else {
                rawGroups.add(List.of(cur));
                i++;
            }
        }

        List<AtomicGroup> result = new ArrayList<>();
        int total = rawGroups.size();
        for (int idx = 0; idx < total; idx++) {
            boolean pinned = idx < keepHead || idx >= total - keepTailGroups;
            List<ChatMessage> g = rawGroups.get(idx);
            int priority = computePriority(g); // 含多模态大图优先级最低(先降级/裁)，普通热文本高
            result.add(new AtomicGroup(g, TokenEstimator.count(g), priority, pinned));
        }
        return result;
    }

    // 2. 按预算整组淘汰：先低优先级(旧图/旧工具组)，再按时间由旧到新，Pinned 组永不删
    public List<ChatMessage> trimToBudget(List<AtomicGroup> groups, int maxTokens) {
        Set<Integer> dropped = new HashSet<>();
        int currentTokens = groups.stream().mapToInt(AtomicGroup::tokens).sum();

        List<Integer> evictOrder = IntStream.range(0, groups.size())
            .filter(idx -> !groups.get(idx).pinned())
            .boxed()
            .sorted(Comparator.comparingInt((Integer idx) -> groups.get(idx).priority())
                              .thenComparingInt(idx -> idx))
            .toList();

        for (int idx : evictOrder) {
            if (currentTokens <= maxTokens) break;
            dropped.add(idx);
            currentTokens -= groups.get(idx).tokens();
        }

        List<ChatMessage> kept = new ArrayList<>();
        for (int idx = 0; idx < groups.size(); idx++) {
            if (!dropped.contains(idx)) kept.addAll(groups.get(idx).messages());
        }
        assertValidPairs(kept); // 最终结构断言，兜底零 400
        return kept;
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：只校验“删 `tool` 时不留 `assistant`”，却忘了“多工具并发调用时缺了其中 1 条 `tool`”**
   - **真相**：如果一条 `assistant` 并发发起了 3 个 `tool_calls`，缺少任意 1 个 `tool_call_id` 都会报 400；原子组必须要求 `expectedIds` 全部齐备。
2. **避坑二：把压缩后的摘要写死覆盖掉旧约束，却没处理用户“中途改口”**
   - **真相**：用户在第 1 轮说“用 MySQL”，第 6 轮改口说“算了改用 PostgreSQL”。如果把第 1 轮硬 Pin 在头部又不显式标记“第 1 轮数据库选型已被第 6 轮覆盖”，模型会在新旧约束间精神分裂。必须用**结构化决策账本（新决策显式 supersede 旧决策）**。
3. **避坑三：把失败尝试直接写成“不要再用工具 X”而不写原因**
   - **真相**：有时候工具 X 失败只是因为“当时少传了 `tenant_id`”，而不是彻底不能用；写清失败根因，模型才知道是“彻底放弃”还是“补齐参数后可再用”。

---

### 八、连续追问与延伸

1. **追问 1**：这套压缩和分槽摘要上线后，你怎么量化证明它没有遗漏影响后续决策的关键信息？压缩动作本身会不会把 Prompt Cache 打穿？（→ 详见 `G-CTX-03`）
2. **追问 2**：单条工具返回本身就有 5 万字日志，还没等到历史压缩就把单轮撑爆了怎么办？（→ 详见 `K-18`）
3. **追问 3**：把上下文压摘要这件事，能不能交给便宜的轻量小模型去做？小模型摘要翻车怎么兜底？（→ 详见 `G-PRM-02`）

---

## G-CTX-03. 如何评估上下文压缩没有遗漏影响决策的关键信息？压缩动作与 Prompt / KV Cache 失效之间如何权衡？

- **来源类型**：`真实面经归纳题` | **题型**：`技术对比题` | **难度**：`深入` | **独立面经频次**：`3` 篇（字节跳动, 百度, 联想）
- **Keeper 源码定位**：`keeper/context_engine/curator.py`、`keeper/call_efficiency/cache.py`、`keeper/call_efficiency/ledger.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这道题连着两个极高含金量的工程深水区：**第一是“怎么证明压缩没压坏决策质量”，第二是“压缩和 Prompt/KV Cache 之间相爱相杀的成本账怎么算”**。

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

---
