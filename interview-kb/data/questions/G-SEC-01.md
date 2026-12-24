---
id: G-SEC-01
tier1: general
project_id: null
module: 12-reliability-security
subtopic: Agent 死循环、路径反复与语义循环检测及熔断
qtype: 故障排查题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-023
    company: 小红书
    role: AI Coding方向
    round: 一面
    original_phrasing: 在 Multi-Agent 架构中，如果某个 Agent 陷入死循环，不断重复执行某些任务，应该如何处理？在 Multi-Agent 架构中，不同 Agent 之间如何进行交互和通信？
  - note_id: XHS-033
    company: 携程
    role: Agent开发
    round: 一面
    original_phrasing: 怎么解决 agent 死循环的问题
  - note_id: XHS-035
    company: 联想
    role: AI Agent开发
    round: 二面（技术主管面）
    original_phrasing: Agent 循环卡死、无限轮次调用工具，线上有哪些兜底手段？除了最大轮次熔断，还有别的判断方式吗？
  - note_id: XHS-037
    company: 月之暗面（Kimi）
    role: Agent开发
    round: 一面
    original_phrasing: 手撕：写个函数判断一条 Agent 执行轨迹里有没有循环？追问：怎么定义循环？参数完全一样才算吗？追问：它每次换个参数但干的是同一件事呢？
chains:
  - chain-harness-reliability
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - 死循环检测
  - 语义循环
  - 状态指纹
  - 熔断策略
  - 无进展检测
title: Agent 陷入死循环、路径反复或“每次换参数干同一件事”的语义循环如何检测与熔断？（附轨迹循环检测核心代码）
oral_script: |
  只靠一个 `max_steps = 30` 去兜底 Agent 死循环远远不够——等跑满 30 轮，用户已经干等了好几分钟，Token 费也早烧光了。工程上要把循环拆成**四个递增难度层级**来检测，再配合**阶梯式纠偏与熔断**：

  第一层是**精确重复（Exact Repeat）**：模型连续或高频调用完全相同的 `(tool_name, canonical_args)`，最常见于工具报错没看懂或者缺参数强行重试。直接用归一化 JSON 哈希计数就能 0 成本秒抓。

  第二层是**多步振荡 / 乒乓循环（Periodic Cycle / A→B→A→B）**：比如改完代码 A 导致测试 B 挂，改 B 又导致 A 挂；或者读文件 → 改回旧内容 → 再读文件。这需要用滑动窗口做**子序列周期匹配（N-gram / 最小循环节检测）**，看最近 $2k$ 步的动作指纹是否呈周期性重复。

  第三层是最难也是面试官最爱追问的——**“每次换个参数但其实干同一件事”的语义循环（Semantic / No-Progress Loop）**：比如 `grep("auth_error")` 没找到，接着试 `grep("auth error")`、`grep("authError")`、`grep("authentication error")` 连搜十次；或者查分页把 `page=1,2,3...` 空转。单纯比参数哈希肯定抓不到！解法必须跳出“比动作”，转向**“参数骨架归类 + 结果无增量进展检测（No-Progress Detection）”**：一方面把参数做规范化聚类（忽略大小写/标点/页码数字，或对查询串算 Embedding 余弦相似度 ≥ 0.88 视为同意图动作）；另一方面盯紧**环境与观测状态指纹（World State + Observation Delta）**——比如连续 $K$ 步调用后，新发现的实体/文件集合零增长、Git Diff 哈希回到曾经出现过的历史状态、测试失败集合纹丝不动，或者连续返回相同类型的错误码。**“动作不同但世界状态毫无有效推进”**就是语义空转的本质定义！

  第四层是**硬预算与静默看门狗**：叠加最大步数、最大 Token/美元预算、总墙钟超时与静默无心跳超时，保证绝无漏网之鱼。

  检测到循环后，不要一上来就粗暴报错退出，而是做**三级阶梯熔断**：首次预警先**注入强纠偏提示**（明确告诉模型“你已对同类目标尝试 3 次无进展，禁止再试该方向，必须换策略或总结阻塞原因”）；若继续空转，升级为**工具封禁 / 切换更强模型破局**；仍无进展则**强制熔断并优雅收口**，把已收集证据和卡点结构化汇报给用户请求人工介入。
---

### 一、考察点

1. **算法抽象 + 工程落地双核考察**：Kimi 等公司直接让现场手撕轨迹循环检测函数，并连环追问“完全一样才算吗？A→B→A→B 呢？换参数干同一件事呢？”。
2. **本质洞察**：能否从“比较输入动作”跃迁到“度量环境状态增量（No-Progress / State-Loop）”——这才是区分初级和高级 Agent 工程师的分水岭。
3. **优雅降级思维**：熔断不是直接 `raise RuntimeError` 扔给用户看白屏，而是“纠偏 → 切换策略/封禁工具 → 强制收口交接人工”。

