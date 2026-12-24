---
id: G-CTX-02
tier1: general
project_id: null
module: 04-context-engineering
subtopic: 压缩保留策略、成对裁剪与失败轨迹保护
qtype: 工程实践题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
- note_id: SEED-001
  company: 小红书
  role: Agent 与全栈方向
  round: 二面
  original_phrasing: "上下文压缩时一般会保留哪些关键信息？如何判断哪些内容可以被丢弃？"
- note_id: XHS-004
  company: 网易互娱
  role: Agent开发
  round: 未知
  original_phrasing: "上下文压缩怎么做的，只用了提示词吗？如何保证压缩过程中 tool_call 和 tool_result 在一起不被切断？"
- note_id: XHS-016
  company: 百度
  role: Agent开发
  round: 一面
  original_phrasing: "第一轮对话中模型尝试调工具 A、B、C 都不行，又调工具 E 成功了，给用户总结回答。第二轮把工具调用全删掉，模型丢失了思考链路，怎么避免犯错"
- note_id: XHS-037
  company: 月之暗面（Kimi）
  role: Agent开发
  round: 一面
  original_phrasing: "多模态 Context 一起塞进来，窗口不够你先裁谁？"
- note_id: XHS-042
  company: 淘天（阿里）
  role: AI应用开发
  round: 一面
  original_phrasing: "开发 Agent 涉及的上下文管理：主要就是摘要、窗口和压缩这些方式吗？对上下文进行摘要时，事实性的内容有没有做特殊处理？"
chains:
- chain-context-memory
keeper_status: 已实现
keeper_refs:
- path: keeper/context_engine/history_trimmer.py
  note: 按原子工具组整组进出的确定性成对裁剪
- path: keeper/context_engine/curator.py
  note: 归档外置与结构化工作状态摘要
- path: keeper/orchestrator/store.py
  note: 活跃约束账本独立持久化，不随裁剪丢失
tags:
- 压缩保留策略
- 成对裁剪
- 工具失败轨迹
- 事实保真
- 多模态裁剪优先级
title: "上下文压缩时应该保留哪些信息、丢弃哪些内容？如何保证 tool_call 与 tool_result 成对不被切断且工具失败轨迹不丢？"
oral_script: |-
  上下文压缩绝不能用“一刀切滑动窗口”或“裸写一句请帮我总结一下”，否则必然踩中四个线上大坑：**破坏 `tool_call/tool_result` 配对报 API 400、忘掉最早的硬约束、把失败试错删干净导致下一轮重复踩坑、以及把精确数字/路径摘要失真**。

  我按**“信息分层分级 + 原子单元成对裁剪 + 负向经验摘要保留”**三套机制来做：
  第一，**保留与丢弃的优先级分级**：
  - **永不丢弃（Pinned / 外置保底）**：用户的初始目标、最新生效的硬约束（存在独立结构化约束账本里，冲突时覆盖旧值只留最新）、精确事实锚点（订单号、文件路径、行号、API 错误码、已修改文件清单，禁止模糊改写）以及最近 2~4 轮完整热现场；
  - **提炼保留（转为结构化工作状态）**：关键中间结论，尤其是**失败试错轨迹（Negative Trace）**——比如百度面经问的“调 A/B/C 失败、调 E 成功”，绝不能把失败全删干净，必须把“已排除路径：A 报权限不足、B 缺字段、C 超时，有效路径：E”写入结构化 `tried_and_failed` 槽位，否则下一轮模型会反复再去调 A/B/C；
  - **优先裁掉或外置归档**：冗长的原始工具输出（几万字日志、大段已读源码）、早期寒暄/重复探索过程、已过时的旧版文件快照；如果是**多模态上下文**（文本 + 图片 + 视频帧 + 工具日志），优先降级或裁掉**早期高 Token 密度的非活跃视觉帧/原始大图**（转为简洁文字描述 + 图片 URI），其次裁掉旧工具长文本，最后才动核心文本指令。

  第二，**如何保证 `tool_call` 与 `tool_result` 绝对不被切断**？绝不能按单条 message 下标裁，而是在代码层先把历史切分成**不可分割的原子组（Atomic Turn / Tool Group）**——一条 `assistant(tool_calls=[c1,c2])` 及其后续所有匹配的 `tool(call_id=c1/c2)` 必须绑定为同一个原子块，**要留全留、要删全删**；裁剪完再跑一遍结构一致性校验（检查无孤立 `tool`、无未闭合 `tool_calls`、且开头合法），像 Keeper 的 `history_trimmer.py` 就是用这种确定性原子组裁剪彻底杜绝 400。
---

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
