---
id: G-EVL-03
tier1: general
project_id: null
module: 13-eval-observability
subtopic: 业务冷启动验证、Critic 审校闭环、数据标准化保真与深层根因排查
qtype: 工程实践题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-002
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: 测试报告/测试用例设计，如何判断符合本次新需求改动？新功能无历史问题单，怎么设计测试用例？问题单信息如何持续积累、迭代更新？测试执行失败后的结果如何回流到问题单系统？
  - note_id: XHS-003
    company: 小红书
    role: Agent开发
    round: 二面
    original_phrasing: 分析师 Agent 返回的结论怎么确保正确的？
  - note_id: XHS-008
    company: 腾讯
    role: Agent开发
    round: 一面
    original_phrasing: 系统如何判断生成方案不合格？审核指标如何确定，审核结果怎样反馈到执行链路？
  - note_id: XHS-020
    company: 蚂蚁集团
    role: AI Agent实习生
    round: 二面
    original_phrasing: 合同中的金额、日期和比例怎么做标准化？怎么同时保留原文值和规范化字段？
  - note_id: XHS-047
    company: 字节跳动（剪映 CapCut）
    role: AI Agent开发（实习）
    round: 二面
    original_phrasing: AI 生成 DAG 之后，怎么做成环、节点重复检测？若 DAG 语法和出入参校验通过且流程跑完，但业务输出不符合预期，如何感知和处理，是否依靠人工测试？
  - note_id: XHS-060
    company: 阿里云
    role: AI应用研发
    round: 二面
    original_phrasing: 用户指出 Agent 的回答或检索结果错误后，系统能否自纠正？Agent 的反馈数据如何形成持续改进的数据飞轮？
  - note_id: XHS-071
    company: 未知
    role: Agent开发（运维/排障方向）
    round: 未知
    original_phrasing: Agent 经常只定位到表层原因，怎么深挖根因？
chains:
  - chain-eval-cost
  - chain-business-agent-landing
knowledge_cards: []
keeper_status: 综合
keeper_refs:
  - path: keeper/orchestrator/worker/worktree_isolation.py
    note: 独立干净环境客观测试验收与失败反馈回灌
tags:
  - 业务准确性
  - 冷启动评测
  - Critic闭环
  - 原文溯源保真
  - DAG静态校验
  - 数据飞轮
title: 业务 Agent 如何确保最终结论准确？面对“无历史数据冷启动、Critic 审校反馈、金额/日期标准化保真、语义错误感知与浅层归因”如何建闭环？
oral_script: |
  在真实业务落地（如数据分析、QA 用例生成、合同审阅、DAG 编排、运维排障）里，面试官最常拷打的一句话是：“**你怎么证明你的 Agent 算出来的结论、写的方案是真的对的，而不是一本正经地胡说八道？**”我的答案是构建**“确定性静态门禁 → 证据溯源双轨存储 → 独立 Critic 审校回流 → 冷启动合成与飞轮沉淀”**四层防线。

  第一，**能用确定性程序验的，绝不交给 LLM 肉眼看**。比如剪映二面问的 AI 生成 DAG：上线前先过**图论静态校验**（Kahn 拓扑排序判环、孤立节点/重复节点检测、节点出参/入参 Schema 类型契约检查）；数据分析 Agent 必须“SQL 执行拿到确定性结果 + 交叉口径核对（如总额是否等于各分项之和）”，绝不让模型口算；合同抽取（蚂蚁二面）则采用**双轨保真 Schema**——同时存 `raw_text + 原文定位坐标（page/span）` 和正则/确定性解析产出的 `normalized_value`（统一币种、分位精度、ISO-8601 日期），防止模型改写数字且 100% 可回溯原件。

  第二，**语法全过但“业务语义不对”怎么办？引入分层 Critic 审校闭环**。腾讯一面问的审核指标分三层：① 硬性业务不变量（如单测覆盖全部需求改动点、DAG 跑完目标表行数/金额守恒）；② 基于需求 Spec 拆解的 Checklist（逐条核对是否漏掉边界条件、异常流）；③ 独立 **Critic / Verifier Agent**（用不同 Prompt 甚至异构模型扮演挑刺者）。审核不合格时，绝不能只回一句“不行重写”，而是输出**结构化 Defect List（缺口条目 + 反例输入 + 违反规则编号）**反馈给执行 Agent 定向修补，并设最大返工轮次（如 2～3 轮）防无限扯皮。

  第三，**新功能没有历史问题单怎么冷启动，以及如何防止排障 Agent 只停在表层原因？**冷启动时不靠历史库，而是从 **PRD 需求文档 + Git 代码 Diff + 接口契约** 抽取状态转移与边界条件（等价类、异常分支、权限越界、幂等并发），先用通用 QA/行业模板生成初版用例并标注低置信度供人工快审；线上用户指出错误或测试发现新 Bug 后，自动脱敏回流到问题单与黄金回归集形成飞轮。至于运维/排障 Agent 爱停在表层报错（如只说“接口 500 超时”），则靠 **强制 5-Why 假设-验证树**：在 SOP/Skill 里规定必须验证“现象 → 慢/错节点 → 资源/锁/GC/SQL 证据 → 变更关联”四层证据链，每跳结论必须附真实工具查询快照，缺少底层证据的结论直接被 Verifier 驳回要求继续下钻。
---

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
