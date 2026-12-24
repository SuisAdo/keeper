# 02. Agent 推理与任务规划

## G-PLN-01. ReAct、Plan-and-Execute、Reflection 与确定性 Workflow 的原理、优缺点与业务选型边界是什么？

- **来源类型**：`真实面经归纳题` | **题型**：`技术对比题` | **难度**：`进阶` | **独立面经频次**：`18` 篇（字节跳动, 字节跳动（抖音开发）, 字节跳动（抖音）, 小红书, 携程, 百度, 美团, 联想, 阿里云）
- **Keeper 源码定位**：`keeper/agent/loop/main.py`、`keeper/orchestrator/service.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这四种模式本质上是沿着**“确定性 vs 探索自由度”**的光谱排列的，没有绝对优劣，核心看业务路径是否可预知、任务步数多长、容错成本多高。

先讲四种模式的底层机制：
1. **确定性 Workflow（DAG）**：路径在代码或编排图里写死，LLM 只在局部节点做分类、抽取或生成。优点是延迟稳、成本低、强审计；短板是遇到计划外异常就卡死，无法开放探索。
2. **ReAct（Reason + Act）**：单步交替“思考 → 调工具 → 看观察结果 → 再思考”。优点是反应极快、天然适应未知环境（比如查日志排障、读代码修 Bug）；短板是**缺乏全局视野**，任务超过十几步时容易短视、反复试探或目标漂移，且每步都要带全量历史反复调用大模型。
3. **Plan-and-Execute（规划-执行）**：先由 Planner 一次性拆出完整子任务 DAG，再由 Executor 逐个执行（甚至并行执行无依赖子任务），必要时触发 Re-plan。优点是全局可控、支持并发与大小模型分工（强模型做 Plan、快模型执行子步）；短板是**如果前期信息不足，拍脑袋拆出来的 Plan 很容易在第一步就作废**，而且多了一次规划开销。
4. **Reflection（反思/自检）**：在执行或产出后引入独立 Critic / 确定性验证器（如单测、编译器、规则校验）评审结果，把错误反馈打回重写。注意工程上**优先用外部硬验证（代码跑单测、SQL 语法检查）驱动反思**，少依赖同模型“自己夸自己”的纯文本自我反思。

业务选型上我按三个维度切分：**流程固定、强合规、高并发的选 Workflow；信息不明、强探索、需要边看边试的选 ReAct；步骤清晰且长、可并行拆解、需要展示进度给用户的选 Plan-and-Execute；对最终产出质量要求极高的（代码/报告/SQL）在尾部叠加确定性 Reflection**。而在真实生产系统（包括我做的 Keeper）里，最稳妥的是**混合架构**：外层用确定性状态机管工单生命周期，内层修码 Worker 用 ReAct 自由探索，最后用隔离环境单测做硬 Reflection 验收。

### 一、考察点

1. **核心机制辨析**：能否讲清四种范式在**规划时机**（编译期 vs 单步运行时 vs 前置全局 vs 事后评审）与**信息闭环**上的本质差别。
2. **短板洞察力**：是否踩过真实工程坑——比如 ReAct 长程短视与上下文膨胀、Plan-and-Execute 在探索型任务中的“假计划”浪费、纯 LLM Reflection 的“自我确认偏误（假阳性）”。
3. **组合落地思维**：懂不懂“Workflow 套 Agent + 硬验证器驱动 Reflection”的工业界主流混合架构。

---

### 二、核心概念与设计动机

Agent 推理范式的演进，本质上是在解决**“规划质量、执行灵活性、Token 成本、输出确定性”**之间的不可能三角：

- **仅有 Workflow**：确定性拉满，但面对非结构化探索任务（如“定位线上偶发内存泄漏”）写不出穷举分支。
- **引入 ReAct**：把控制权下放给模型，每次根据真实 `Observation` 决定下一步，解决了“信息不足时边探边走”的问题，但带来了**局部最优、步数不可控、Token 呈平方级增长**的痛点。
- **引入 Plan-and-Execute**：借鉴人类“先列提纲再逐项干活”的思路，解耦“战略规划”与“战术执行”，既能并行跑独立步骤，又能把昂贵大模型只用在规划阶段。
- **引入 Reflection**：把单次生成的“一锤子买卖”变成“生成 → 验证 → 修正”的质量闭环，显著提升复杂代码与分析报告的一次交付率。

---

### 三、底层实现原理

四种范式的控制流拓扑对比如下：

```mermaid
flowchart LR
    subgraph W["1. 确定性 Workflow"]
        W1["节点A: 抽取"] --> W2["规则路由"] --> W3["节点B: 执行"] --> W4["节点C: 汇总"]
    end

    subgraph R["2. ReAct (单步闭环)"]
        R1["Think + Act"] --> R2["Tool Exec"]
        R2 -- "Observation" --> R1
        R1 -- "Done" --> R3["Output"]
    end

    subgraph P["3. Plan-and-Execute (全局规划)"]
        P1["Planner 拆解 DAG"] --> P2["Executor 并行/顺序执行"]
        P2 -- "偏差/失败 Re-plan" --> P1
        P2 -- "全部完成" --> P3["Synthesizer 汇总"]
    end

    subgraph F["4. Reflection (验证闭环)"]
        F1["Generator 生成产物"] --> F2["Verifier/Critic 验证"]
        F2 -- "不通过 + 报错反馈" --> F1
        F2 -- "通过 / 达上限" --> F3["交付"]
    end
