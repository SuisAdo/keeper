---
id: G-MAG-01
tier1: general
project_id: null
module: 09-multi-agent
subtopic: 单 Agent vs 多 Agent 边界、协作模式与盲目拆分风险
qtype: 技术对比题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
  - note_id: SEED-001
    company: 小红书
    role: Agent 与全栈方向
    round: 二面
    original_phrasing: Multi-Agent 系统中，不同 Agent 之间应该如何划分职责？
  - note_id: XHS-003
    company: 小红书
    role: Agent开发
    round: 二面
    original_phrasing: 为什么项目里不考虑做多Agent，或者说Multi-Agent？
  - note_id: XHS-005
    company: 字节跳动
    role: Agent开发
    round: 二面
    original_phrasing: 代码开发是子Agent负责吗？
  - note_id: XHS-007
    company: 阿里巴巴
    role: AI应用开发
    round: 二面
    original_phrasing: 除了这种相对固定的多 Agent 协作，你实现过 Dynamic Workflow 动态工作流吗？
  - note_id: XHS-009
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: 你这个项目为什么叫多 Agent？具体拆了哪些 Agent？
  - note_id: XHS-012
    company: 阿里云
    role: Agent开发
    round: 一面
    original_phrasing: 用户下发任务后，怎么决定交给哪个子 agent？路由策略具体怎么实现？
  - note_id: XHS-014
    company: 快手
    role: Agent岗
    round: 一面
    original_phrasing: 有没有子 Agent；
  - note_id: XHS-020
    company: 蚂蚁集团
    role: AI Agent实习生
    round: 二面
    original_phrasing: 多个研发 Agent 是怎么协作的？用什么方式编排，节点之间怎么传任务状态？
  - note_id: XHS-023
    company: 小红书
    role: AI Coding方向
    round: 一面
    original_phrasing: 如何判断一个 Coding Agent 是否需要采用 Multi-Agent 架构？
  - note_id: XHS-027
    company: 华为（2012实验室）
    role: AI技术应用
    round: 技术面+主管面
    original_phrasing: Agent 比赛项目：这个比赛你可以讲讲为什么设计用的 Multi-Agent，讲一讲你的思考？
  - note_id: XHS-032
    company: 携程
    role: Agent开发
    round: 一面
    original_phrasing: 讲下多个 Agent 之间的协同关系
  - note_id: XHS-042
    company: 淘天（阿里）
    role: AI应用开发
    round: 一面
    original_phrasing: 介绍一下最近探索的 Multi-Agent Coding 项目
chains:
  - chain-multi-agent-coding
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - Multi-Agent
  - SubAgent
  - Supervisor
  - Router-Worker
  - 架构选型
title: 单 Agent 什么时候该拆成 Multi-Agent？常见协作模式（Supervisor / Router-Worker / SubAgent）与职责划分原则是什么？盲目拆分有哪些风险？
oral_script: |
  我判断要不要拆 Multi-Agent 的第一原则非常务实：**默认优先单 Agent，只有当单 Agent 出现明确的系统性瓶颈时才拆**，绝不为了“听起来高大上”按人类组织架构硬拆出产品经理、架构师、测试一堆虚拟角色。

  具体来说，真正值得拆成 Multi-Agent 只有四个硬触发条件：第一是**上下文与注意力隔离**，比如代码探索会读几十个文件把窗口撑爆，把探索包成只读 SubAgent，只返回几百字结论，就能保护主 Agent 上下文干净；第二是**权限与副作用隔离**，像只读路由层、代码修改层、独立验收层拥有完全不同的工具集和权限边界，物理隔离可以防止越权和“自己改代码自己验收”的假阳性；第三是**真并行提速**，多个互不依赖的子任务（如同时调研三个微服务仓库或并行跑多组分析）需要并发推进缩短端到端耗时；第四是**模型与成本异构**，简单路由/摘要给低成本小模型，复杂推理留给旗舰大模型。

  工程上最稳的协作模式主要有三种：一是 **Router-Worker（路由-执行）**，前置确定性规则或轻量只读路由分发给各自隔离的 Worker，适合多工单、多意图并发场景；二是 **Supervisor / Orchestrator-Worker（中心调度）**，由主控 Agent 拆解任务、动态派发子任务并汇总纠偏，适合复杂规划；三是 **SubAgent（工具化子代理）**，把一个封闭子任务包装成主 Agent 的普通工具调用，天然自带独立上下文窗口，返回精炼结果后即销毁，是目前 Coding Agent 最常用也最可控的形态。

  至于盲目拆分的风险非常真实：首先是 **Token 成本成倍放大和延迟飙升**（每次交接都要重放背景，且很容易破坏 Prompt Cache）；其次是 **“传话筒”信息失真与错误级联放大**，上游漏传一个隐含约束，下游就会自信地跑偏；第三是 **调试与归因地狱**，多方互相甩锅、出现循环委派或并发状态冲突，最后把原本单 Agent 两步能解决的问题搞得稳定性大跌。
