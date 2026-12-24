---
id: G-PLN-01
tier1: general
project_id: null
module: 02-reasoning-planning
subtopic: ReAct、Plan-and-Execute、Reflection 与 Workflow 选型对比
qtype: 技术对比题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
- note_id: SEED-001
  company: 小红书
  role: Agent 与全栈方向
  round: 二面
  original_phrasing: "ReAct 模式和 Plan 模式有什么区别？两种 Agent 执行方式分别适用于哪些场景？"
- note_id: XHS-002
  company: 美团
  role: Agent开发
  round: 一面
  original_phrasing: "整体Agent流程使用workflow，为什么该场景适合workflow？Agent执行流程有哪些形式，相互差异是什么？"
- note_id: XHS-003
  company: 小红书
  role: Agent开发
  round: 二面
  original_phrasing: "Workflow和你说的自治agent的区别？"
- note_id: XHS-011
  company: 美团
  role: AI全栈工程师
  round: 未知
  original_phrasing: "使用固定脚本工作流是否可行？"
- note_id: XHS-016
  company: 百度
  role: Agent开发
  round: 一面
  original_phrasing: "你能说一下你对 ReAct 的理解吗"
- note_id: XHS-017
  company: 百度
  role: Agent Harness
  round: 一面/二面/三面
  original_phrasing: "自研 ReAct 是怎么解决框架带来的问题的？"
- note_id: XHS-033
  company: 携程
  role: Agent开发
  round: 一面
  original_phrasing: "workflow 和 ReAct 的特点，什么场景使用"
- note_id: XHS-035
  company: 联想
  role: AI Agent开发
  round: 二面（技术主管面）
  original_phrasing: "ReAct 和 Plan-and-Execute 两种思路，分别会在什么业务场景选？各自短板是什么？"
chains: []
keeper_status: 已实现
keeper_refs:
- path: keeper/agent/loop/main.py
  note: ReAct 迭代执行主循环
- path: keeper/orchestrator/service.py
  note: 宏观确定性状态机编排（Workflow 套 Agent）
tags:
- ReAct
- Plan-and-Execute
- Reflection
- Workflow
- 技术选型
title: "ReAct、Plan-and-Execute、Reflection 与确定性 Workflow 的原理、优缺点与业务选型边界是什么？"
oral_script: |-
  这四种模式本质上是沿着**“确定性 vs 探索自由度”**的光谱排列的，没有绝对优劣，核心看业务路径是否可预知、任务步数多长、容错成本多高。

  先讲四种模式的底层机制：
  1. **确定性 Workflow（DAG）**：路径在代码或编排图里写死，LLM 只在局部节点做分类、抽取或生成。优点是延迟稳、成本低、强审计；短板是遇到计划外异常就卡死，无法开放探索。
  2. **ReAct（Reason + Act）**：单步交替“思考 → 调工具 → 看观察结果 → 再思考”。优点是反应极快、天然适应未知环境（比如查日志排障、读代码修 Bug）；短板是**缺乏全局视野**，任务超过十几步时容易短视、反复试探或目标漂移，且每步都要带全量历史反复调用大模型。
  3. **Plan-and-Execute（规划-执行）**：先由 Planner 一次性拆出完整子任务 DAG，再由 Executor 逐个执行（甚至并行执行无依赖子任务），必要时触发 Re-plan。优点是全局可控、支持并发与大小模型分工（强模型做 Plan、快模型执行子步）；短板是**如果前期信息不足，拍脑袋拆出来的 Plan 很容易在第一步就作废**，而且多了一次规划开销。
  4. **Reflection（反思/自检）**：在执行或产出后引入独立 Critic / 确定性验证器（如单测、编译器、规则校验）评审结果，把错误反馈打回重写。注意工程上**优先用外部硬验证（代码跑单测、SQL 语法检查）驱动反思**，少依赖同模型“自己夸自己”的纯文本自我反思。

  业务选型上我按三个维度切分：**流程固定、强合规、高并发的选 Workflow；信息不明、强探索、需要边看边试的选 ReAct；步骤清晰且长、可并行拆解、需要展示进度给用户的选 Plan-and-Execute；对最终产出质量要求极高的（代码/报告/SQL）在尾部叠加确定性 Reflection**。而在真实生产系统（包括我做的 Keeper）里，最稳妥的是**混合架构**：外层用确定性状态机管工单生命周期，内层修码 Worker 用 ReAct 自由探索，最后用隔离环境单测做硬 Reflection 验收。
---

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
