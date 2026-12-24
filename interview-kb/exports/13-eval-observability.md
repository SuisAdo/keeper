# 13. Agent 评测与可观测性

## G-EVL-01. 如何从零构建公平的 Agent Benchmark 与黄金集？如何用 LLM-as-a-Judge + Rubric 评估非确定性输出与幻觉，并解决同源模型盲点与评分标准漂移？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`37` 篇（京东, 华为, 字节跳动, 字节跳动（剪映）, 字节跳动（抖音）, 小米, 快手, 拼多多, 携程, 月之暗面（Kimi）, 滴滴, 百度, 网易互娱, 美团, 联想, 腾讯, 腾讯元宝, 腾讯（IEG）, 腾讯（WXG）, 蚂蚁集团, 通义千问（阿里）, 阶跃星辰, 阿里巴巴（淘天））

### 1～2 分钟面试口播

> 评测（Eval）是 Agent 从“凭感觉调 Prompt”走向工程化的命门。先纠正一个常见误解：**Benchmark 不只是几百条题目的数据集，它等于“分层测试集 + 隔离可复现运行环境 + 确定性/模型混合评分器（Grader）+ 统计口径与消融基准”四件套**。

从零建黄金集（Golden Set）一般按四步走：第一，**分层采样覆盖真实分布**——不是全凭脑补造题，而是按 60% 线上高频真实流量 + 25% 长尾困难/多跳场景 + 15% 对抗边界/安全/拒答样本配比，冷启动先建 50～100 条高信噪比核心回归集跑通 CI，成熟期扩到 300～1000 条并严格拆出 **Dev 调优集**和 **Holdout 盲测集**（防过拟合刷榜）；第二，**控制环境变量保公平**——对比两个 Agent 方案时，必须锁定数据快照、工具 Mock/沙箱基线、相同预算上限和评测窗口，并跑多次计算 `pass@k` 或均值±置信区间，排除非确定性采样波动；第三，**评估分层：确定性优先，LLM-as-a-Judge 兜底**——凡是能用代码判定的（单元测试通过、JSON Schema、SQL 结果集比对、关键工具调用轨迹、引用条款是否存在）全部写确定性规则断言；开放式文本质量、推理合理性、幻觉忠实度才交给 **LLM-as-a-Judge**。

用好 LLM-as-a-Judge 的关键是**“细粒度原子 Rubric + 逐条二值/锚点打分 + 证据引用”**，千万不要让裁判笼统打“1 到 10 分”。把复杂标准拆成逐条可核验的检查项（比如合同审阅拆成：是否抽全 3 个核心违约条款、风险定级是否准确、每个结论是否给出真实原文出处、是否存在无依据幻觉断言），要求裁判先引用轨迹证据再逐项判 `Pass/Fail`。

针对面试最爱深挖的两大高阶难题：
- **解决同源模型盲点（Self-Preference Bias）与位置/长度偏置**：① 严格实行**跨家族异构裁判**（绝不用同一个模型既当选手又当裁判），高敏感场景用多裁判 Panel 多数表决；② 成对比较（Pairwise）时做 **A/B 位置互换（Position Swapping）**，两次结论矛盾则判平局或转人工；③ 用显式 Rubric 约束“不得奖励冗长废话”抑制长度偏置。
- **解决评分标准漂移（Judge Drift）与一致性校验**：固定裁判模型快照版本号、`temperature=0` 与 Prompt 版本，维护一份 50～100 条由领域专家双盲标注的 **Meta-Eval 裁判校准集**；每次修改 Rubric 或升级裁判模型前，先算裁判与人类专家的 **Cohen's Kappa（要求 ≥ 0.75～0.8）或精确率/召回率**，达标才允许上线，线上持续抽检人类复核防止规则随业务演化静默失效。

### 一、考察点

1. **评测体系化深度（全题库最高频 18 份真题）**：能否讲清 Benchmark 组成、数据集量级与来源、确定性指标与非确定性输出的评估分层，以及如何排除随机波动。
2. **LLM-as-a-Judge 实战经验**：不只是喊“用大模型打分”，而是真正知道原子 Rubric、位置偏置、长度偏置、同源偏置以及用人类标注校准裁判一致性（Meta-Eval）。
3. **幻觉评估与缓解闭环**：能按“检索/获取幻觉 vs 生成幻觉”拆分评估指标（如 Claim Decomposition + NLI/Faithfulness 核验），并区分结果评估与过程轨迹评估。

---

### 二、核心概念与动机

为什么传统软件的单元测试（`assert output == expected`）在 Agent 上不够用？
1. **输出非确定性与多解性**：同一道需求，模型写出两种不同风格的代码或两段不同措辞的回复可能都是正确的；
2. **过程与结果脱钩**：有时 Agent 蒙对了最终答案，但中间调用了高危工具、走了 15 步冤枉路烧了 5 倍 Token（**过程不合格**）；有时中间推理完全合理，只在最后一步格式写错；
3. **随机波动与假提升**：不锁随机性、样本太少（只跑 10 条）时，改一个逗号成绩从 70% 涨到 80% 很可能只是采样噪声；
4. **幻觉隐蔽性强**：模型生成的答案文笔极好、逻辑自洽，却凭空编造了一个不存在的法条编号、函数名或数据指标。

---

### 三、底层实现原理

#### 端到端 Agent 评测与裁判校准架构