---

### 一、考察点

1. **反过度设计意识**：大厂面试官极反感“把一个 Prompt 拆成 5 个串行 Role-Play Agent”的简历包装，重点看候选人是否能说出**不拆的理由**和**必须拆的硬条件**。
2. **协作拓扑掌握度**：能否讲清 Supervisor、Router-Worker、SubAgent、Handoff、Pipeline 等模式的控制流与数据流差异。
3. **职责划分工程方法论**：是按“工具边界 / 上下文生命周期 / 权限边界”拆，还是按“拟人化头衔”乱拆。

---

### 二、核心概念与动机

很多初学者误以为“拆成 Multi-Agent = 模型变聪明”，实际上底层调用的往往是同一个 LLM。拆分本身**不会凭空增加模型智商**，它真正带来的架构收益是工程维度的**解耦与隔离**：

1. **上下文窗口隔离（Context Isolation）**：单 Agent 在长任务中执行大量中间探索（如读 30 个源码文件、跑 10 次搜索）会把主窗口塞满噪声。把探索交给 SubAgent，主 Agent 只接收 500 字结构化摘要，相当于操作系统里的“子进程局部栈帧”。
2. **工具集与权限最小化（Tool & Permission Scoping）**：给单 Agent 塞 50 个工具会导致选错工具和误触发写操作；拆成只读 Router、受控 Writer、独立 Verifier 后，每个角色只持有自己所需的最小工具集合。
3. **并发扇出（Fan-out Parallelism）**：多个无数据依赖的子任务同时执行，把总耗时从 $\sum t_i$ 压到 $\max(t_i)$。
4. **独立对抗校验（Evaluator-Optimizer / Verifier）**：避免同一上下文里的“确认偏误”（模型倾向于认为自己刚写的代码没问题），用干净上下文的独立验证者做审查或回归测试。

---

### 三、底层实现原理

```mermaid
flowchart TB
    subgraph M1["模式一：Router-Worker (确定性/只读路由 + 隔离执行)"]
        U1["多工单/多意图入口"] --> RT["只读 Router<br/>(规则优先 + 轻量模型兜底)"]
        RT --> W1["Worker A (独立会话/工单)"]
        RT --> W2["Worker B (独立会话/工单)"]
    end

    subgraph M2["模式二：Supervisor (中心规划调度)"]
        U2["复杂综合任务"] --> SUP["Supervisor 规划器"]
        SUP <-->|"派发/回收"| S1["检索专家 Agent"]
        SUP <-->|"派发/回收"| S2["数据分析 Agent"]
        SUP <-->|"派发/回收"| S3["报告生成 Agent"]
    end

    subgraph M3["模式三：SubAgent (工具化短命子代理)"]
        MAIN["主 Agent (持有全局目标与决策)"]
        MAIN -- "tool_call: explore_codebase(query)" --> SUB["SubAgent (独立干净上下文)"]
        SUB -- "仅返回结构化摘要 (销毁中间轨迹)" --> MAIN
    end
```

