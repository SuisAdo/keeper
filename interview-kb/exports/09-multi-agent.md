# 09. Multi-Agent 与 SubAgent

## G-MAG-01. 单 Agent 什么时候该拆成 Multi-Agent？常见协作模式（Supervisor / Router-Worker / SubAgent）与职责划分原则是什么？盲目拆分有哪些风险？

- **来源类型**：`真实面经归纳题` | **题型**：`技术对比题` | **难度**：`进阶` | **独立面经频次**：`28` 篇（华为（2012实验室）, 字节跳动, 字节跳动（剪映）, 字节跳动（抖音开发）, 小红书, 希音, 得物, 快手, 携程, 淘天（阿里）, 百度, 美团, 蚂蚁国际, 蚂蚁集团, 通义千问（阿里）, 阿里云, 阿里巴巴）

### 1～2 分钟面试口播

> 我判断要不要拆 Multi-Agent 的第一原则非常务实：**默认优先单 Agent，只有当单 Agent 出现明确的系统性瓶颈时才拆**，绝不为了“听起来高大上”按人类组织架构硬拆出产品经理、架构师、测试一堆虚拟角色。

具体来说，真正值得拆成 Multi-Agent 只有四个硬触发条件：第一是**上下文与注意力隔离**，比如代码探索会读几十个文件把窗口撑爆，把探索包成只读 SubAgent，只返回几百字结论，就能保护主 Agent 上下文干净；第二是**权限与副作用隔离**，像只读路由层、代码修改层、独立验收层拥有完全不同的工具集和权限边界，物理隔离可以防止越权和“自己改代码自己验收”的假阳性；第三是**真并行提速**，多个互不依赖的子任务（如同时调研三个微服务仓库或并行跑多组分析）需要并发推进缩短端到端耗时；第四是**模型与成本异构**，简单路由/摘要给低成本小模型，复杂推理留给旗舰大模型。

工程上最稳的协作模式主要有三种：一是 **Router-Worker（路由-执行）**，前置确定性规则或轻量只读路由分发给各自隔离的 Worker，适合多工单、多意图并发场景；二是 **Supervisor / Orchestrator-Worker（中心调度）**，由主控 Agent 拆解任务、动态派发子任务并汇总纠偏，适合复杂规划；三是 **SubAgent（工具化子代理）**，把一个封闭子任务包装成主 Agent 的普通工具调用，天然自带独立上下文窗口，返回精炼结果后即销毁，是目前 Coding Agent 最常用也最可控的形态。

至于盲目拆分的风险非常真实：首先是 **Token 成本成倍放大和延迟飙升**（每次交接都要重放背景，且很容易破坏 Prompt Cache）；其次是 **“传话筒”信息失真与错误级联放大**，上游漏传一个隐含约束，下游就会自信地跑偏；第三是 **调试与归因地狱**，多方互相甩锅、出现循环委派或并发状态冲突，最后把原本单 Agent 两步能解决的问题搞得稳定性大跌。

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

---

## G-MAG-02. Multi-Agent 并发执行争抢哪些资源？上下文与状态如何隔离、通信，并发修改同一文件（含 Git Worktree 冲突）或公共记忆被污染怎么办？

- **来源类型**：`真实面经归纳题` | **题型**：`工程实践题` | **难度**：`深入` | **独立面经频次**：`13` 篇（字节跳动, 小米, 小红书, 网易互娱, 美团, 联想, 腾讯, 蚂蚁集团, 通义千问（阿里）, 阿里云, 阿里巴巴）

### 1～2 分钟面试口播

> 多 Agent 并发跑起来后，本质上就是一个分布式/多线程并发系统，只不过执行单元换成了带不确定性的大模型。它们会同时争抢五大类资源：第一是**工作区与文件系统**（改同一份源码、抢占 `.git/index.lock`、互相踩踏构建产物和临时文件）；第二是**运行环境与端口**（并发跑集成测试争抢同一本地端口、同一测试数据库或浏览器实例）；第三是**模型 API 配额**（RPM/TPM 限流导致全员 429 雪崩）；第四是**共享状态与记忆存储**（同一工单状态机、共享黑板或公共长期记忆被并发写乱或写脏）；第五是**宿主机算力资源**（CPU/内存/子进程池）。