```mermaid
flowchart TB
    subgraph Data["1. 分层数据资产"]
        D1["线上真实流量采样 (60%)"]
        D2["多跳/长尾/历史Badcase (25%)"]
        D3["安全/拒答/对抗边界 (15%)"]
        D1 & D2 & D3 --> SPLIT["版本化切片<br/>Dev 调优集 vs Holdout 盲测集"]
    end

    subgraph Runner["2. 公平隔离执行器"]
        SPLIT --> ENV["锁定基线环境<br/>固定数据快照 / 工具Mock或沙箱 / 相同预算"]
        ENV --> RUN["多轮运行 (N=3..5)<br/>输出 Trajectory + Final Artifact + Cost/Latency"]
    end

    subgraph Grader["3. 三级混合评分器"]
        RUN --> G1["L1 确定性代码断言<br/>单测/AST/Schema/引用存在性/成本阈值"]
        RUN --> G2["L2 幻觉与过程核验<br/>Claim拆解 -> 证据忠实度(Faithfulness)<br/>工具调用准确率 / 循环检测"]
        RUN --> G3["L3 跨家族 LLM-as-a-Judge<br/>原子化 Rubric (二值/锚点) + 位置互换"]
    end

    subgraph Calib["4. Meta-Eval 裁判防漂移校准"]
        HUMAN["领域专家标注校准集 (50-100条)"] --> KAPPA["计算与人工一致率<br/>Cohen's Kappa >= 0.78 / F1"]
        G3 --> KAPPA
        KAPPA -- "一致率跌破阈值" --> TUNE["修正 Rubric / 更换裁判模型"]
    end

    G1 & G2 & G3 --> REPORT["消融对照报告<br/>Pass@k / 均值±标准差 / 成本-质量帕累托图"]
```

#### 1. 怎么科学判断“出现了幻觉”？
工程上判断幻觉不能凭肉眼，核心采用 **Claim-Level 证据核验（原子断言拆解）**：
1. **拆解断言**：将模型回答拆解为若干条独立事实陈述 $c_1, c_2, \dots, c_m$（例如“条款 4.2 规定违约金为 15%”“接口 A 支持批量幂等”）；
2. **检索/证据对齐**：把每条断言与本次轨迹中实际获取的上下文（RAG 召回文档、工具返回 JSON、代码原文）逐一比对：
   - **Supported（有据可依）**：能从上下文直接推导；
   - **Contradicted（事实矛盾）**：与原文/工具返回相悖（高危幻觉）；
   - **Unsupported（无中生有）**：上下文完全没提，模型自行脑补（编造幻觉）；
3. **量化指标**：$\text{Faithfulness} = \frac{\text{Supported Claims}}{\text{Total Claims}}$，结合确定性的 **Citation Grounding Check**（检查模型引用的文件名、行号、条款号、URL 是否 100% 真实存在于本次工具返回中）。

#### 2. 代码类经典 Benchmark 与 Agent 业务评测的对比
- **HumanEval / MBPP**：单函数级代码补全，数据包含 `prompt + canonical_solution + hidden unit tests`，用 **`pass@k`**（生成 $n$ 次采样中至少 1 次通过全部隐藏单测的无偏估计）评估；
- **APPS / SWE-bench**：前者偏向算法竞赛多难度分级，后者则是真实 GitHub 仓库级 Issue 修复（容器内应用 Patch 后跑 `FAIL_TO_PASS` 与 `PASS_TO_PASS` 回归测试）；
- **业务 Agent 评测**：不仅要测最终结果（Outcome），更要测**轨迹过程指标**（Tool Selection Accuracy、参数合法率、冗余步数、违禁操作率、拒答准确率）与**系统指标**（P95 延迟、单任务美元成本）。

---

### 四、实例推演

#### 实战：合同审阅 Agent 的多维评测设计（蚂蚁高频真题口径）

| 评估维度 | 评分方式 | 核心指标定义 | 典型防作弊/防漏检设计 |
| :--- | :--- | :--- | :--- |
| **条款抽取** | 确定性 + 语义匹配 | Clause Recall / Precision / F1 | 检查是否漏抽隐蔽在附件或免责声明里的违约条款 |
| **风险召回与定级** | 专家标准清单对比 | 高危风险 Recall（红线指标，漏报代价远高于误报） | 给“漏报重大合规风险”设置一票否决（Zero-tolerance）扣分项 |
| **引用准确性** | 确定性代码校验 | Citation Exact Match Rate | 代码校验模型给出的“第 X 条第 Y 款原文摘录”是否在原合同里逐字存在，杜绝编造条款 |
| **修改建议可用性** | 跨家族 LLM-as-a-Judge + Rubric | 按 4 条原子 Rubric 判定（合法性、可落地性、不引入新风险、无幻觉） | 裁判模型固定版本 + 温度 0，每月抽 30 条让法务专家盲审校准 Kappa |

---

### 五、方案对比

#### 解决 LLM-as-a-Judge 四大经典偏置的工程对策表

