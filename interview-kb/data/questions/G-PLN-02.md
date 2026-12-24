---
id: G-PLN-02
tier1: general
project_id: null
module: 02-reasoning-planning
subtopic: 任务拆解、依赖校验与多意图混合路由
qtype: 工程实践题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-005
  company: 字节跳动
  role: Agent开发
  round: 二面
  original_phrasing: "第一个Agent是怎么拆任务的？举个具体例子。"
- note_id: XHS-013
  company: 快手
  role: AI应用开发
  round: 一面
  original_phrasing: "你怎么看待 agent 的能力效果全部依赖于模型能力这个观点？"
- note_id: XHS-014
  company: 快手
  role: Agent岗
  round: 一面
  original_phrasing: "哪些任务适合确定性规则路由，哪些交给 LLM"
- note_id: XHS-015
  company: 快手
  role: Agent研发
  round: 一面
  original_phrasing: "你怎么做的模型意图优化？"
- note_id: XHS-016
  company: 百度
  role: Agent开发
  round: 一面
  original_phrasing: "Agent 自己规划工具调用时出了问题，有什么办法避免吗"
- note_id: XHS-020
  company: 蚂蚁集团
  role: AI Agent实习生
  round: 二面
  original_phrasing: "Agent 多步计划怎么校验前后依赖？"
- note_id: XHS-032
  company: 携程
  role: Agent开发
  round: 一面
  original_phrasing: "用户自然语言到接口链路调配，完整流程讲一下；遇到用户多意图请求，系统怎么处理；适配层是如何实现的"
- note_id: XHS-033
  company: 携程
  role: Agent开发
  round: 一面
  original_phrasing: "意图识别怎么做，怎么样算一个好的意图识别"
chains: []
keeper_status: 已实现
keeper_refs:
- path: keeper/orchestrator/router.py
  note: 规则订阅直通与 LLM 语义路由协同
- path: keeper/routing/knn_router.py
  note: 轻量路由分类与模型选择
tags:
- 任务拆解
- DAG依赖校验
- 多意图识别
- 规则路由 vs LLM路由
- 误判兜底
title: "复杂多步任务的拆解与前后依赖校验如何做？多意图识别、规则路由与 LLM 路由如何协同并兜底误判？"
oral_script: |-
  这道题拆成两部分答：**前半段是“入口的意图识别与分级路由”，后半段是“复杂任务的 DAG 拆解与确定性依赖校验”**。

  先看**多意图识别与混合路由**。线上千万不要把所有流量都一股脑丢给大 LLM 做意图判断，那样既贵又慢。我采用**三级漏斗路由**：
  第一级是**确定性规则/正则/订阅绑定路由**（0 毫秒、0 Token），处理明确指令（如 `/cancel`、订单号查询、已绑定会话的持续追问——比如 Keeper 里把已知工单话题直接路由到对应 Worker，省掉重复 LLM 路由）；
  第二级是**轻量语义/小模型分类路由（Embedding KNN 或微调 7B/小模型）**，负责高频清晰意图，并输出置信度分数与多意图标签；
  第三级是**大 LLM 意图拆解与歧义澄清**，只承接低置信度、复合多意图或隐含语义请求。当一句话包含多个意图（如“退掉明天的机票，顺便把酒店改到后天”），不能粗暴取 Top-1，而是输出**多意图子任务列表 + 依赖关系**，高风险写操作拆出来逐项二次确认；如果路由置信度低或误判，走**“反问澄清 → 降级通用探索 Agent → 人工兜底”**三层防线。

  再看**多步任务拆解与前后依赖校验**。模型自己规划工具链路最容易犯三类错：步骤循环依赖、引用了还没查出来的变量（比如没查 `order_id` 就想调退款接口）、以及漏掉必经前置步骤（如没校验余额就扣款）。光靠 Prompt 叮嘱模型是不够的，必须在 Runtime 加一层**确定性计划校验器（Plan Validator）**：
  第一，强制模型输出结构化 DAG（`step_id`、`tool`、`depends_on`、`input_bindings`）；
  第二，代码层做**拓扑排序与环检测（Kahn 算法）**，有环直接打回重排；
  第三，做**数据契约与前置条件校验**，检查每步引用的 `$step_1.order_id` 是否真实存在于上游工具的 Output Schema 中、高危操作前是否包含必需的前置查询或审批节点，校验失败直接把精确缺口喂回模型修正，而不是带着错计划盲目执行。