```

关键工程细节：
1. **ReAct 的 Token 增长特征**：假设每步观察新增 $k$ 个 Token，跑 $N$ 步，若无 Prompt Cache，总输入 Token 约为 $O(N^2 \cdot k)$；因此 ReAct 高度依赖**稳定的前缀缓存**和**观察截断**。
2. **Plan-and-Execute 的 Re-plan 触发条件**：绝不能每执行完一步就全量 Re-plan（那样退化成更慢的 ReAct），应仅在**某子任务失败、前置假设被推翻、或用户中途改需求**时局部重规划。
3. **Reflection 的“真反思”与“假反思”**：
   - **纯模型自我反思（Weak Reflection）**：让同一个 LLM 自己看自己写的代码说“有没有 Bug”，实测极易产生确认偏误或越改越糟。
   - **外部硬信号驱动反思（Grounded Reflection）**：把编译器报错、单元测试失败堆栈、SQL `EXPLAIN` 报错、Schema 校验结果喂给模型再修，效果提升最显著。

---

### 四、具体业务实例推演

以 **“企业级 Coding Agent 接到一个 GitHub Issue：修复支付回调幂等 Bug 并补齐单测”** 为例，看混合架构如何把四种模式各用其所：

1. **外层确定性 Workflow（状态机）**：`INTAKE（接单） → WORKER_RUN（隔离修码） → VERIFY（干净环境验收） → REVIEW_GATE（人工审批/提 PR）`。任何阶段都不会跳步，也绝不会让模型绕过验收直接合并代码。
2. **前置轻量 Plan（只做探索后规划）**：Worker 先用 2 轮 ReAct 搜索定位 `PaymentCallbackService.java` 和相关测试文件（**先看现场再规划，避免盲目瞎拆**），然后列出 3 步修改清单。
3. **中层 ReAct 循环**：围绕修改代码 → 运行 `pytest / mvn test` → 读报错堆栈 → 局部修复的微循环自主推进。
4. **尾部硬 Reflection**：独立验收环境（例如 Keeper 的双 Git Worktree 隔离验收）在干净基线上打 Patch 重跑全量测试，只有真实退出码为 0 才算通过；失败则把真实报错回灌重新迭代。

---

### 五、方案对比与设计取舍

| 对比维度 | 确定性 Workflow | ReAct | Plan-and-Execute | Reflection（含硬验证） |
| :--- | :--- | :--- | :--- | :--- |
| **规划粒度** | 静态固定拓扑 | 单步动态局部决策 | 宏观全局 DAG + 局部重规划 | 产出级评审与迭代修正 |
| **环境适应性** | 弱（需提前枚举分支） | 极强（步步看真实反馈） | 中（前期信息不明易误判） | 强（依赖反馈信号质量） |
| **并行加速能力** | 强（静态并行节点） | 仅支持单轮内只读工具并行 | 极强（无依赖子任务并发跑） | 弱（串行迭代修正） |
| **大小模型协同** | 易（按节点指定模型） | 难（主循环通常全用强模型） | 极佳（强模型 Plan + 小模型 Exec） | 佳（强模型生成 + 工具/异构模型评审） |
| **首字/总延迟** | 低且稳定 | 首步快，步数多时总延迟高 | 首步慢（先出计划），多步并行后总延迟低 | 增加 1~K 轮验证延迟 |
| **典型翻车点** | 长尾需求维护地狱 | 死循环、目标漂移、长程健忘 | 信息未摸清先拍脑袋列假计划 | 同源模型自吹自擂、无休止返工 |
| **最佳业务场景** | 客服工单分流、审批、合规审查 | 代码排障、日志诊断、交互式助手 | 深度研究报告、跨系统复杂旅行/采购规划 | 代码生成、Text2SQL、合同条款核验 |

---

### 六、工程实现

下面用 Java 展示一个 **Plan-and-Execute + ReAct 子执行器 + 硬验证 Reflection** 的组合编排核心片段：

```java
public class HybridPlanExecutor {
    private final PlannerLlm planner;         // 强模型：负责拆解 DAG 与局部重规划
    private final ReActWorker reactWorker;    // 轻量/专职执行器：在单步内做 ReAct 探索
    private final HardVerifier verifier;      // 确定性验证器（单测/Schema/规则校验）