| 偏置/漂移类型 | 具体表现 | 工程根治方案 |
| :--- | :--- | :--- |
| **同源偏置（Self-Preference）** | GPT 裁判偏爱 GPT 生成的腔调，Claude 裁判偏爱 Claude 风格 | **严格跨家族异构裁判**（如被测用模型 A，裁判用独立家族模型 B，核心变更用 3 模型 Jury 多数投票） |
| **位置偏置（Position Bias）** | Pairwise 对比 A vs B 时，裁判天然偏向排在前面（或后面）的选项 | **双向互换评测（A-B 与 B-A 各跑一次）**，只有两次一致胜出才计胜，否则记平局或升级人工 |
| **长度/华丽度偏置（Verbosity Bias）** | 回答写得越长、格式越像八股文，得分越高，哪怕废话连篇 | 改用**原子化 Checklist 二值打分（0/1）**代替模糊的 1–10 印象分，并设置“冗余无关信息扣分项” |
| **评分标准漂移（Judge Drift）** | 厂商静默升级模型权重或团队随意改裁判 Prompt，导致历史分数不可比 | **锁死裁判快照版本号 + 温度 0 + Git 管理 Rubric + Meta-Eval 人类标注校准集定期算 Cohen's Kappa** |

---

### 六、工程实现

#### Python：混合 Grader（确定性引用防幻觉校验 + 原子 Rubric Judge + 位置互换校验）

```python
from dataclasses import dataclass
from typing import Any


@dataclass
class EvalRubricItem:
    id: str
    criterion: str
    critical: bool = False  # True 表示一票否决（如存在严重幻觉或越权）


def check_citations_deterministic(answer_citations: list[dict[str, str]], source_docs: dict[str, str]) -> float:
    """确定性幻觉拦截：核验每条引用出处是否真实存在于本次召回/工具返回原文中。"""
    if not answer_citations:
        return 1.0
    valid = 0
    for cite in answer_citations:
        doc_text = source_docs.get(cite.get("doc_id", ""), "")
        quote = cite.get("quote", "").strip()
        if quote and quote in doc_text:
            valid += 1
    return valid / len(answer_citations)


def pairwise_judge_debiased(
    judge_llm: Any,
    question: str,
    answer_a: str,
    answer_b: str,
    rubrics: list[EvalRubricItem],
) -> str:
    """位置互换去偏 Pairwise Judge：仅当 (A,B) 与 (B,A) 结论一致时判胜，否则判 TIE。"""
    rubric_text = "\n".join(f"- [{r.id}] {r.criterion}" for r in rubrics)

    def _run_once(first: str, second: str) -> str:
        prompt = (
            f"请严格按以下检查项对比两份回答（禁止偏爱冗长废话，必须先引证据再判胜负）：\n{rubric_text}\n\n"
            f"问题：{question}\n[回答1]\n{first}\n\n[回答2]\n{second}\n"
            f"输出 JSON：{{\"winner\": \"1\"|\"2\"|\"TIE\", \"evidence\": \"...\"}}"
        )
        res = judge_llm.call_json(prompt, temperature=0.0)
        return res.get("winner", "TIE")

    r1 = _run_once(answer_a, answer_b)  # 1=A, 2=B
    r2 = _run_once(answer_b, answer_a)  # 1=B, 2=A

    if r1 == "1" and r2 == "2":
        return "A"
    if r1 == "2" and r2 == "1":
        return "B"
    return "TIE"  # 互换后矛盾，成功拦截位置偏置！
```

---

### 七、易混淆点

1. **误区：用同一套数据集既天天调 Prompt 又当最终汇报成绩单。**
   - **纠正**：这叫**测试集过拟合（Test-Set Contamination / Overfitting）**。线上真实泛化能力很快就会退化。必须严格区分 `Dev Set`（允许看 Badcase 反复调优）和 `Holdout Set`（封存盲测，仅发版前跑一次验真），并持续按周从线上新增真实难例滚动刷新。
2. **误区：证明优化有效只要跑一遍评测集发现准确率涨了 3% 就行。**
   - **纠正**：如果样本量只有 50 条，3% 仅对应 1.5 条样本，完全在 LLM 随机噪声范围内！必须同时做**多次重复采样（如 3～5 次看标准差）+ 配对检验（McNemar's test / Bootstrap 置信区间）+ 消融实验（逐一关闭改动的模块，验证每个优化点真实贡献了多少收益）**。

---

### 八、高频连续追问

1. **追问**：*“如果评测集覆盖不全，上线后才暴露出盲区，怎么尽早发现并补齐？”*
   - **思路**：建立**线上线下双向评测联动**：① 线上对全量或抽样流量跑轻量无参考质检（工具报错率、循环熔断率、用户显式点踩、用户同一问题紧接着重试/改写、人工接管率）；② 对高风险/低分/被用户修改过的线上轨迹做聚类分析，按周抽样人工脱敏标注，作为新的回归 Case 固化回黄金集（Regression Flywheel），确保同一个线上 Badcase 永远不会复发两次。
2. **追问**：*“如果你们的优化同时省了 40% Token，但成功率微跌了 1%，你怎么决策要不要上线？”*
   - **思路**：不拍脑袋，先做**失败样本归因分类**：看跌掉的 1% 是可接受的非核心格式小瑕疵，还是核心高危漏检/幻觉（红线指标一票否决）；其次画**成本-质量帕累托曲线**，如果是可以通过“小模型路由 + 置信度升级大模型”把这 1% 兜回来的，就补上兜底规则再灰度放量，绝不盲目拿核心质量换便宜。

---

## G-EVL-02. Agent 全链路可观测性（Tracing）核心关注哪些指标？海量 JSONL 日志如何排查 Badcase，并建立“评测 → 归因 → 策略迭代”的数据闭环？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`19` 篇（小米（miclaw）, 小红书, 快手, 携程, 月之暗面（Kimi）, 百度, 网易互娱, 美团, 联想, 腾讯, 腾讯元宝, 通义千问（阿里）, 阿里云）

### 1～2 分钟面试口播