---

### 二、核心概念与动机

为什么大模型 Agent 比传统程序更容易死循环？
1. **局部视野与上下文失忆**：多轮报错日志把早期失败教训冲淡，模型忘记 5 步前已经试过这条死路；
2. **工具错误反馈含糊**：工具只返回 `Error: invalid query` 而不告诉怎么修，模型只能靠微调参数盲猜；
3. **自我强化的幻觉路径**：模型坚信“只要再换个关键词搜一下就能找到”，陷入无限探索；
4. **多 Agent 踢皮球（Ping-Pong）**：Agent A 觉得缺信息把任务退给 B，B 觉得归 A 管又退回 A，双方各自看都没重复，全局却在无限死循环。

---

### 三、底层实现原理

#### 四层循环检测 + 三级阶梯熔断状态机

```mermaid
flowchart TB
    STEP["执行一步 Tool Call -> 获取 Observation & WorldState"] --> L1["L1 精确指纹检测<br/>hash(tool, canonical_args) 重复 >= 3"]
    STEP --> L2["L2 周期振荡检测<br/>动作序列尾部匹配周期 k=2..4 (如 A-B-A-B)"]
    STEP --> L3["L3 语义/无进展检测<br/>1. 骨架/语义聚类同类动作高频<br/>2. 连续 K 步 Observation/WorldState 零有效增量<br/>3. Git/状态指纹回到历史已访问状态"]
    STEP --> L4["L4 硬预算看门狗<br/>max_steps / max_cost / wall_timeout"]

    L1 --> HIT{"是否触发循环?"}
    L2 --> HIT
    L3 --> HIT
    L4 --> HARD["直接硬熔断"]

    HIT -- "否" --> NEXT["正常进入下一轮"]
    HIT -- "第1次触发 (WARN)" --> INJ["注入纠偏系统消息<br/>点名禁止重复策略, 强制换路"]
    HIT -- "第2次触发 (RESTRICT)" --> BAN["临时屏蔽该反复工具 / 切换强模型重规划"]
    HIT -- "第3次触发 (TRIP)" --> HARD
    HARD --> ESC["强制生成阻塞诊断报告 + 保留现场转人工 (HITL)"]
```

#### 如何定义“换参数干同一件事”的数学判定？

给定轨迹 $T = [(a_1, o_1, s_1), (a_2, o_2, s_2), \dots, (a_t, o_t, s_t)]$，其中 $a_i = (\text{tool}_i, \text{args}_i)$，$o_i$ 为工具返回结果摘要，$s_i$ 为外部环境状态指纹（如 Coding Agent 中的 `git_tree_hash`、已解锁文件集合、未通过用例集合）：
1. **动作语义等价（Action Equivalence）**：
   - **轻量零成本层**：对参数剥离易变噪声（空白、大小写、页码 `page/offset/limit`、时间戳、无关标点），抽取**意图骨架** `(tool_name, target_resource, normalized_tokens)`；
   - **语义相似层**：对搜索类/查询类参数计算字符 Jaccard / 轻量 Embedding 余弦相似度，若 $\text{sim}(a_i, a_j) \ge 0.85$ 则归入同一意图簇。
2. **进展度量（Progress Metric — 决定性判据）**：
   - 仅“同类工具连调 4 次”不一定算死循环（例如连读 4 个不同文件是在正常推进探索！）；
   - 真正判定语义循环的条件是 **“同类意图高频重复” AND “零有效状态进展”**：
     - 连续 $W$ 步（如 $W=4$）工具返回结果的信息增益（新命中条目/新错误信息/新修改文件）为 0 或高度重复（$\text{sim}(o_i, o_{i-1}) \ge 0.9$）；
     - 或环境状态哈希 $s_t$ 再次命中历史集合 $\{s_1, \dots, s_{t-2}\}$（例如“改代码→回滚→又改回原样”的状态环）。

---

### 四、实例推演