    public TaskResult execute(String goal, ContextSnapshot initialObs) {
        // 1. 基于初步侦察结果生成带依赖关系的 Plan DAG
        PlanGraph plan = planner.createPlan(goal, initialObs);
        int replanCount = 0;

        while (!plan.isAllCompleted()) {
            // 2. 找出所有前置依赖已满足的就绪步骤，支持并发执行
            List<PlanStep> readySteps = plan.getReadySteps();
            List<StepResult> results = readySteps.parallelStream()
                .map(step -> reactWorker.runStep(step, plan.sharedArtifacts()))
                .toList();

            // 3. 仅在发生实质性失败或前提推翻时触发有上限的 Re-plan
            boolean needReplan = false;
            for (StepResult res : results) {
                if (res.isSuccess()) {
                    plan.markDone(res.stepId(), res.artifact());
                } else {
                    plan.markFailed(res.stepId(), res.errorSummary());
                    needReplan = true;
                }
            }
            if (needReplan) {
                if (++replanCount > 2) return TaskResult.failed("超出最大重规划次数", plan);
                plan = planner.replan(goal, plan);
            }
        }

        // 4. 尾部硬 Reflection：必须通过确定性验证器（如单测/校验器），最多修正 2 轮
        Artifact output = plan.finalArtifact();
        for (int attempt = 0; attempt < 2; attempt++) {
            VerifyReport report = verifier.verify(output);
            if (report.passed()) return TaskResult.success(output);
            output = reactWorker.fixByReport(goal, output, report.failureLogs());
        }
        return TaskResult.partial(output, "验证未通过，转人工复核");
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **坑一：在完全不了解现场的情况下硬套 Plan-and-Execute**
   - **现象**：用户说“修一下登录接口 500”，Planner 还没读过任何代码就硬列出“1. 改 `AuthController` 2. 改 `RedisConfig` 3. 改数据库索引”，结果代码里根本没用 Redis。
   - **正确做法**：**Explore-then-Plan**——先走只读侦察摸清现状，再生成可执行计划。
2. **坑二：把 Reflection 当成免费午餐，不设停止条件和回退机制**
   - **现象**：模型第一版其实是对的，Reflection 鸡蛋里挑骨头改坏了，或者在两个错误方案之间来回震荡。
   - **正确做法**：给 Reflection 设置严格上限（通常 1-2 次）并保留每轮最优版本快照（基于硬指标而非主观打分）。
3. **坑三：认为“用了 LangGraph 就是自治 Agent”**
   - **纠偏**：LangGraph 既可以画纯确定性 Workflow，也可以包一个 ReAct 循环节点；架构属于哪种范式，取决于**转移边是硬编码条件还是模型动态决策**，而不是用了什么库。

---

### 八、连续追问与延伸

1. **追问 1**：在 Plan-and-Execute 里，多步任务的**前后依赖校验**怎么做？如果用户输入一句话包含多个意图，规则路由和 LLM 路由怎么配合？（→ 详见 `G-PLN-02`）
2. **追问 2**：ReAct 很容易在工具报错时陷入死循环，现场能手写最小 ReAct 主循环并说出死循环熔断方案吗？（→ 详见 `K-16`、`G-SEC-01`）
3. **追问 3**：把 ReAct 拆成多 Agent 协作（比如 Planner Agent + Coder Agent + Reviewer Agent）什么时候划算，什么时候反而是负优化？（→ 详见 `G-MAG-01`）

---

## G-PLN-02. 复杂多步任务的拆解与前后依赖校验如何做？多意图识别、规则路由与 LLM 路由如何协同并兜底误判？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`进阶` | **独立面经频次**：`14` 篇（字节跳动, 字节跳动（抖音开发）, 快手, 携程, 百度, 美团, 腾讯（IEG）, 蚂蚁集团）
- **Keeper 源码定位**：`keeper/orchestrator/router.py`、`keeper/routing/knn_router.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 这道题拆成两部分答：**前半段是“入口的意图识别与分级路由”，后半段是“复杂任务的 DAG 拆解与确定性依赖校验”**。

先看**多意图识别与混合路由**。线上千万不要把所有流量都一股脑丢给大 LLM 做意图判断，那样既贵又慢。我采用**三级漏斗路由**：
第一级是**确定性规则/正则/订阅绑定路由**（0 毫秒、0 Token），处理明确指令（如 `/cancel`、订单号查询、已绑定会话的持续追问——比如 Keeper 里把已知工单话题直接路由到对应 Worker，省掉重复 LLM 路由）；
第二级是**轻量语义/小模型分类路由（Embedding KNN 或微调 7B/小模型）**，负责高频清晰意图，并输出置信度分数与多意图标签；
第三级是**大 LLM 意图拆解与歧义澄清**，只承接低置信度、复合多意图或隐含语义请求。当一句话包含多个意图（如“退掉明天的机票，顺便把酒店改到后天”），不能粗暴取 Top-1，而是输出**多意图子任务列表 + 依赖关系**，高风险写操作拆出来逐项二次确认；如果路由置信度低或误判，走**“反问澄清 → 降级通用探索 Agent → 人工兜底”**三层防线。

再看**多步任务拆解与前后依赖校验**。模型自己规划工具链路最容易犯三类错：步骤循环依赖、引用了还没查出来的变量（比如没查 `order_id` 就想调退款接口）、以及漏掉必经前置步骤（如没校验余额就扣款）。光靠 Prompt 叮嘱模型是不够的，必须在 Runtime 加一层**确定性计划校验器（Plan Validator）**：
第一，强制模型输出结构化 DAG（`step_id`、`tool`、`depends_on`、`input_bindings`）；
第二，代码层做**拓扑排序与环检测（Kahn 算法）**，有环直接打回重排；
第三，做**数据契约与前置条件校验**，检查每步引用的 `$step_1.order_id` 是否真实存在于上游工具的 Output Schema 中、高危操作前是否包含必需的前置查询或审批节点，校验失败直接把精确缺口喂回模型修正，而不是带着错计划盲目执行。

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

---

## K-16. 【现场手撕 Agent】给定 `question`、`tools`、`max_steps`，写出 ReAct 主循环伪代码（附 Keeper 工程加分点）

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`基础` | **独立面经频次**：`6` 篇（字节跳动, 小红书, 淘天（阿里）, 网易互娱, 虾皮（Shopee））
- **Keeper 源码定位**：`keeper/agent/loop/main.py`、`keeper/agent/loop/recovery.py`、`keeper/agent/tools/registry.py`（状态：`已实现`）

### 1～2 分钟面试口播

> 手撕题先清晰写出受 `max_steps` 约束的 ReAct 循环骨架，再主动补充**工具异常回灌、`assistant/tool` 严格成对、读写并发切批和空响应恢复/末轮排空** 4 个工程加分点。

具体口述框架分三步：第一，**维护的核心状态**包括不可变静态前缀（`system_prompt + tool_schemas`）、滚动 `messages` 历史、步数/Token 预算计数器以及连续错误/循环检测状态；第二，**继续还是结束的判定条件**分正向收敛（模型返回无 `tool_calls` 且正文非空）与反向兜底（触达 `max_steps`、Token 预算耗尽、死循环熔断或外部取消信号，触达上限时强制做一次 `tools=None` 的兜底总结而非裸抛异常）；第三，**生产级护栏**体现在四个细节——单工具异常捕获后作为 `tool` 观察回灌让模型自纠错、每次追加严格保持 `assistant(tool_calls)` 与对应全部 `tool(tool_call_id)` 成对防 API 400、同轮多工具按副作用切批实现连续只读并行/写操作串行、以及退出前处理“仅输出思考未输出正文”的空响应恢复与新到达并发追问的末轮排空。

### 一、考察点

大厂一面/二面最高频的 **Agent 手撕白板题**（字节、虾皮、淘天、网易互娱均原题考察），重点看候选人是否停留在“写个 `while True` 调接口”的 Demo 思维，还是具备生产级 Agent Loop 的四项核心素养：
1. **状态维护完整性**：清楚最小循环必须维护哪些状态（`messages`、预算、取消信号、失败计数）；
2. **终止条件完备性**：正向收敛条件 + 反向护栏兜底（`max_steps` 合成收敛、死循环熔断）；
3. **API 协议严谨性**：`assistant(tool_calls)` 与 `tool(tool_call_id)` 严格成对、不丢顺序、超长输出截断；
4. **生产并发与自愈意识**：工具报错回灌而非直接 `raise`、多工具按副作用切批并发、空响应恢复与末轮排空。

---

### 二、核心概念与设计动机

ReAct（Reasoning + Acting）主循环是几乎所有现代 Coding Agent 与通用 Agent 的最小心脏。它的本质是一个**由确定性 Runtime 驱动、由无状态 LLM 做单步状态转移决策的有限状态机**：
- **为什么必须有外层循环而不一次生成完？** 因为复杂任务依赖外部工具返回的真实 `Observation`，模型只有在看到真实查库结果、代码内容或报错堆栈后，才能决定下一步行动；
- **为什么最容易在生产环境翻车？** 裸写的 20 行循环在真实流量里会立刻撞上五大故障：① 工具超时或报错直接抛异常崩掉整个对话；② 历史裁剪误删半边 `tool` 消息触发 API 400；③ 模型连续 15 步调用同一个报错工具烧光额度；④ 同轮 8 个只读查文件工具被串行跑拖慢 70% 延迟；⑤ 推理模型只输出了 `<thinking>` 没吐正文，循环误以为任务完成提前退出。

---

### 三、底层实现原理

完整的生产级 ReAct 主循环控制流如下：

```mermaid
flowchart TD
    Start["初始化: messages=[system, user], step=0, err_streak=0"] --> Guard{"step < max_steps\n且未取消 / 未熔断?"}
    Guard -- "否 (达到上限)" --> Fallback["调用 LLM (tools=None)\n基于已有证据做兜底总结"] --> End["返回最终回答"]

    Guard -- "是" --> Assemble["上下文预算组装\n(稳前缀保缓存 + 成对裁剪)"]
    Assemble --> LLM["调用 LLM (messages, tool_schemas)"]
    LLM --> Empty{"无 tool_calls 且正文为空?\n(仅输出思考/空包)"}
    Empty -- "是" --> Recov{"空响应恢复次数 < 上限?"}
    Recov -- "是" --> Nudge["注入纠偏提示继续循环"] --> Guard
    Recov -- "否" --> Fallback

    Empty -- "否" --> HasTool{"resp.tool_calls 非空?"}
    HasTool -- "否 (正向收敛)" --> Drain{"末轮排空: 有新并发追问?"}
    Drain -- "有" --> AppendQ["追加追问消息"] --> Guard
    Drain -- "无" --> End

    HasTool -- "是" --> Pair1["1. 先追加 assistant(tool_calls)"]
    Pair1 --> Batch["2. 按副作用切批执行\n(连续只读并行 / 写与命令串行)"]
    Batch --> Pair2["3. 捕获异常 + 头尾截断\n按原顺序写回匹配 tool(tool_call_id)"]
    Pair2 --> LoopChk["4. 更新 step 与死循环检测计数"] --> Guard
```

---

### 四、具体业务实例推演

假设用户提问：**“帮我排查 `OrderService.java` 和 `DiscountRule.java` 为什么在满 200 减 30 场景下多扣了 10 元，并修好它”**（`max_steps = 10`）：

1. **Step 1**：LLM 同时发出 2 个只读工具调用：`read_file("OrderService.java")` 和 `read_file("DiscountRule.java")`。
   - Runtime 识别两者均为 `READ_ONLY`，**自动切进同一个并行批同时读取**，延迟减半；
   - 按原顺序成对写回 `assistant(tool_calls=[c1, c2])` + `tool(c1)` + `tool(c2)`。
2. **Step 2**：LLM 定位到边界条件 `>` 写成了 `>=`，发出写工具 `edit_file("DiscountRule.java", ...)` 和命令工具 `run_shell("mvn test -Dtest=DiscountRuleTest")`。
   - Runtime 识别两者均为有副作用操作，**严格串行执行**（绝不先跑测试再改文件）；
   - 假设 `mvn test` 吐出 30,000 字日志，Runtime 在写回前直接做头尾截断，保留失败堆栈与退出码。
3. **Step 3**：测试全部通过，LLM 不再返回 `tool_calls`，输出修复根因、改动说明和测试结果。Runtime 检查无新到达的并发追问，优雅退出主循环。

> **Keeper 工程对照**：Keeper 的 `keeper/agent/loop/main.py`、`keeper/agent/loop/recovery.py` 与 `keeper/agent/tools/registry.py` 完整实现了上述主循环骨架、空响应分级恢复、8 路只读并发切批（实测 IO 密集只读场景显著降延迟）以及末轮并发追问排空机制。

---

### 五、方案对比与设计取舍

| 维度 | 极简 Demo 版 ReAct Loop | 生产级 ReAct Loop（含 Harness 护栏） |
| :--- | :--- | :--- |
| **工具异常处理** | 直接抛异常终止整个请求 | 捕获转译为可消费 `tool` 观察回灌，配合连败上限防死循环 |
| **同轮多工具执行** | 全部 `for` 循环串行，慢且浪费 IO | **按副作用切批**：连续只读并发，遇到写/命令强制串行保因果 |
| **触达 `max_steps`** | 直接抛 `MaxStepsExceeded` 报错 | 强制发一次 `tools=None` 兜底合成，向用户交代已完成进度与卡点 |
| **空响应与并发追问** | 误判为完成直接返回空字符串 / 漏掉新消息 | 有限次空响应恢复（区分思考态）+ 退出前排空并发追问 |
| **历史消息管理** | 无限追加直至触发 API 400 超窗 | 预算门控 + 原子成对裁剪 + 超长工具输出头尾截断 |

---

### 六、工程实现

#### 1. Python 白板手撕示范（面试现场 5 分钟可写完的高分版本）

```python
async def run_react_agent(question: str, tools: dict, max_steps: int = 10) -> str:
    # 1. 初始化上下文：系统提示 + 用户问题（工具 schema 随独立参数传给模型）
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]
    tool_schemas = [tool.schema for tool in tools.values()]
    empty_recoveries = 0