> 传统微服务的 Tracing 只看接口耗时和 HTTP 状态码，但 Agent 的核心痛点在于**“接口全部返回 200 OK，结果却答错了、绕远路了或者烧了十倍钱”**。所以 Agent 全链路可观测性必须按 `Trace（一次任务）→ Turn（一轮交互）→ Span（LLM 调用 / 工具执行 / 检索 / 压缩 / 路由 / 子 Agent）` 建树，重点盯住**四大类核心指标**：
1. **结果与质量指标**：任务完成率、工具调用成功率、格式校验首次通过率、用户点踩/人工接管率、幻觉/拒答命中率；
2. **轨迹效率指标**：平均/P95 步数（Steps per Task）、循环熔断触发率、工具报错重试率、上下文压缩触发次数；
3. **性能延迟指标**：队列等待时间、LLM 首字延迟（TTFT）、单 Token 生成耗时（TPOT）、工具耗时占比、端到端 P50/P95/P99；
4. **成本与缓存指标**：输入/输出 Token、**Prompt Cache 命中率（`cached_tokens / prompt_tokens`）**、单任务美元成本。

面对线上每天产出的**海量 JSONL 轨迹日志**，千万不能靠人肉 `grep` 翻原始大文件——而且 JSONL 里常常塞了几十 KB 的重复历史 Prompt 和工具输出，磁盘和检索都会炸。工程落地要走**“冷热分离 + 索引摘要 + 异常聚类”**：
- **存储分层**：原始大 Payload（完整 Prompt/Tool Output）去重后落对象存储（OSS/S3）或按引用哈希存一份；JSONL 写入时同步抽出一份轻量化元数据索引进 **ClickHouse / Elasticsearch / SQLite FTS**（只建 `trace_id、status、error_code、steps、cost、cache_ratio、tools_used、failure_stage` 等结构化字段）；
- **高效排查**：先用 SQL/聚合仪表盘筛选异常漏斗（如 `status!=ok`、`steps>15`、`tool_error_count>0`、`cost>P95`），再点击单条 `trace_id` 拉出时间轴瀑布图和精简版 Diff 轨迹，一键还原每一轮的输入、思考、工具入参与返回；开源/商用生态上可基于 **OpenTelemetry GenAI 语义规范**对接 **Langfuse / Arize Phoenix / Jaeger + ClickHouse**。

找到 Badcase 后最关键的是**精准归因（判断究竟是 Prompt 问题、工具接口问题还是模型能力边界）**：
- 查轨迹里模型拿到正确信息却没遵守规则，改一下指令就能立刻修好 → **Prompt / Schema 描述歧义**；
- 查工具报错参数合法但接口超时、字段返回不规范、错误信息含糊导致模型乱猜 → **工具接口 / 环境工程问题**；
- 查上下文干净、指令清晰、工具返回正确，模型在强约束下仍反复逻辑推理出错 → **模型能力边界**（需拆解步骤、引入确定性代码工具或升级更强模型）。

最后形成**“线上观测 → 自动采样聚类 → 根因分类打标（Error Taxonomy）→ 定向修复（改工具/改检索/改 Prompt/加护栏）→ 沉淀进离线黄金回归集 → CI 门控验证 → 灰度放量”**的飞轮闭环，让每一次线上踩坑都变成系统的永久免疫力。

### 一、考察点

1. **Agent 专属可观测性指标体系**：不仅知道延迟和报错率，还懂得监控 `Steps`、`Cache Hit Ratio`、轨迹循环率、工具参数错率和过程信用分配（Credit Assignment）。
2. **大数据量日志治理能力**：解决“几百 MB～几十 GB 的 JSONL 日志根本打不开、翻不动”的真实工程痛点（冷热分离 + 索引聚合 + 轨迹瀑布图还原）。
3. **Badcase 归因与闭环思维**：面对一个失败的 Case，能否系统区分“Prompt 问题 vs 工具接口问题 vs 检索问题 vs 模型能力边界”，而不是盲目靠玄学改提示词。

---

### 二、核心概念与动机

一条完整的 **Agent Trajectory（执行轨迹）** 不只是聊天记录，它必须能够**离线完整还原任务执行现场**，标准字段包括：
- **全局头信息**：`trace_id`、`session_id`、`tenant_id`、`agent_version`、`prompt_version`、`model_id`、`start_ts / end_ts`、`final_status`、`total_cost_usd`；
- **步级 Span 数组（`spans[]`）**：每个 Span 含 `span_id`、`parent_span_id`、`span_type`（`route / retrieve / llm / tool / compress / subagent / hitl`）、`input_ref`（或截断预览）、`output_ref`、`latency_ms`（LLM 额外含 `ttft_ms`、`prompt_tokens`、`cached_tokens`、`completion_tokens`、`reasoning_tokens`）、`error_type`、`retry_count`；
- **状态与评测挂钩字段**：`context_snapshot_hash`、`loop_warnings`、`human_feedback`、`auto_eval_scores`。

---

### 三、底层实现原理

#### 1. “观测 → 归因 → 沉淀 → 回归迭代”数据飞轮

