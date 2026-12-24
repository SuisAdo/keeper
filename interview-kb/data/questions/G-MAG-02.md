---
id: G-MAG-02
tier1: general
project_id: null
module: 09-multi-agent
subtopic: Multi-Agent 资源争抢、隔离通信、文件冲突与公共记忆防污染
qtype: 工程实践题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-003
    company: 小红书
    role: Agent开发
    round: 二面
    original_phrasing: 多 Agent 同时执行具体争抢哪些资源？
  - note_id: XHS-004
    company: 网易互娱
    role: Agent开发
    round: 未知
    original_phrasing: 多Agent怎么共享上下文、共享记忆、通信，发生冲突怎么办？
  - note_id: XHS-007
    company: 阿里巴巴
    role: AI应用开发
    round: 二面
    original_phrasing: 多个 Agent 之间怎么通信？
  - note_id: XHS-008
    company: 腾讯
    role: Agent开发
    round: 一面
    original_phrasing: 主 Agent 调用子 Agent 时，传递哪些上下文？内容过长如何处理，压缩机制采用自研还是框架能力？
  - note_id: XHS-009
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: Agent 之间是怎么通信和流转的？是直接互相调用吗？
  - note_id: XHS-012
    company: 阿里云
    role: Agent开发
    round: 一面
    original_phrasing: 子 agent 挂了，主 agent 一直拿不到结果，怎么处理？
  - note_id: XHS-020
    company: 蚂蚁集团
    role: AI Agent实习生
    round: 二面
    original_phrasing: 多个 Agent 并行改代码时，工作区怎么隔离？如果都改到同一个文件，最后怎么合并？
  - note_id: XHS-024
    company: 小红书
    role: 日常研发偏后端（Coding Agent + 后端）
    round: 一面
    original_phrasing: Server–Worker 架构如何通信、调度任务和控制并发？
  - note_id: XHS-029
    company: 小米
    role: 全栈开发（Agent方向）
    round: 未知
    original_phrasing: 多 Agent 同时执行时，争抢哪些资源？怎么做隔离？
  - note_id: XHS-035
    company: 联想
    role: AI Agent开发
    round: 二面（技术主管面）
    original_phrasing: 单 Agent 和多 Agent 的边界怎么判断？什么场景才值得拆成多个智能体？追问：多 Agent 之间记忆共享还是隔离？共享会带来什么风险？如果一个 Agent 输出错误信息污染公共记忆怎么处理？
chains:
  - chain-multi-agent-coding
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - 并发隔离
  - Git Worktree
  - 文件冲突合并
  - 公共记忆污染
  - 资源争抢
title: Multi-Agent 并发执行争抢哪些资源？上下文与状态如何隔离、通信，并发修改同一文件（含 Git Worktree 冲突）或公共记忆被污染怎么办？
oral_script: |
  多 Agent 并发跑起来后，本质上就是一个分布式/多线程并发系统，只不过执行单元换成了带不确定性的大模型。它们会同时争抢五大类资源：第一是**工作区与文件系统**（改同一份源码、抢占 `.git/index.lock`、互相踩踏构建产物和临时文件）；第二是**运行环境与端口**（并发跑集成测试争抢同一本地端口、同一测试数据库或浏览器实例）；第三是**模型 API 配额**（RPM/TPM 限流导致全员 429 雪崩）；第四是**共享状态与记忆存储**（同一工单状态机、共享黑板或公共长期记忆被并发写乱或写脏）；第五是**宿主机算力资源**（CPU/内存/子进程池）。

  所以核心设计原则是**“默认彻底隔离，按需显式通信”**：
  - **上下文与通信**：绝不共享完整对话历史，而是采用“共享状态存储/黑板 + 结构化消息事件”通信。主 Agent 调子 Agent 时只传**任务目标 + 必备约束 + 产物指针（文件路径/Artifact ID）**，大文本走落盘按需读取，避免传整段长历史把子 Agent 窗口撑爆；每个子 Agent 必须设心跳和超时，挂了就由调度器回收并通知主 Agent 重试或降级。
  - **并行改代码与文件冲突**：工作区层用 **Git Worktree（或独立容器沙箱）** 给每个并发 Worker 分配物理隔离目录和独立分支，连测试端口/临时 DB 也动态分配。如果任务规划阶段就能预测到文件重叠，优先通过文件所有权划分（File Ownership）或互斥锁串行化；如果两个并行分支最终还是改到了同一个文件，合入主干前统一走 **Merge Queue 串行 rebase/merge**：无文本冲突自动过全量回归测试，出现冲突块时绝不静默覆盖，而是提取三方 Diff（Base / Ours / Theirs）交给专门的 Conflict Resolver Agent 结合两端任务意图做语义合并再跑测试，若仍失败或触及核心高危文件直接升级人工裁决。
  - **公共记忆防污染**：千万不要允许任意子 Agent 直接写全局长期记忆。必须实行**“工作区隔离写 + 提议/审计入库（Staging → Verify → Promote）”**：子 Agent 的产出默认带 `source_agent`、`confidence`、`evidence_refs` 和 `status=pending` 写入隔离区，只有经过最终任务验收通过（或独立 Critic/规则校验无幻觉、无冲突）后，才晋升到公共记忆库；一旦事后发现某条记忆被污染，按血缘标签（`provenance_id` / `task_id`）一键回滚并级联清理对应的向量索引与缓存。
---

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