    # 2. 受 max_steps 约束的 ReAct 主循环：思考 -> 调工具 -> 观察结果 -> 再思考
    for step in range(max_steps):
        # 真实工程中会在这里做上下文预算裁剪与 Prompt Cache 适配
        resp = await call_llm(messages=messages, tools=tool_schemas)

        # 3. 空响应自愈（例如推理模型只吐了 thinking 未吐正文也未调工具）
        if not resp.tool_calls and not (resp.content or "").strip():
            if empty_recoveries < 2:
                empty_recoveries += 1
                messages.append({"role": "user", "content": "请继续给出明确的工具调用或最终回答。"})
                continue
            break

        # 4. 正向终止条件：模型不再请求工具，检查无并发新追问后返回最终答案
        if not resp.tool_calls:
            if has_pending_followup():
                messages.append({"role": "user", "content": pop_pending_followup()})
                continue
            return resp.content

        # 5. 必须先追加带 tool_calls 的 assistant 消息，与后续 tool 返回严格成对
        messages.append({
            "role": "assistant",
            "content": resp.content,
            "tool_calls": resp.tool_calls,
        })

        # 6. 执行工具（工程加分点：连续安全只读工具并行、写/命令工具串行，单工具异常捕获不崩循环）
        results = await execute_tools_by_side_effect(resp.tool_calls, tools)