```mermaid
flowchart LR
    PROD["线上 Agent 运行<br/>(OTel GenAI SDK 异步埋点)"] --> HOT["热索引层: ClickHouse / ES<br/>(trace_id, steps, cost, cache_ratio, err_code)"]
    PROD --> COLD["冷存储层: OSS / S3 + 内容去重<br/>(完整 Raw Prompt / Tool Output JSONL)"]

    HOT --> TRIAGE["异常自动漏斗 & 聚类<br/>(失败 / 高步数 / 死循环 / 踩 / 高成本)"]
    COLD --> REPLAY["轨迹瀑布图还原器<br/>(单步 Input/Think/Tool/Output 回放)"]
    TRIAGE --> REPLAY

    REPLAY --> TAX{"根因四分类归因"}
    TAX -- "工具报错/Schema含糊" --> FIX1["修工具契约 & 报错指引"]
    TAX -- "召回缺证据/噪点多" --> FIX2["修 Chunk / 检索 / Rerank"]
    TAX -- "指令歧义/漏约束" --> FIX3["改 Prompt / Few-shot"]
    TAX -- "复杂推理超限" --> FIX4["拆步骤 / 升强模型 / 蒸馏"]

    FIX1 & FIX2 & FIX3 & FIX4 --> GOLDEN["沉淀为新回归 Case -> 黄金集"]
    GOLDEN --> CI["CI 离线 Benchmark 门控<br/>(Pass Rate & 成本/延迟对比)"]
    CI -- "达标放量" --> PROD
```

#### 2. 多步轨迹信用分配（Credit Assignment）：定位“究竟哪一步带偏了全局”
一个跑了 16 步最终失败的轨迹，往往不是第 16 步才出错，而是第 4 步就埋下了祸根（**Root Failure Step**）：
- **倒序因果回溯法**：从最终错误结果往前倒推——最终回答错了是因为第 12 步改错了文件 → 第 12 步改错是因为第 7 步读错了一个同名文件 → 第 7 步读错是因为第 4 步 `grep` 返回被截断且没给出路径提示。**第 4 步才是真正需要修复的根因节点**；
- 自动化规模归因时，可用“错误分类规则 + 离线诊断裁判 LLM（给定完整轨迹和标准答案，输出 `first_divergent_step` 与 `root_cause_category`）”把 1000 条失败轨迹自动聚成 Top 5 根因簇，集中火力修占比最高的那一类。

---

### 四、实例推演

#### 实战：工具调用错了，如何快速判断是 Prompt 问题、接口问题还是模型能力边界？

假设线上出现高频 Badcase：Agent 调用 `query_orders(start_date, end_date, status)` 连续报错或查不出数据。按三步对照诊断：
1. **检查工具接口与 Schema（先查确定性工程层）**：
   - 看 `tool_call` 参数：模型传了 `start_date="2026-10-01"`，接口返回 `400 Invalid Parameter`，却没写原因——查代码发现后端要求传 13 位毫秒时间戳，而 Tool Schema 描述里只写了 `type: string, description: "开始时间"`！
   - **归因**：典型的 **Schema 定义不清 + 报错信息不可行动（Non-actionable Error）**。修复：在 Schema 里写明 `format: YYYY-MM-DD` 或服务端兼容 ISO 日期，报错返回明确提示 `start_date must be YYYY-MM-DD`。
2. **检查 Prompt 与上下文（再查信息供给层）**：
   - 若接口规范清晰，但用户说“查上周订单”，模型却传了 `2024-05-01`——回放轨迹发现 System/Runtime 上下文压根没给“今天是几号”，或者压缩把时间锚点丢了。
   - **归因**：**上下文信息缺失 / Prompt 缺规则**。修复：尾部动态注入当前日期基准。
3. **排除上述两项后的对照验证（锁定模型能力边界）**：
   - 保持完全相同的干净上下文、清晰 Schema 和正确工具反馈，把同一条轨迹现场离线重放给更强旗舰模型（如从 8B 换到旗舰模型）：如果旗舰模型 1 步做对、当前小模型反复调错且即使加了 Few-shot 仍不稳定，就实锤是**模型能力边界**。修复：把复杂多条件拼装拆成更原子化的工具，或该类意图路由升级到大模型。

---

### 五、方案对比

#### 主流 Agent 可观测性方案选型对比

| 方案 | 核心特点 | 优势 | 局限与适用场景 |
| :--- | :--- | :--- | :--- |
| **自研轻量化 JSONL + SQLite/DuckDB + 本地/Web 面板** | 极低侵入（<3ms 异步刷盘）、零外部重组件 | 非常适合本地 Coding Agent、早期项目、离线评测回放 | 大规模高并发分布式检索与多租户权限需自行演进 |
| **Langfuse（开源 / 自托管）** | 专为 LLM/Agent 设计，支持 Trace 树、Prompt 版本、在线评测与成本核算 | 开箱即用、支持 OpenTelemetry 接入、生态成熟 | 重度自定义轨迹 Diff 或超高吞吐时需做好 ClickHouse 运维 |
| **Arize Phoenix / LangSmith** | 强大的轨迹可视化、自动聚类与 Eval 集成 | LangSmith 与 LangGraph 深度绑定；Phoenix 开源且 OTel 原生友好 | LangSmith 闭源商业化强绑定生态；数据合规敏感企业常需私有化替代 |
| **OpenTelemetry（OTel GenAI）+ ClickHouse + Grafana** | 云原生标准协议，与 Java/Go 微服务现有可观测体系无缝打通 | **大厂后端首选**：Agent Span 与下游 DB/RPC/MQ Span 共用同一 `trace_id` 端到端贯通 | 需要自建或二次开发面向 Prompt/Trajectory 审阅的专属前端视图 |

---

### 六、工程实现

#### Python：海量 JSONL 轨迹日志“热索引元数据 + 冷内容寻址去重”双写采集器