#### 职责划分的四大工程原则（反拟人化）
- **按信息密度与生命周期划分**：需要大量脏探索但只产出简短结论的动作 → 拆成无状态 SubAgent；需要持续持有用户多轮约束的主线 → 留在主 Agent。
- **按读写权限与风险等级划分**：只读分流/检索 与 具备代码写入/外部发布副作用的执行体物理分离。
- **按通信带宽最小化划分（窄接口原则）**：只有当两个模块之间可以通过**清晰的契约（JSON Schema / 文件路径 / 工单状态）**交互时才拆；如果 A 和 B 需要频繁共享 80% 的细节才能工作，强行拆分只会引发严重的“传话失真”。
- **优先确定性路由，再上 LLM 路由**：能用关键词、菜单、显式指令、状态表直接路由的，绝不烧一次 LLM 去猜。

---

### 四、实例推演

#### 案例：Coding Agent 什么时候拆，什么时候不拆？

- **不该拆的场景**：修复一个明确单模块的小 Bug（定位 3 个文件 → 改 20 行代码 → 跑单测）。
  - 单 Agent 共享完整上下文与 Prefix Cache，3～5 轮即可收敛，速度快、成本低、零交接损耗。
- **应该拆的场景**：企业级多工单维护或大型跨仓库重构（例如“同时处理群里 3 个不同 Bug，且每个修完必须独立验收”）。
  - **只读 Router**：只看消息、工单摘要与权限，决定派发或合并到哪个工单，不碰代码写工具；
  - **隔离 Worker**：每个工单分配独立会话与独立 Git Worktree，互不串扰；
  - **只读 Explore SubAgent**：在超大型代码库定位调用链时，隔离掉几十次 `grep/read` 的海量中间日志，只回传关键文件与行号；
  - **独立 Verifier**：在干净基线 Worktree 应用补丁并执行测试，防止修改者因为上下文偏见或工作区残留文件产生假阳性验收。

---

### 五、方案对比

| 协作模式 | 控制流特征 | 适用场景 | 优点 | 缺点与风险 |
| :--- | :--- | :--- | :--- | :--- |
| **单 Agent + 丰富工具/Skill** | 单循环闭环 | 目标紧密耦合、工具数适中、单任务串行探索 | 上下文无损、Prompt Cache 命中率最高、调试最简单 | 窗口易膨胀、权限难细粒度隔离、无法跨子任务并行 |
| **Router-Worker** | 入口一次性分流，Worker 各自自治 | 多意图客服、多渠道工单处理、多专业垂直问答 | 路由轻、并发隔离好、单点故障不扩散 | 不适合需要跨 Worker 深度联合推理的单一复杂任务 |
| **Supervisor（中心调度）** | 中心节点循环规划、派发、汇总 | 跨多领域综合研报、复杂企业流程编排 | 全局视角统一、支持动态重规划与兜底 | Supervisor 易成单点瓶颈和延迟放大器，通信 Token 消耗大 |
| **SubAgent（工具化子代理）** | 主 Agent 按需把子任务当工具同步/异步调用 | Coding Agent 代码探索、长文档深挖、并行调研 | 上下文隔离极佳、接口窄、易于演进和测试 | 子代理看不到主代理隐含偏好，调用参数必须写清约束 |
| **去中心化 Swarm / Peer Handoff** | Agent 之间自由移交控制权 | 开放式多角色对话接力（如售前→售后→理赔） | 灵活、减少中心转发开销 | 极易出现乒乓踢皮球（A↔B 死循环）、全局状态难追踪 |

---

### 六、工程实现

#### Python：SubAgent 工具化隔离封装与预算护栏