---

### 一、考察点

1. **工程分层意识**：能否避免“一切皆 Prompt”的偷懒做法，清晰划分规则路由、小模型分类、大模型规划三层的职责与边界。
2. **多意图与误判处理**：面对真实 C 端/B 端常见的一句话多诉求（并行、串行、冲突），是否有一套可执行的结构化拆解与低置信度兜底机制。
3. **确定性校验能力**：面试官追问“模型规划出错怎么办”时，能否落到 **DAG 拓扑校验、输入输出契约校验（Input/Output Binding）、前置状态机约束** 这些硬核代码手段上。

---

### 二、核心概念与设计动机

很多团队上线第一个 Agent 后会遭遇“模型能力不错，但线上客诉极高”，根因往往出在**规划与路由层**：

1. **单意图假设崩溃**：真实用户不会按菜单点单，他们会说“查下我上个月账单，顺便把自动续费关了，再开张发票”。单标签分类器直接丢掉后两个意图。
2. **全量 LLM 路由性价比极差**：80% 的高频流量其实是明确指令或已绑定的上下文追问，全走大模型路由导致 TTFT 飙升、成本翻倍。
3. **LLM 规划的“幻觉依赖”**：大模型擅长语义理解，但对严格的数据流约束容易“跳步”——比如还没调 `search_flight` 拿到 `flight_no`，就凭空编一个航班号去调 `book_flight`。

因此，必须用 **“分级路由漏斗 + 多意图结构化分解 + 代码层 DAG 契约校验”** 把模型的语义灵活性和工程系统的强约束结合起来。

---

### 三、底层实现原理

完整的“自然语言 → 意图路由 → 多步拆解 → 确定性校验 → 适配层执行”链路如下：

```mermaid
flowchart TD
    Req["用户自然语言请求"] --> L1{"L1 确定性规则/会话绑定路由"}
    L1 -- "命中显式命令 / 已有工单线程" --> Fast["直通目标执行器 (0ms)"]
    L1 -- "未命中" --> L2{"L2 轻量向量/小模型多意图分类"}
    L2 -- "单意图 & 置信度 >= 0.85" --> Single["进入专职 Skill / Workflow"]
    L2 -- "多意图 / 置信度低 / 复杂任务" --> L3["L3 强 LLM 拆解为结构化 Plan DAG"]

    L3 --> Val{"确定性 Plan Validator"}
    Val -- "1. 拓扑无环检测\n2. 上下游字段绑定校验\n3. 业务前置状态校验" --> Pass{"校验通过?"}
    Pass -- "否 (返回精确错误原因)" --> Repair["LLM 局部修复 (最多2次)"]
    Repair --> Val
    Pass -- "缺关键槽位/意图冲突" --> Ask["主动反问用户澄清"]
    Pass -- "是" --> Adapter["接口适配层 (参数映射 / 鉴权 / 幂等)"]
    Adapter --> Exec["按拓扑层级并行/串行执行"]
```

核心原理拆解：
1. **好的意图识别的四个评判标准**：
   - **准确率与召回率平衡**（特别是高危写操作要高 Precision，宁可反问也不误触发）；
   - **支持多意图与跨意图依赖识别**（能分辨“并行无关”与“先后强依赖”）；
   - **可校准的置信度（Calibration）**，低置信度必须能拒识或走澄清；
   - **延迟与成本达标**（L1+L2 拦截 70%~80% 流量，L3 兜底长尾）。
2. **多步计划的四层确定性依赖校验**：
   - **结构层**：Kahn 拓扑排序检测循环依赖与孤立无效节点；
   - **数据契约层**：检查 `args` 中的占位引用（如 `${s1.flight_id}`）对应的上游节点 `s1` 是否在 `depends_on` 中，且 `s1` 的 Output Schema 确实声明了 `flight_id` 字段；
   - **业务前置规则层**：例如调用 `refund_order` 前，DAG 路径上必须存在 `get_order_status` 且满足业务状态机约束；
   - **风险闸门层**：含资金、删除、外发动作的节点自动打标 `requires_human_confirm = true`。