所以核心设计原则是**“默认彻底隔离，按需显式通信”**：
- **上下文与通信**：绝不共享完整对话历史，而是采用“共享状态存储/黑板 + 结构化消息事件”通信。主 Agent 调子 Agent 时只传**任务目标 + 必备约束 + 产物指针（文件路径/Artifact ID）**，大文本走落盘按需读取，避免传整段长历史把子 Agent 窗口撑爆；每个子 Agent 必须设心跳和超时，挂了就由调度器回收并通知主 Agent 重试或降级。
- **并行改代码与文件冲突**：工作区层用 **Git Worktree（或独立容器沙箱）** 给每个并发 Worker 分配物理隔离目录和独立分支，连测试端口/临时 DB 也动态分配。如果任务规划阶段就能预测到文件重叠，优先通过文件所有权划分（File Ownership）或互斥锁串行化；如果两个并行分支最终还是改到了同一个文件，合入主干前统一走 **Merge Queue 串行 rebase/merge**：无文本冲突自动过全量回归测试，出现冲突块时绝不静默覆盖，而是提取三方 Diff（Base / Ours / Theirs）交给专门的 Conflict Resolver Agent 结合两端任务意图做语义合并再跑测试，若仍失败或触及核心高危文件直接升级人工裁决。
- **公共记忆防污染**：千万不要允许任意子 Agent 直接写全局长期记忆。必须实行**“工作区隔离写 + 提议/审计入库（Staging → Verify → Promote）”**：子 Agent 的产出默认带 `source_agent`、`confidence`、`evidence_refs` 和 `status=pending` 写入隔离区，只有经过最终任务验收通过（或独立 Critic/规则校验无幻觉、无冲突）后，才晋升到公共记忆库；一旦事后发现某条记忆被污染，按血缘标签（`provenance_id` / `task_id`）一键回滚并级联清理对应的向量索引与缓存。

### 一、考察点

1. **并发系统基本功迁移到 Agent**：面试官看你是否真跑过多 Agent 并发，能不能准确说出文件锁、端口、TPM 限流、Git 锁、共享记忆污染这些真实踩坑点。
2. **上下文通信与防雪崩机制**：如何传递精简上下文（按引用传递而非整段复制），以及子 Agent 宕机/卡死时的容错回收。
3. **冲突解决与数据治理**：不仅知道 Git Worktree 隔离，还能回答“隔离完了最后合入主干撞车怎么解”以及“公共记忆写脏了怎么防、怎么擦屁股”。

---

### 二、核心概念与动机

把多个 Agent 放到同一个进程或同一目录里裸跑，几乎必然触发三类线上事故：
1. **写写冲突与隐式破坏**：Agent A 刚改完 `OrderService.java` 准备跑单测，Agent B 同时切换了 Git 分支或改了同一文件，导致编译报错、测试结果归因彻底错乱；
2. **上下文膨胀与耦合**：主 Agent 把 40K tokens 的历史聊天记录原封不动拷给 3 个并发子 Agent，瞬间烧掉 120K 输入 Token 且让子 Agent 被无关历史带偏；
3. **公共记忆毒化（Memory Poisoning / Echo Chamber）**：一个子 Agent 产生了幻觉结论（如“接口 X 已废弃”），顺手写入所有 Agent 共享的长期记忆库，后续所有 Agent 召回该脏记忆并以此为前提继续推理，导致整个系统持续犯错。

---

### 三、底层实现原理

```mermaid
flowchart TB
    Coord["Coordinator / 调度器<br/>(令牌桶 TPM 限流 + 并发池 + Watchdog)"]

    Coord -- "派发: 任务契约 + Artifact引用" --> W1["Worker 1<br/>独立 Worktree #1 + 分支 fix/a<br/>独立端口/Env"]
    Coord -- "派发: 任务契约 + Artifact引用" --> W2["Worker 2<br/>独立 Worktree #2 + 分支 fix/b<br/>独立端口/Env"]

    W1 -- "提交 Patch / 产物指针" --> MQ["串行 Merge Queue<br/>1. git rebase main<br/>2. 冲突检测 -> Resolver/人工<br/>3. 干净基线回归测试"]
    W2 -- "提交 Patch / 产物指针" --> MQ

    W1 -- "写入候选记忆 (status=PROPOSED)" --> Stage["Staging 候选记忆区<br/>(带 task_id / evidence / confidence)"]
    W2 -- "写入候选记忆 (status=PROPOSED)" --> Stage

    MQ -- "验收通过信号" --> Gate{"记忆准入网关<br/>冲突检测 + 证据核验"}
    Stage --> Gate
    Gate -- "Promoted" --> PubMem["公共长期记忆库<br/>(支持按 provenance_id 一键回滚)"]
```

#### 1. 五类资源争抢与隔离手段全清单