```python
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any


class HybridTrajectoryLogger:
    """
    解决海量 JSONL 膨胀与难排查问题：
    1. 大段重复 Prompt/Tool Output 按 SHA-256 内容寻址去重落冷存储；
    2. 结构化高维指标同步写入索引库（单机 SQLite / 线上 ClickHouse），支持毫秒级漏斗筛选。
    """

    def __init__(self, blob_dir: Path, db_path: Path):
        self.blob_dir = blob_dir
        self.blob_dir.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path))
        self.conn.execute("""
            CREATE TABLE IF NOT EXISTS trace_index (
                trace_id TEXT PRIMARY KEY,
                created_at REAL,
                status TEXT,
                steps INTEGER,
                tool_errors INTEGER,
                cache_hit_ratio REAL,
                total_cost_usd REAL,
                latency_ms REAL,
                failure_stage TEXT,
                blob_ref TEXT
            )
        """)
        self.conn.commit()

    def _put_blob_dedup(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        target = self.blob_dir / digest[:2] / f"{digest}.json"
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        return digest

    def record_trace(self, trace_id: str, summary: dict[str, Any], full_trajectory: dict[str, Any]) -> None:
        blob_ref = self._put_blob_dedup(full_trajectory)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO trace_index VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace_id,
                time.time(),
                summary["status"],
                summary["steps"],
                summary["tool_errors"],
                summary["cache_hit_ratio"],
                summary["total_cost_usd"],
                summary["latency_ms"],
                summary.get("failure_stage", ""),
                blob_ref,
            ),
        )
        self.conn.commit()

    def find_suspect_badcases(self, min_steps: int = 12, max_cache_ratio: float = 0.3) -> list[tuple]:
        """毫秒级漏斗捞取高风险 Badcase，无需扫描 GB 级 JSONL 文件。"""
        cur = self.conn.execute(
            """
            SELECT trace_id, status, steps, tool_errors, cache_hit_ratio, total_cost_usd, failure_stage
            FROM trace_index
            WHERE status != 'ok' OR steps >= ? OR tool_errors > 0 OR cache_hit_ratio < ?
            ORDER BY created_at DESC LIMIT 50
            """,
            (min_steps, max_cache_ratio),
        )
        return cur.fetchall()
```

---

### 七、易混淆点

1. **误区：把每一次 LLM 请求的完整 `messages[]` 全量追加写进 JSONL 日志。**
   - **纠正**：一个 20 步的 Agent 任务，如果每步都把全量 `messages` 写一遍，会产生 $O(N^2)$ 的平方级磁盘暴涨（单任务轻松几十 MB）。正确做法是**按消息 ID / 内容哈希去重，每步只记录增量新增的消息与工具输出**，回放时再增量拼接还原。
2. **误区：可观测性只用来出事后事后查日志。**
   - **纠正**：真正有价值的可观测性必须同时驱动**实时告警**（例如 Cache 命中率跌破 40%、某工具 5 分钟内错误率超 15%、单任务成本异常突刺）和**数据闭环**（自动把高频 Badcase 脱敏沉淀为回归测试用例）。

---

### 八、高频连续追问

1. **追问**：*“线上埋点写 Trace 日志，如果同步落盘或网络上报阻塞了主执行链路，反而拖慢了 Agent 怎么办？”*
   - **思路**：埋点必须**全异步、无阻塞、可降级**——内存环形队列/有界异步缓冲批量 Flush（Batch Span Processor），与主协程/业务线程解耦；即便监控后端彻底宕机，也只触发本地丢弃计数或降级写本地滚动文件，绝不阻塞或抛异常中断用户主请求（生产实践可把 Tracing 开销控制在几毫秒以内）。
2. **追问**：*“把线上真实用户轨迹回流进评测集，怎么处理里面的隐私数据（PII）和企业机密？”*
   - **思路**：在落冷存储和进入离线评测管道前，必须经过**自动化脱敏管道（DLP Scrubbing）**——正则 + NER 识别手机号、身份证、邮箱、API Key、真实客户姓名和内部敏感字段，替换为确定性伪匿名占位符（如 `<USER_001>`、`<API_KEY_REDACTED>`），且对核心客户数据严格遵循租户数据留存策略（Opt-out 租户严禁轨迹回流）。

---

## G-EVL-03. 业务 Agent 如何确保最终结论准确？面对“无历史数据冷启动、Critic 审校反馈、金额/日期标准化保真、语义错误感知与浅层归因”如何建闭环？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`7` 篇（字节跳动（剪映 CapCut）, 小红书, 美团, 腾讯, 蚂蚁集团, 阿里云）
- **Keeper 源码定位**：`keeper/orchestrator/worker/worktree_isolation.py`（状态：`综合`）

### 1～2 分钟面试口播

> 在真实业务落地（如数据分析、QA 用例生成、合同审阅、DAG 编排、运维排障）里，面试官最常拷打的一句话是：“**你怎么证明你的 Agent 算出来的结论、写的方案是真的对的，而不是一本正经地胡说八道？**”我的答案是构建**“确定性静态门禁 → 证据溯源双轨存储 → 独立 Critic 审校回流 → 冷启动合成与飞轮沉淀”**四层防线。