---

### 四、具体业务实例推演

以携程/酒旅高频真题为例——用户输入：**“帮我退掉明天去上海的机票，顺便把后天外滩那家酒店改到下周五，如果机票退票手续费超过 200 就先别退。”**

1. **L1/L2 路由**：未命中简单命令，L2 识别出存在多个动作词（退票 + 改签 + 条件分支），置信度分散，升级到 L3 规划器。
2. **L3 结构化拆解（Plan DAG）**：
   - `s1`: `query_user_orders(type="flight", date="tomorrow", dest="上海")` → 输出 `flight_order_id`
   - `s2`: `calc_refund_fee(order_id="${s1.flight_order_id}")`，`depends_on: [s1]` → 输出 `fee`
   - `s3`: `refund_flight(order_id="${s1.flight_order_id}")`，`depends_on: [s2]`，`condition: "${s2.fee} <= 200"`，`requires_confirm: true`
   - `s4`: `query_user_orders(type="hotel", keyword="外滩")`（无依赖，**可与 `s1` 并行**）→ 输出 `hotel_order_id`
   - `s5`: `reschedule_hotel(order_id="${s4.hotel_order_id}", new_date="next_friday")`，`depends_on: [s4]`，`requires_confirm: true`
3. **Plan Validator 校验拦截**：
   - 若模型误把 `s3` 直接连在 `s1` 后而漏了 `s2`，业务规则校验器直接拦截：“条件分支依赖 `fee`，缺少前置计费工具”；
   - 若用户其实有两张明天去上海的机票（`s1` 返回 2 条），适配层触发澄清而非瞎挑第一条。
4. **适配层（Adapter Layer）执行**：屏蔽底层机票/酒店微服务差异（REST/RPC 字段转换、登录态 Token 透传、错误码归一化、防重幂等键），只把干净的结构化结果回灌给 Agent。

> **Keeper 工程对照**：Keeper 在入口编排层（`keeper/orchestrator/router.py`）正是典型的“规则直通 + LLM 路由”协同——已有订阅绑定的工单直接跳过路由进入对应 Worker，仅对未绑定或跨话题事件唤起只读 Router 做语义路由；模型路由层（`keeper/routing/knn_router.py`）也采用轻量向量近邻策略减少开销。

---

### 五、方案对比与设计取舍

| 路由/规划方式 | 延迟与成本 | 准确率与边界 | 维护成本 | 最佳适用范围 |
| :--- | :--- | :--- | :--- | :--- |
| **纯规则/正则/状态绑定** | < 5ms，0 Token | 规则内 100%，泛化为 0 | 规则多了难维护 | 明确斜杠命令、按钮回调、已绑定会话直通 |
| **Embedding / 小模型分类** | 10~80ms，极低 | 高频固定意图极准，难处理复合逻辑 | 需定期补标注样本 | 10~50 个清晰业务域分流、粗筛候选工具 |
| **大 LLM 零样本/少样本规划** | 500ms~2s，高 | 极强多意图理解与隐含逻辑推理 | 靠 Prompt + Eval 持续回归 | 复合多意图拆解、跨工具依赖编排、长尾兜底 |
| **三级漏斗 + 代码校验器（推荐）** | 综合最优 | 高精度 + 可兜底 + 强约束 | 中等（分层清晰） | 生产级多业务 Agent 平台 |

**误判兜底的四道防线**：
1. **置信度阈值拒识**：L2 Top-1 与 Top-2 分差小于阈值（如 `< 0.15`）时不硬判，自动升级 L3 或直接反问用户。
2. **执行期动态纠偏（Runtime Re-route）**：路由进某专职子 Agent 后，如果工具连续查无数据或子 Agent 主动返回 `OUT_OF_SCOPE`，立即回退主 Router 重路由，绝不死磕。
3. **高危操作二次确认**：写操作路由误判成本极高，强制展示参数摘要卡片请用户点确认。
4. **Badcase 闭环回流**：记录所有“用户反驳/取消/重路由”的样本，每周沉淀为正则规则或小模型训练/评测集。

---

### 六、工程实现

下面用 Java 实现一个生产可用的 **DAG 计划校验器（拓扑环检测 + 上下游字段契约校验 + 业务前置依赖校验）**：