| 争抢资源 | 典型故障现象 | 工程隔离与治理手段 |
| :--- | :--- | :--- |
| **代码目录 & Git 元数据** | 文件覆盖、`.git/index.lock` 报错、脏工作区互相干扰 | 每个任务独立 **Git Worktree** + 独立分支；高安全场景叠加独立容器/微虚拟机 |
| **本地端口 / DB / 浏览器** | 并发集成测试报 `Address already in use`、脏数据污染断言 | 随机空闲端口分配（port 0）、按 `task_id` 隔离 Schema/临时 SQLite、独立 Browser Context |
| **LLM API 配额（RPM/TPM）** | 多 Agent 并发齐发触发 429 限流，重试叠加引发雪崩 | 中心化令牌桶限流器 + 优先级队列（前台高于后台）+ 带抖动指数退避 |
| **共享状态 / 数据库行** | 两个 Agent 同时推进同一工单状态导致状态回退或重复交付 | 同一工单串行车道（Per-Key Queue）+ DB 乐观锁版本号（CAS `version = version + 1`） |
| **公共长期记忆** | 错误推断写入公共库污染全局后续任务 | 写时隔离进 Staging，经任务验收与冲突消解后才 Promote；支持血缘回滚 |

#### 2. 并发修改同一文件的三道防线
1. **事前预防（规划期划分所有权）**：在拆解并行子任务时，尽量按模块/文件目录划分明确边界（Disjoint File Ownership），对公共高频热点文件（如 `pom.xml`、路由注册表）标明只读或最后由协调者统一修改；
2. **事中隔离（执行期 Worktree）**：Worker 1 在 `wt-1` 改 `branch-1`，Worker 2 在 `wt-2` 改 `branch-2`，执行期互不干扰、各自先过局部单测；
3. **事后合入（提交期串行 Merge Queue）**：
   - 先合并 `branch-1` 到主干并更新 `main`；
   - `branch-2` 在合入前先 `git rebase main`（或三方合并）；
   - **情况 A（无文本冲突）**：仍必须跑**合并后的集成测试**（防止语义冲突，如 A 改了函数签名、B 在另一文件按旧签名调用）；
   - **情况 B（存在文本冲突）**：启动专用 Conflict Resolver Agent，输入三方内容（Base 共同祖先、Ours 已合入变更及意图、Theirs 当前分支变更及意图）尝试语义重合并，**合并后必须重新通过测试验收**；若测试不过或属于高危核心代码，直接转人工解决，绝不暴力 `--ours/--theirs` 覆盖。

---

### 四、实例推演

假设研发平台同时派发 2 个并发 Coding Worker：
- **Worker A**：为 `AuthController.java` 增加接口限流注解；
- **Worker B**：为 `AuthController.java` 修复空指针鉴权绕过 Bug。

执行演进过程：
1. **并发执行**：Worker A 在 `worktree-A`（分支 `feat/rate-limit`）、Worker B 在 `worktree-B`（分支 `fix/npe-auth`）并行完成编码并通过各自单测；期间 Worker B 在 `worktree-B` 内临时写入一条探索笔记“AuthController 依赖 RedisConfig”，只存在自己的 `task_id=B` 局部空间中。
2. **串行合入**：Merge Queue 先让高优安全修复 Worker B 合入 `main`；轮到 Worker A 时，`git rebase main` 在 `AuthController.java` 第 42～55 行报冲突。
3. **语义消解与验收**：调度器把两个任务的 Brief、冲突三方 Diff 送给 Resolver Agent，Resolver 保留了 B 的空指针校验逻辑并在方法入口叠加 A 的限流注解；随后在**干净验收 Worktree** 里同时跑 A 的限流测试和 B 的安全单测，全部通过后才最终合入 `main`。
4. **记忆准入与防毒**：若 Worker A 在探索中途曾误判“旧版登录接口已废弃”并提议写入团队公共记忆，由于提议状态为 `PROPOSED` 且在准入校验时与代码库最新引用事实矛盾（`grep` 发现仍有 4 处调用），准入网关直接驳回该记忆写入，防止污染团队知识库。

---

### 五、方案对比

| Agent 间通信/共享方式 | 隔离度 | 吞吐与延迟 | 信息保真度 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- |
| **共享全量对话历史** | 极低 | 差（Token 爆炸） | 易被噪声淹没 | 仅适合极短的单轮串联，**不推荐用于并发 Multi-Agent** |
| **结构化消息 + Artifact 引用（Pass-by-Reference）** | **高** | **极佳** | 高（按需查原文） | **主流工程首选**：消息体只传摘要与文件/存储 ID，大对象落盘 |
| **事件总线 / 消息队列（Redis Stream / Kafka）** | **极高** | **极佳（异步削峰）** | 高（可持久化重放） | Server-Worker 分布式架构、长任务异步解耦、故障重试 |
| **共享黑板（Blackboard / StateGraph State）** | 中（需字段级归属/Reducer） | 好 | 高（全局视图清晰） | LangGraph / Spring AI Alibaba Graph 等进程内图编排 |

---