第一，**能用确定性程序验的，绝不交给 LLM 肉眼看**。比如剪映二面问的 AI 生成 DAG：上线前先过**图论静态校验**（Kahn 拓扑排序判环、孤立节点/重复节点检测、节点出参/入参 Schema 类型契约检查）；数据分析 Agent 必须“SQL 执行拿到确定性结果 + 交叉口径核对（如总额是否等于各分项之和）”，绝不让模型口算；合同抽取（蚂蚁二面）则采用**双轨保真 Schema**——同时存 `raw_text + 原文定位坐标（page/span）` 和正则/确定性解析产出的 `normalized_value`（统一币种、分位精度、ISO-8601 日期），防止模型改写数字且 100% 可回溯原件。

第二，**语法全过但“业务语义不对”怎么办？引入分层 Critic 审校闭环**。腾讯一面问的审核指标分三层：① 硬性业务不变量（如单测覆盖全部需求改动点、DAG 跑完目标表行数/金额守恒）；② 基于需求 Spec 拆解的 Checklist（逐条核对是否漏掉边界条件、异常流）；③ 独立 **Critic / Verifier Agent**（用不同 Prompt 甚至异构模型扮演挑刺者）。审核不合格时，绝不能只回一句“不行重写”，而是输出**结构化 Defect List（缺口条目 + 反例输入 + 违反规则编号）**反馈给执行 Agent 定向修补，并设最大返工轮次（如 2～3 轮）防无限扯皮。

第三，**新功能没有历史问题单怎么冷启动，以及如何防止排障 Agent 只停在表层原因？**冷启动时不靠历史库，而是从 **PRD 需求文档 + Git 代码 Diff + 接口契约** 抽取状态转移与边界条件（等价类、异常分支、权限越界、幂等并发），先用通用 QA/行业模板生成初版用例并标注低置信度供人工快审；线上用户指出错误或测试发现新 Bug 后，自动脱敏回流到问题单与黄金回归集形成飞轮。至于运维/排障 Agent 爱停在表层报错（如只说“接口 500 超时”），则靠 **强制 5-Why 假设-验证树**：在 SOP/Skill 里规定必须验证“现象 → 慢/错节点 → 资源/锁/GC/SQL 证据 → 变更关联”四层证据链，每跳结论必须附真实工具查询快照，缺少底层证据的结论直接被 Verifier 驳回要求继续下钻。

### 一、考察点

1. **业务交付级可靠性思维**：跳出纯模型对话，知道怎么用图论校验、财务守恒校验、证据锚点把概率型 LLM 约束到确定性业务 SLA 内。
2. **冷启动与数据飞轮能力**：面对“新功能无历史数据/无现成黄金集”的真实业务窘境，能给出基于 Spec/Diff 的冷启动设计与反馈回流机制。
3. **Critic 闭环工程化**：懂得审核指标如何量化、失败反馈如何结构化回传给主执行链路，避免无效反思死循环。
4. **解决“浅层归因”通病**：清楚如何通过强制假设-验证链条逼迫排障/分析 Agent 下钻到真正根因。

---

### 二、底层实现原理：四层业务准确性保障闭环

```mermaid
flowchart TB
    Spec["输入源: PRD 需求 / Git Diff / 合同原件 / 业务日志"] --> Exec["执行 Agent (Generator)<br/>生成用例 / 分析报告 / DAG / 根因诊断"]
    Exec --> L1["第1关: 确定性静态与结构门禁 (零 LLM 成本)<br/>DAG 拓扑判环 · Schema 契约 · 数值守恒 · 原文坐标存在性校验"]
    L1 -- "不通过 (精确报错)" --> Exec
    L1 -- "通过" --> L2["第2关: 沙箱干跑与动态验证<br/>SQL 试跑 / Shadow Replay / 合同双轨标准化比对"]
    L2 -- "异常" --> Exec
    L2 -- "通过" --> L3["第3关: 独立 Critic 审校 (对照需求 Checklist)<br/>核查需求覆盖率 · 幻觉无据断言 · 根因深度是否停在表层"]
    L3 -- "驳回: 返回结构化 Defect List<br/>(retry <= 2)" --> Exec
    L3 -- "通过" --> Out["交付业务结果 (附带可点击证据链与置信度)"]
    Out --> FB["用户纠错 / 线上失败回流<br/>→ 沉淀新规则 · 扩充问题单库与黄金回归集 (数据飞轮)"]
    FB -. "持续反哺" .-> L1 & L3
```

#### 1. 合同/金融数据标准化与原文双轨保真（蚂蚁二面 `XHS-020`）
金融、法务与电商场景最忌讳模型把“大写叁拾伍万伍仟元整”或“下月底前 15 个工作日”直接改写坏掉。正确的数据契约是**双轨字段 + 确定性后处理**：
- **抽原文不心算**：让 LLM 只负责抽取**逐字原串** `raw_text` 与字符偏移/页码 `source_span`（后置代码校验 `raw_text` 必须真实出现在对应页原文中，杜绝凭空编造）；
- **确定性规范化**：由专用规则解析器（中文大写金额转 `BigDecimal`、币种统一 ISO-4217、日期按合同基准日解析为 `YYYY-MM-DD`、比例转基点/小数）生成 `normalized` 字段，解析冲突或歧义（如“次月起算”无基准日）自动标 `needs_human_review: true`；
- **前端展示与审计**：业务计算读 `normalized`，人工复核鼠标悬停高亮原 PDF 的 `source_span` 对照 `raw_text`。