```java
public class PlanDagValidator {
    private static final Pattern VAR_REF = Pattern.compile("\\$\\{([a-zA-Z0-9_]+)\\.([a-zA-Z0-9_]+)\\}");
    private final ToolCatalog toolCatalog;

    public ValidationResult validate(List<PlanStep> steps) {
        Map<String, PlanStep> stepMap = steps.stream().collect(Collectors.toMap(PlanStep::id, s -> s));
        Map<String, Integer> inDegree = new HashMap<>();
        Map<String, List<String>> adj = new HashMap<>();
        List<String> errors = new ArrayList<>();

        for (PlanStep s : steps) {
            inDegree.putIfAbsent(s.id(), 0);
            if (!toolCatalog.exists(s.toolName())) {
                errors.add("未知工具: " + s.toolName());
                continue;
            }
            // 1. 校验显式依赖与字段引用契约 (${stepId.field})
            for (String dep : s.dependsOn()) {
                if (!stepMap.containsKey(dep)) {
                    errors.add(s.id() + " 依赖了不存在的步骤: " + dep);
                } else {
                    adj.computeIfAbsent(dep, k -> new ArrayList<>()).add(s.id());
                    inDegree.merge(s.id(), 1, Integer::sum);
                }
            }
            for (String argVal : s.args().values()) {
                Matcher m = VAR_REF.matcher(argVal);
                while (m.find()) {
                    String refStepId = m.group(1), field = m.group(2);
                    if (!s.dependsOn().contains(refStepId)) {
                        errors.add(s.id() + " 引用了 " + refStepId + "." + field + " 但未声明 dependsOn");
                    } else if (!toolCatalog.hasOutputField(stepMap.get(refStepId).toolName(), field)) {
                        errors.add(refStepId + " 的输出契约不包含字段: " + field);
                    }
                }
            }
        }

        // 2. Kahn 拓扑排序检测循环依赖
        Deque<String> queue = new ArrayDeque<>();
        inDegree.forEach((id, deg) -> { if (deg == 0) queue.add(id); });
        int visited = 0;
        while (!queue.isEmpty()) {
            String cur = queue.poll();
            visited++;
            for (String next : adj.getOrDefault(cur, List.of())) {
                if (inDegree.merge(next, -1, Integer::sum) == 0) queue.add(next);
            }
        }
        if (visited != steps.size()) {
            errors.add("计划存在循环依赖，无法拓扑执行");
        }
        return errors.isEmpty() ? ValidationResult.ok() : ValidationResult.fail(errors);
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：把“意图识别”做成过细的 200 个静态标签**
   - **问题**：意图颗粒度过细会导致标签语义严重重叠、标注维护崩溃、模型频繁混淆。
   - **正确做法**：粗粒度意图（8~15 个业务域）负责路由到对应 Skill/工具包，细粒度参数与动作交给 LLM + Tool Schema 在域内决定。
2. **避坑二：只做“输入参数校验”，忘了“跨步前置条件校验”**
   - **问题**：单看每个工具参数格式都合法，但执行顺序反了（例如先调发货再调风控检查）。
   - **正确做法**：在 `ToolMetadata` 中声明 `requiredPreconditions`（如必须先经过哪些只读检查或状态断言），在 Plan Validator 中一并校验。
3. **避坑三：把多意图强行串行执行，浪费大量延迟**
   - **问题**：用户的两个独立意图（查机票 + 查天气）被串行跑，总延迟直接翻倍。
   - **正确做法**：按拓扑层级（同层入度为 0 的无副作用节点）并发调度。

---

### 八、连续追问与延伸

1. **追问 1**：适配层调用底层业务接口时，如果模型自己拼出的 JSON 参数类型错、缺必填项或接口反复报错，怎么防止重试雪崩？（→ 详见 `G-TOL-01`）
2. **追问 2**：当意图对应到上百个甚至上千个业务工具/Skill 时，怎么路由和动态加载才能不撑爆上下文且保住 Prompt Cache？（→ 详见 `G-TOL-02`、`K-17`）
3. **追问 3**：多步计划执行到第 3 步突然进程重启，或者用户在第 2 步中途改口说“酒店别改了”，状态如何一致地回滚或续跑？（→ 详见 `G-HRN-02`、`K-05`）