| 轨迹样本 | 是否死循环？ | 哪一层捕获？ | 处理动作 |
| :--- | :--- | :--- | :--- |
| `read(a.py)` → `read(b.py)` → `read(c.py)` → `read(d.py)` | **否**（正常探索） | 均不触发（每次新读文件，状态增量 > 0） | 放行 |
| `run_sql("SELECT * FROM u")` 连续 3 次报 `table u not found` | **是**（精确循环） | **L1 精确指纹** | 注入提示：表 `u` 不存在，先查 `SHOW TABLES` |
| `edit(x.py, v2)` → `pytest(fail A)` → `edit(x.py, v1)` → `pytest(fail B)` → `edit(x.py, v2)` | **是**（周期振荡+状态回环） | **L2 周期检测 + L3 状态指纹回环** | 指出代码在 `v1/v2` 间往复，禁止重复旧方案并升级强模型/人工 |
| `grep("err_401")` → `grep("error 401")` → `grep("401_err")` → `grep("401 error")` 全部返回 0 命中 | **是**（语义空转） | **L3 参数骨架聚类 + 连续零结果增量** | 注入提示：4 次语义相近关键词搜索均无结果，改用目录浏览或放宽维度 |

---

### 五、方案对比

| 检测维度 | 捕获能力 | 误杀率 | 额外成本 | 局限性 |
| :--- | :--- | :--- | :--- | :--- |
| **最大步数 / 成本硬上限** | 兜底所有循环 | 低 | 0 | 反应最慢，烧完预算才发现 |
| **精确调用指纹计数** | 抓死磕同一参数 | 极低 | 极低（内存哈希） | 抓不到 A→B→A→B 和换参数空转 |
| **动作周期检测（N-gram）** | 抓多步乒乓振荡 | 极低 | 极低 | 每次微调参数时指纹不同会逃逸 |
| **状态回环 + 骨架/语义无进展检测** | **抓“换参数干同一件事”与代码反复横跳** | 低（需结合进展度量防误杀正常翻页） | 低（轻量归一化/小向量计算） | 需为关键工具定义合理的“进展/状态指纹” |
| **独立 Critic LLM 旁路审查** | 可识别高阶逻辑原地踏步 | 最低 | 较高（需额外模型调用） | 适合仅在步数过半或 L3 疑似预警时按需触发 |

---

### 六、工程实现

#### Python：面试手撕级——覆盖精确重复、周期振荡与语义无进展的三层轨迹循环检测器

```python
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any


@dataclass
class StepRecord:
    tool_name: str
    args: dict[str, Any]
    obs_signature: str  # 工具返回摘要哈希或归一化错误类型（如 "EMPTY" / "ERR:404"）
    world_state_hash: str | None = None  # 可选：环境状态指纹（如 git diff/tree hash）
    new_info_count: int = 0  # 本步新增的有效实体/命中数（0 表示无增量）


@dataclass
class LoopCheckResult:
    is_loop: bool
    loop_type: str = "NONE"  # EXACT | PERIODIC | STATE_CYCLE | SEMANTIC_NO_PROGRESS
    reason: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)


def _canonical_args_hash(tool: str, args: dict[str, Any]) -> str:
    raw = json.dumps({"t": tool, "a": args}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def _normalize_tokens(args: dict[str, Any]) -> set[str]:
    """剥离页码/数字/符号/大小写，抽取用于语义相似性比较的词元集合。"""
    filtered = {k: v for k, v in args.items() if k not in {"page", "offset", "limit", "cursor", "retry"}}
    text = json.dumps(filtered, ensure_ascii=False).lower()
    tokens = set(re.findall(r"[a-z]{2,}|[\u4e00-\u9fff]{1,2}", text))
    return tokens


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def detect_trajectory_loop(
    steps: list[StepRecord],
    exact_threshold: int = 3,
    max_period: int = 4,
    semantic_window: int = 5,
    semantic_sim_threshold: float = 0.65,
) -> LoopCheckResult:
    """
    综合检测一条 Agent 执行轨迹是否存在循环：
    1) 精确重复  2) 周期振荡(A->B->A->B)  3) 环境状态回环  4) 换参数语义空转
    """
    if len(steps) < 2:
        return LoopCheckResult(False)

    exact_fps = [_canonical_args_hash(s.tool_name, s.args) for s in steps]

    # 1. 精确重复检测：同一 (tool, args) 在全轨迹或近期窗口出现 >= exact_threshold 次
    recent_counts = Counter(exact_fps[-8:])
    top_fp, cnt = recent_counts.most_common(1)[0]
    if cnt >= exact_threshold:
        return LoopCheckResult(True, "EXACT", f"完全相同的工具调用在近 8 步重复 {cnt} 次", {"fp": top_fp})

    # 2. 周期振荡检测：检查尾部是否存在长度为 k (2..max_period) 的紧邻重复周期
    n = len(exact_fps)
    for k in range(2, min(max_period, n // 2) + 1):
        if exact_fps[n - k : n] == exact_fps[n - 2 * k : n - k]:
            return LoopCheckResult(True, "PERIODIC", f"检测到长度为 {k} 的周期性路径振荡", {"period": k})

    # 3. 环境状态回环检测：写操作后状态回到了曾经出现过的更早状态（排除纯只读不改状态）
    seen_states: dict[str, int] = {}
    for idx, s in enumerate(steps):
        if not s.world_state_hash:
            continue
        prev = seen_states.get(s.world_state_hash)
        # 与上一步不同但与更早历史相同，说明改完又改回去了（A -> B -> A）
        if prev is not None and prev < idx - 1 and steps[idx - 1].world_state_hash != s.world_state_hash:
            return LoopCheckResult(
                True,
                "STATE_CYCLE",
                f"环境状态在第 {idx} 步回退到第 {prev} 步的历史指纹（无效往复）",
                {"state_hash": s.world_state_hash, "from": prev, "to": idx},
            )
        seen_states[s.world_state_hash] = idx

    # 4. 换参数但干同一件事的语义无进展循环检测
    if len(steps) >= semantic_window:
        win = steps[-semantic_window:]
        # 条件 A：窗口内几乎全是无有效信息增量的空转（或连续返回同一种报错/空结果）
        no_progress = sum(1 for s in win if s.new_info_count == 0) >= semantic_window - 1
        same_obs = Counter(s.obs_signature for s in win).most_common(1)[0][1] >= semantic_window - 1
        if no_progress or same_obs:
            # 条件 B：同工具高占比 且 参数意图高度相似（线上可替换为轻量 Embedding 余弦相似度）
            dominant_tool, tool_cnt = Counter(s.tool_name for s in win).most_common(1)[0]
            if tool_cnt >= semantic_window - 1:
                tool_steps = [s for s in win if s.tool_name == dominant_tool]
                token_sets = [_normalize_tokens(s.args) for s in tool_steps]
                sims = [
                    _jaccard(token_sets[i], token_sets[j])
                    for i in range(len(token_sets))
                    for j in range(i + 1, len(token_sets))
                ]
                avg_sim = sum(sims) / max(len(sims), 1)
                if avg_sim >= semantic_sim_threshold:
                    return LoopCheckResult(
                        True,
                        "SEMANTIC_NO_PROGRESS",
                        f"连续在 {dominant_tool} 上微调参数空转（平均语义相似度 {avg_sim:.2f}）且无有效进展",
                        {"tool": dominant_tool, "avg_sim": round(avg_sim, 2)},
                    )

    return LoopCheckResult(False)
```