#### 2. AI 生成 DAG 语法过关但业务结果不对，如何自动感知？（字节剪映二面 `XHS-047`）
不能只靠人工肉眼测！分三步自动化拦截：
1. **静态图论校验**：运行拓扑排序（Kahn 算法）检测环路、不可达孤立节点、重复节点 ID、上下游字段类型不兼容；
2. **Shadow / 样例数据干跑（Dry-Run）**：用预置脱敏测试数据集在沙箱里实际跑通 DAG，校验**业务不变量（Domain Invariants）**——如输出非空、主键无重复、资金/行数守恒、分布未剧烈偏移；
3. **语义对齐抽检**：把“用户原始业务诉求 + DAG 结构摘要 + 干跑样例输入/输出”交给独立 Critic 核验“实际跑出的结果是否真的回答了用户需求”（抓出“把同比增长算成环比增长”这类语法全对但口径全错的静默 Bug）。

#### 3. 为什么排障 Agent 总只定位到表层原因，怎么逼它深挖根因？（`XHS-071`）
表层归因（如看到报错日志 `Read timed out` 就下结论“下游接口超时”）的根源是 LLM 倾向**过早收敛（Premature Stopping）**。解法是在 Skill/Harness 里植入**结构化 5-Why 证据门槛**：
- 把排障流程显式建模为 **证据阶梯**：`L1 现象指标（RT/错误率） → L2 链路定位（哪个下游/哪行慢） → L3 资源与状态（CPU/GC/连接池/慢 SQL/锁等待） → L4 变更与根因（近期发布/流量突刺/大 Key/代码缺陷）`；
- 在结束前由确定性 Verifier 检查诊断 JSON：如果只填写了 L1/L2 而未执行过 L3/L4 排查工具（且工具预算未耗尽），**直接拒绝输出最终报告**，并提示：“当前仅证实下游超时现象，尚未排查连接池等待、目标服务 GC/CPU 或慢 SQL，请继续验证假设”。

---

### 三、工程实现（Python：DAG 静态判环 + 合同双轨保真 Schema 示例）

```python
from collections import deque
from decimal import Decimal
from typing import Any


def validate_generated_dag(nodes: list[dict[str, Any]], edges: list[tuple[str, str]]) -> list[str]:
    """AI 生成 DAG 的确定性静态校验：节点重复、悬空边、环路检测（Kahn 拓扑排序）。"""
    errors: list[str] = []
    node_ids: set[str] = set()
    for nd in nodes:
        nid = nd["id"]
        if nid in node_ids:
            errors.append(f"DUPLICATE_NODE: 节点 {nid} 重复定义")
        node_ids.add(nid)

    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    indeg: dict[str, int] = {nid: 0 for nid in node_ids}
    for src, dst in edges:
        if src not in node_ids or dst not in node_ids:
            errors.append(f"INVALID_EDGE: 边 ({src} -> {dst}) 引用了不存在的节点")
            continue
        adj[src].append(dst)
        indeg[dst] += 1

    q = deque([nid for nid, d in indeg.items() if d == 0])
    visited = 0
    while q:
        u = q.popleft()
        visited += 1
        for v in adj[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)

    if visited != len(node_ids):
        cycle_nodes = [nid for nid, d in indeg.items() if d > 0]
        errors.append(f"CYCLE_DETECTED: DAG 存在环路，涉及节点 {cycle_nodes}")
    return errors


# 合同金额双轨保真结构体（原文溯源 + 规范化值分离，防幻觉篡改）
CONTRACT_AMOUNT_SCHEMA = {
    "field": "total_contract_amount",
    "raw_text": "人民币叁拾伍万伍仟元整（含税）",
    "source_span": {"page": 3, "char_start": 412, "char_end": 428},
    "normalized": {"amount": str(Decimal("355000.00")), "currency": "CNY", "tax_included": True},
    "verified_in_source": True,  # 后置确定性子串校验结果
    "needs_human_review": False,
}
```

---

### 四、高频连续追问

1. **追问（美团一面 `XHS-002`）**：*“新功能完全没有历史问题单时，测试用例 Agent 怎么保证覆盖了本次新需求改动，而不是生成一堆泛泛的模板用例？”*
   - **答法**：做**变更驱动的覆盖矩阵（Change-Driven Traceability Matrix）**——把本次需求 PRD 拆成原子需求点 `R1..Rn`，并把代码 PR Diff 拆成变更接口/分支 `C1..Cm`；要求 Agent 生成的每一条测试用例必须显式绑定 `covers_req_ids` 和 `covers_diff_hunks`，然后由确定性脚本校验覆盖率：任何未被至少一条正向用例 + 一条异常/边界用例覆盖的 `Ri` 或 `Cj` 自动标红打回补全；线上测试执行失败后，将“失败用例 + 真实缺陷根因 + 变更模块标签”结构化回流写入问题单库，下次同模块迭代自动召回历史高危坑位。
2. **追问（阿里云二面 `XHS-060`）**：*“用户在对话里指出‘你刚才查错了，应该是 B 方案’，系统能立刻把这条纠错写进全局知识库吗？”*
   - **答法**：**绝不能直接写入全局知识库（否则极易被个别误解或恶意投毒污染全员）！** 必须区分两层作用域：① **会话内即时自纠正**：立刻将用户纠错写入当前会话有效约束并重新检索验证，当场修正本次回复；② **全局知识库与评测飞轮沉淀**：把用户的负反馈连同当时 Trace 脱敏写入「待审核候选队列」，经离线回放确认确实是知识缺失/旧文档过时并由领域 Owner 审批后，才更新知识库并加入回归评测集，既快又稳。

---