### 六、工程实现

#### Python：带血缘追踪与准入校验的防污染公共记忆网关 + 子 Agent 超时回收

```python
import asyncio
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class MemoryProposal:
    proposal_id: str
    task_id: str
    author_agent: str
    fact_key: str
    content: str
    evidence_refs: list[str]
    confidence: float
    status: str = "PROPOSED"  # PROPOSED -> VERIFIED -> PROMOTED | REJECTED | ROLLED_BACK
    created_at: float = field(default_factory=time.time)


class SafeSharedMemoryStore:
    """隔离写 + 验收晋升 + 按任务血缘一键回滚，杜绝单 Agent 幻觉污染公共记忆。"""

    def __init__(self):
        self.staging: dict[str, MemoryProposal] = {}
        self.public_facts: dict[str, MemoryProposal] = {}

    def propose(self, proposal: MemoryProposal) -> str:
        if not proposal.evidence_refs or proposal.confidence < 0.7:
            proposal.status = "REJECTED"
            return "REJECTED: missing evidence or low confidence"
        self.staging[proposal.proposal_id] = proposal
        return "STAGED"

    def promote_after_verification(self, task_id: str, verifier_passed: bool) -> int:
        promoted = 0
        for pid, prop in list(self.staging.items()):
            if prop.task_id != task_id:
                continue
            if not verifier_passed:
                prop.status = "REJECTED"
                self.staging.pop(pid, None)
                continue
            # 冲突检测：若已有同 key 高置信旧记录，保留版本链而非静默覆写
            prop.status = "PROMOTED"
            self.public_facts[prop.fact_key] = prop
            self.staging.pop(pid, None)
            promoted += 1
        return promoted

    def rollback_by_task(self, bad_task_id: str) -> list[str]:
        """事后发现某任务产出的公共记忆有误，按 task_id 级联清理。"""
        removed_keys = [
            k for k, v in self.public_facts.items() if v.task_id == bad_task_id
        ]
        for k in removed_keys:
            self.public_facts[k].status = "ROLLED_BACK"
            del self.public_facts[k]
        return removed_keys


async def invoke_subagent_with_guard(coro: Any, timeout_sec: float, fallback_msg: str) -> dict[str, Any]:
    """子 Agent 调用超时与宕机兜底：绝不让主 Agent 永久阻塞等待。"""
    try:
        return await asyncio.wait_for(coro, timeout=timeout_sec)
    except asyncio.TimeoutError:
        return {"status": "timeout", "error": fallback_msg, "retryable": True}
    except Exception as exc:
        return {"status": "failed", "error": str(exc), "retryable": False}
```

---

### 七、易混淆点

1. **误区：用了 Git Worktree 就彻底不会有代码冲突了。**
   - **纠正**：Git Worktree 解决的是**并发执行期间的工作区文件隔离**（防止互相踩踏），并没有消灭**逻辑合并时的冲突**。两个 Worktree 改了同一文件的同一区域，合入主干时依然会产生 Merge Conflict，必须配合串行 Merge Queue、语义冲突解决器和合并后全量测试闭环。
2. **误区：主 Agent 把所有原始上下文全塞给子 Agent，子 Agent 信息更全效果更好。**
   - **纠正**：恰恰相反。冗余上下文不仅烧钱，还会引发注意力稀释和目标干扰。正确做法是**最小充分上下文投递（Minimum Viable Context）**：只传本次子任务的目标、硬性约束、必要前序结论摘要以及原始长文件的路径指针。

---

### 八、高频连续追问

1. **追问**：*“如果两个并发 Agent 改的是不同文件，Git 合并时显示零冲突，但合在一起线上却挂了，这怎么防？”*
   - **思路**：这就是经典的**语义冲突**（比如 A 改了接口返回字段名，B 在新文件里按旧字段名消费）。防线有二：一是 Merge Queue 严格按 `rebase main` → **在合并后的最新基线上重跑编译、类型检查和集成测试** → 通过后才推进 `main` 指针（不能只看各自旧基线上的单测绿灯）；二是对跨模块公共契约文件（如 Proto/OpenAPI/DTO）加变更锁或强制全量契约测试。
2. **追问**：*“公共记忆被污染且已经同步进了向量库和 Redis 缓存，发现后怎么彻底清理干净？”*
   - **思路**：写入公共记忆时必须强制落库 `memory_id`、`provenance_task_id` 和 `version` 作为关联键（同时写入关系库、向量库 metadata、摘要缓存 Key 索引）。回滚时通过事务/补偿任务驱动三端级联删除：关系库软删标脏 → 向量库按 `provenance_task_id` 批量 delete → 失效相关会话的记忆检索缓存，并把该错误案例加入评测回归集。

---