```python
from dataclasses import dataclass
from typing import Any


@dataclass
class SubAgentBudget:
    max_steps: int = 8
    max_tokens: int = 24_000
    timeout_sec: float = 45.0


class ExploreSubAgentTool:
    """将代码库深度探索封装为主 Agent 可调用的只读 SubAgent 工具。"""

    name = "delegate_code_explore"
    allowed_tools = ("glob_files", "grep_text", "read_file_slice")  # 严格只读白名单

    def __init__(self, llm_client: Any, tool_runner: Any):
        self.llm = llm_client
        self.tool_runner = tool_runner

    async def execute(self, goal: str, scope_paths: list[str], budget: SubAgentBudget | None = None) -> dict[str, Any]:
        budget = budget or SubAgentBudget()
        # 独立干净的局部上下文，不继承主 Agent 庞大的历史对话
        local_messages = [
            {
                "role": "system",
                "content": (
                    "你是只读代码探索子代理。仅在给定目录内检索证据，"
                    "最终只输出 JSON：{relevant_files, key_symbols, findings, uncertainties}。"
                ),
            },
            {"role": "user", "content": f"探索目标：{goal}\n限定路径：{scope_paths}"},
        ]

        total_tokens = 0
        for step in range(budget.max_steps):
            resp = await self.llm.chat(
                messages=local_messages,
                tools=self.tool_runner.schemas_for(self.allowed_tools),
                timeout=budget.timeout_sec,
            )
            total_tokens += resp.usage.total_tokens
            if not resp.tool_calls:
                return {"status": "ok", "steps": step + 1, "summary": resp.content}
            if total_tokens >= budget.max_tokens:
                break

            local_messages.append(resp.to_assistant_message())
            for tc in resp.tool_calls:
                if tc.name not in self.allowed_tools:
                    obs = f"DENIED: tool {tc.name} is not allowed in read-only subagent"
                else:
                    obs = await self.tool_runner.run(tc.name, tc.arguments)
                local_messages.append({"role": "tool", "tool_call_id": tc.id, "content": obs})

        # 预算耗尽不崩溃，强制总结当前已收集的局部线索返回主 Agent
        return {"status": "budget_exhausted", "steps": budget.max_steps, "summary": "探索步数达上限，请缩小范围重试"}
```

---

### 七、易混淆点

1. **误区：把同一段代码拆成 4 个串行 Prompt（需求分析 Agent → 写代码 Agent → 审代码 Agent → 总结 Agent）就是先进的 Multi-Agent。**
   - **纠正**：如果每一步都必须把前一步完整上下文再复制一遍、且没有任何并行性或隔离收益，这其实只是**加长延迟、放大错误、打穿缓存的固定流水线**。Anthropic 在《Building Effective Agents》中也明确指出：优先使用简单可组合的 Workflow 或单 Agent，除非实测证明拆分带来明确收益。
2. **误区：多 Agent 之间可以完全靠自然语言自由聊天达成共识。**
   - **纠正**：生产系统里 Agent 间交接必须尽量**结构化契约化**（明确目标、输入文件引用、约束条件、期望输出 Schema 和失败码），否则两轮自由对话就会产生严重的语义漂移与推诿。

---

### 八、高频连续追问

1. **追问**：*“既然单 Agent 很多时候更稳，那你们为什么还是拆了多 Agent，怎么证明拆比不拆好？”*
   - **思路**：拿出可量化的对照指标说话——例如对比单 Agent vs 多 Agent 在同一 Benchmark 上的① 任务端到端耗时（并行扇出收益）、② 上下文溢出率与关键约束遗忘率（隔离收益）、③ 独立验收拦截的假阳性比例（权限/对抗隔离收益）以及④ 单任务总 Token 成本（确认增加的编排成本没有超过收益）。
2. **追问**：*“Supervisor 把任务派给子 Agent，子 Agent 挂了、超时了或者返回胡说八道的结果，主 Agent 怎么兜底？”*
   - **思路**：给每个子 Agent 设硬超时与步数上限；返回结果先过确定性 Schema/证据校验；失败时按错误类型分类处理——瞬时网络/限流错做指数退避重试，能力不足错切换强模型或改派备用工具，彻底不可恢复时保留已完成的中间产物并降级为部分交付或触发人工介入，绝不让整个任务无限挂起。