        # 7. 将每个工具结果按原顺序写回上下文，超长输出留头尾截中间
        for call, result in zip(resp.tool_calls, results):
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "name": call.name,
                "content": truncate_head_tail(result),
            })

    # 8. 达到 max_steps 仍未收敛：兜底做一次无工具总结返回，防止死循环烧钱
    fallback = await call_llm(
        messages=messages + [{"role": "user", "content": "已达最大步数，请基于已有信息直接总结回答。"}],
        tools=None,
    )
    return fallback.content
```

#### 2. Java 工程版关键片段（副作用切批执行 + 异常回灌）

```java
public List<ToolObservation> executeBySideEffect(List<ToolCall> calls, ToolRegistry registry) {
    List<ToolObservation> orderedResults = new ArrayList<>(calls.size());
    int i = 0;
    while (i < calls.size()) {
        if (registry.isConcurrencySafeReadOnly(calls.get(i).name())) {
            // 收集连续只读工具形成并发批次，最大化提速同时绝不跨写操作重排
            int j = i;
            while (j < calls.size() && registry.isConcurrencySafeReadOnly(calls.get(j).name())) j++;
            List<ToolCall> readBatch = calls.subList(i, j);
            List<CompletableFuture<ToolObservation>> futures = readBatch.stream()
                .map(c -> CompletableFuture.supplyAsync(() -> safeInvoke(c, registry), readPool))
                .toList();
            futures.forEach(f -> orderedResults.add(f.join())); // 严格按原顺序写回
            i = j;
        } else {
            // 写文件 / 执行命令 / 外部变更严格串行执行，保因果一致性
            orderedResults.add(safeInvoke(calls.get(i), registry));
            i++;
        }
    }
    return orderedResults;
}