---

### 七、易混淆点

1. **误区：只要连续调用同一个工具 4 次就是死循环。**
   - **纠正**：编码 Agent 连续调 6 次 `read_file` 看 6 个不同模块、或者检索 Agent 分页读取有效新数据，都是在**推进任务进展**。循环的判据绝对不能只看 `tool_name`，必须耦合**参数相似度 + 观测/环境增量（Progress Delta）**。
2. **误区：Multi-Agent 死循环只在单个 Agent 内部发生。**
   - **纠正**：多 Agent 系统里最常见的是**跨 Agent 乒乓循环**（Planner 派给 Coder，Coder 报需求不清退回 Planner，Planner 原样再派一次）。必须在全局协调层按 `trace_id` 记录跨 Agent 的 `(from_agent, to_agent, task_hash)` 交接次数，限制最大 `handoff_hops`（如 ≤ 3）。

---

### 八、高频连续追问

1. **追问**：*“上面的代码里用了词元 Jaccard 算相似度，如果模型第一次搜中文‘内存泄漏’，第二次搜英文‘OOM’，第三次搜‘heap full’，字面完全不重叠怎么办？”*
   - **思路**：把 `_jaccard` 替换或补充为**轻量多语言句向量模型（如 BGE-M3 / MiniLM）的余弦相似度**，就能把“内存泄漏 / OOM / heap full”归到同一语义簇；更重要的是，即便语义向量算不准，**“连续 5 步 `new_info_count == 0` 且总进度停滞”的纯结果无进展检测**本身就能把这类盲目换词空转兜住。
2. **追问**：*“检测到循环注入纠偏提示后，模型嘴上说‘好的我换个思路’，下一轮又手滑调了同一个工具怎么办？”*
   - **思路**：绝不能只靠“嘴上劝说（Prompt 纠偏）”。进入二级熔断时必须实施**硬性执行层拦截**：在调度器里把引起循环的 `(tool, args_pattern)` 加入本轮黑名单，或者直接从下一次请求的 `tools` 列表中暂时摘除该工具（或将其替换为“强制输出阻塞总结”的收口工具），从物理上剥夺模型继续空转的通道。