private ToolObservation safeInvoke(ToolCall call, ToolRegistry registry) {
    try {
        String raw = registry.execute(call.name(), call.arguments());
        return ToolObservation.ok(call.id(), call.name(), truncateHeadTail(raw, 10_000));
    } catch (Exception ex) {
        // 绝不直接 throw 崩掉主循环：把精简可纠错异常作为观察喂回给模型
        return ToolObservation.error(call.id(), call.name(), "TOOL_ERROR: " + ex.getMessage());
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **工程加分点 1 — 工具失败不直接 `raise` 崩掉循环**：捕获异常把错误信息作为 `tool` 结果喂回模型，让模型自己改参数或换策略，同时记录连续相同错误次数防死循环。
2. **工程加分点 2 — 调用与返回严格成对**：`assistant(tool_calls)` 和对应的每条 `tool(tool_call_id)` 必须匹配且后续裁剪历史时整组进出，否则主流 API 直接报 400。
3. **工程加分点 3 — 并发切批严禁跨写操作重排**：如果同轮返回 `[read A, write A, read A]`，只能各自单独执行，**绝不能把两个 `read A` 合并到 `write A` 前面并行**，否则破坏读写因果序！只能对**相邻连续**的只读工具合批。
4. **工程加分点 4 — 步数上限兜底记得传 `tools=None`**：如果达到 `max_steps` 兜底总结时还把 `tools` 传给模型，模型可能再次吐出 `tool_calls` 而不吐总结文本。

---

### 八、连续追问与延伸

1. **追问 1**：这套 ReAct Loop 外面再包上权限、沙箱、断点续跑和验证闭环，是不是就是常说的 **Agent Harness**？（→ 详见 `G-HRN-01`）
2. **追问 2**：如果模型没触发报错，但在 `max_steps` 内反复“换个参数干同一件事”陷入语义死循环，怎么写检测函数提前熔断？（→ 详见 `G-SEC-01`）
3. **追问 3**：循环跑到一半容器挂了或用户点了停止按钮，Checkpoint 恢复和取消信号传播怎么做？（→ 详见 `G-HRN-02`、`K-21`）

---
