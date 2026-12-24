---
id: G-PRM-02
tier1: general
project_id: null
module: 10-prompt-llm
subtopic: 大小模型协同分工、路由降级与中途切换模型上下文延续
qtype: 技术对比题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
  - note_id: SEED-001
    company: 小红书
    role: Agent 与全栈方向
    round: 二面
    original_phrasing: 为什么一些记忆管理、上下文压缩任务可以交给小模型完成？相比大模型有什么优势？
  - note_id: XHS-001
    company: 腾讯
    role: Agent开发
    round: 一面
    original_phrasing: 如果已经进行了很多轮对话，中途从模型 A 切换到模型 B，怎么保证上下文和任务还能继续？
  - note_id: XHS-014
    company: 快手
    role: Agent岗
    round: 一面
    original_phrasing: 整条链路几个环节有大模型；意图识别用什么规格；换小模型除了延迟还看什么
  - note_id: XHS-016
    company: 百度
    role: Agent开发
    round: 一面
    original_phrasing: 上下文压缩时，是用一个全新的模型给模型做压缩还是什么
chains:
  - chain-context-memory
  - chain-eval-cost
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - 大小模型协同
  - 模型路由
  - 降级兜底
  - 中途切换模型
  - 成本延迟权衡
title: 为什么记忆管理、上下文压缩与意图路由可以交给小模型？大小模型路由与降级兜底怎么设计，多轮中途切换模型如何保证上下文延续？
oral_script: |
  把记忆提取、上下文压缩和意图路由交给小模型（如 7B/8B/14B 或轻量 Flash/Mini 模型），根本原因在于**任务能力需求与模型成本结构高度匹配**。这些任务本质上属于“给定封闭上下文做信息抽取、分类或改写”，不需要大模型跨领域深度推理或长链路代码规划能力；换成小模型后有四个直接收益：第一，**单价低 5～20 倍**，尤其上下文压缩和记忆抽取往往在后台高频触发，用旗舰模型成本会迅速失控；第二，**首字延迟（TTFT）和吞吐极快**，意图路由放在主链路最前面，每省 300ms 都是端到端体验的净提升；第三，**支持独立并发和私有化部署**，不挤占主模型珍贵的 TPM 额度，也更便于保护隐私；第四，**易于针对固定 Schema 做轻量 SFT 蒸馏**，在单一路由/抽取任务上微调后的 8B 模型准确率完全可以追平甚至超过零样本通用大模型。

  在工程上设计大小模型路由与降级，我习惯用**“三级漏斗 + 置信度升级（Cascading）”**：第一级先走确定性规则/正则/嵌入分类，零模型成本处理掉明确指令；第二级走小模型完成常规意图分类、简单问答、记忆摘要与压缩；第三级当小模型输出低置信度、JSON 校验失败、工具调用连错、或者命中复杂任务特征（跨文件重构、多跳推理、高危决策）时，自动**升级（Escalate）到大模型**兜底；同时反向也要有**过载/故障降级**：当主模型限流或超时时，按优先级把非核心任务平滑切到备选模型，保住 SLA。

  至于面试常追问的“**多轮对话跑了一半，中途从模型 A 切换到模型 B，怎么保证上下文和任务不断裂**”：核心秘诀是**状态与厂商解耦**。我们在后端维护一套**厂商中立的规范化消息与任务状态模型（Canonical Session State）**，不依赖某家模型的服务端有状态 Thread API。切换瞬间做四件事：第一，剥离模型 A 专属且不兼容的内部字段（比如加密的 `reasoning_signature`、`thought` 私有块）；第二，按模型 B 的接口协议重适配工具定义和历史 `tool_call_id` 映射（保证成对合规不报 400）；第三，检查模型 B 的上下文窗口预算，若 B 窗口更小则先触发一次保约束压缩并把结构化“任务账本/当前计划状态”显式注入 System/首条消息；第四，注意切模型必然导致前缀 KV Cache 冷启动，尽量在**任务阶段边界（Turn 之间）**切换而不是单步工具循环中途乱切。
---

### 一、考察点

1. **成本与能力匹配意识**：理解哪些子任务是“封闭信息处理（小模型够用）”，哪些是“开放复杂推理（必须大模型）”，换小模型时除了看延迟还要看什么（准确率、幻觉率、指令遵循、JSON 稳定性、长尾召回）。
2. **模型路由与弹性治理**：能否设计既有“小升大（质量兜底）”又有“大降备（故障/限流容灾）”的双向路由机制。
3. **多模型互操作工程细节**：真正解决过跨厂商 API 差异（OpenAI / Anthropic / Gemini / DeepSeek 在 `tool_call_id`、`reasoning_content`、角色交替规则上的坑）。

---

### 二、核心概念与动机

在一个完整 Agent 请求链路中，可能包含 5～6 个需要模型介入的环节：
1. 入口意图识别 / 知识库路由；
2. Query Rewrite（多轮指代消解）；
3. 主 Agent 多步规划与工具决策；
4. 超长工具结果提炼 / 历史上下文压缩；
5. 异步长期记忆提取与冲突判断；
6. 最终输出合规/安全复检。

如果 6 个环节全部硬扛旗舰推理模型，不仅延迟动辄翻倍、账单飙升 5～10 倍，还会把主模型的并发配额耗尽在低价值杂活上。**好钢用在刀刃上**：把旗舰模型集中在第 3 步核心推理决策，其余环节按“规则优先 → 小模型主力 → 异常升大模型”分层治理。

---

### 三、底层实现原理

#### 1. 大小模型分级路由与双向兜底架构

```mermaid
flowchart TB
    REQ["用户请求"] --> L1["L1: 确定性规则 / 缓存 / 向量路由<br/>(<5ms, 0 Token)"]
    L1 -- "未命中" --> L2["L2: 小模型路由与轻执行<br/>(意图分类 / 简单问答 / 压缩 / 记忆提取)"]
    L2 --> CHK{"质量门控<br/>置信度 / Schema校验 / 复杂度标记"}
    CHK -- "达标" --> DONE["直接交付结果"]
    CHK -- "低置信 / 复杂多步 / 校验失败" --> L3["L3: 旗舰大模型主循环<br/>(复杂规划 / Coding / 高风险推理)"]
    L3 --> HEALTH{"可用性熔断<br/>超时 / 429 / 5xx"}
    HEALTH -- "正常" --> DONE
    HEALTH -- "触发熔断" --> FB["跨厂商备选模型降级<br/>(经 Canonical State 协议适配)"]
    FB --> DONE
```

#### 2. 多轮中途切换模型（Model A → Model B）无缝延续的四大协议转换步骤

不同厂商的模型接口存在隐蔽的不兼容雷区：
- **思考链私有签名**：例如 Anthropic 的 `thinking` block 带加密 `signature`、部分模型把思考放在 `reasoning_content` 独立字段；直接原样传给模型 B 会报 `400 Bad Request` 或破坏模型 B 的注意力；
- **`tool_call_id` 格式限制**：有的厂商要求 ID 严格匹配特定正则与长度（如 9 位字母数字），有的允许任意 UUID，直接透传会触发协议校验报错；
- **角色交替规则**：部分模型严禁连续两条 `user` 或连续两条 `assistant`，也严禁 `system` 出现在消息列表中间；
- **窗口与能力差异**：模型 A 支持 200K 上下文，备选模型 B 只有 64K，切换前必须先做 Token 估算与结构化裁剪。

**核心解耦设计**：后端永远以**平台自有的 Canonical Message IR（中间表示）+ 外部显式任务状态账本（目标、已验证事实、当前待办、用户硬约束）**持久化会话；每次调用前通过 `ProviderAdapter` 实时编译成目标模型的原生 Payload。

---

### 四、实例推演

#### 场景：换小模型后“除了延迟，还要看哪些指标才敢全量上线？”

某电商/研发 Agent 团队计划把“意图路由 + 上下文压缩”从旗舰模型换成自部署的 8B 小模型，不能只测“延迟降了 65%”就直接切流，必须走**影子流量（Shadow Traffic）+ 离线多维评估**：
1. **核心业务指标不跌破红线**：
   - 意图路由看 **宏平均 F1 / 误路由率**（尤其高危意图误判为闲聊的漏杀率）；
   - 上下文压缩看 **关键约束保留率**（压缩后用户之前提过的“不要改数据库表结构”“预算不超过 2000”是否还在）和 **下游主任务最终成功率（End-to-End Pass Rate）**——如果小模型省了 0.01 元压缩费，却因为漏信息导致主大模型多走 3 轮工具调用，总成本反而是亏的！
2. **结构化稳定性**：JSON Schema 首次通过率（First-pass Valid Rate）是否 ≥ 99%；
3. **抗注入与边界遵循**：面对用户夹带乱码、超长噪声或 Prompt Injection 时，小模型通常比大模型更容易被带偏，必须单独跑安全回归集；
4. **不确定性校准（Calibration）**：小模型能否在拿不准时老实输出 `NEED_ESCALATION`，而不是自信胡猜。

---

### 五、方案对比

| 协同策略 | 成本优势 | 端到端延迟 | 质量上限 | 实现复杂度 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **全链路单一旗舰模型** | 差 | 较高 | 高 | 最低 | 早期 MVP 验证、低频极高客单价任务 |
| **按职责静态分工（小模型管辅路，大模型管主路）** | **高** | **低** | **高** | 中 | **工业界最常见**：小模型做路由/改写/摘要/记忆，大模型做核心规划 |
| **级联升级（Cascading：小先试，不稳升大）** | **极高** | 均值极低（长尾略高） | 高 | 中高（依赖精准升级判断器） | 高并发客服、简单与复杂查询混合占比 8:2 的业务 |
| **独立全新模型做上下文压缩 vs 同模型自压缩** | 独立小模型更省钱 | 独立小模型更快 | 独立小模型专项微调更稳 | 中 | 生产优先用**独立轻量模型**做压缩（避免主模型带入推理惯性且不占主模型配额）；仅在极度看重同前缀缓存复用时才考虑同模型分支压缩 |

---

### 六、工程实现

#### Python：厂商中立 Canonical Session 跨模型无损切换适配器

```python
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CanonicalMessage:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_call_id: str | None = None
    # 厂商私有思考签名仅标记来源，跨模型切换时自动剥离
    reasoning_text: str | None = None
    origin_provider: str | None = None


def adapt_messages_for_target_model(
    history: list[CanonicalMessage],
    task_ledger_summary: str,
    target_provider: str,
    target_max_tokens: int,
    token_estimator: Any,
) -> list[dict[str, Any]]:
    """
    将规范化历史安全编译为目标模型 B 的请求体：
    1. 剥离不兼容的跨厂商私有推理块；
    2. 规范化 tool_call_id 避免厂商校验 400；
    3. 注入结构化任务账本保证目标与约束连续性；
    4. 合并连续同角色消息，满足严格交替约束。
    """
    id_remap: dict[str, str] = {}

    def normalize_id(raw_id: str) -> str:
        if raw_id not in id_remap:
            id_remap[raw_id] = f"tc{len(id_remap) + 1:06d}"  # 全厂商兼容短 ID
        return id_remap[raw_id]

    compiled: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": f"[任务状态交接账本]\n{task_ledger_summary}\n请严格继承上述已确认约束继续执行。",
        }
    ]

    for msg in history:
        if msg.role == "system":
            continue
        item: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.role == "assistant" and msg.tool_calls:
            item["tool_calls"] = [
                {**tc, "id": normalize_id(tc["id"])} for tc in msg.tool_calls
            ]
        elif msg.role == "tool" and msg.tool_call_id:
            item["tool_call_id"] = normalize_id(msg.tool_call_id)
        # 仅当目标厂商与原厂商一致时才保留思考内容，否则安全剥离
        if msg.reasoning_text and msg.origin_provider == target_provider:
            item["reasoning_content"] = msg.reasoning_text

        # 防止连续相同 user/assistant 角色在某些模型报错
        if compiled and compiled[-1]["role"] == item["role"] and item["role"] in ("user", "assistant") and not item.get("tool_calls"):
            compiled[-1]["content"] += "\n" + item["content"]
        else:
            compiled.append(item)

    # 若超出目标模型窗口预算，按成对安全边界裁剪最老轮次（保留 system 账本与最近轮）
    while token_estimator(compiled) > int(target_max_tokens * 0.8) and len(compiled) > 3:
        removed = compiled.pop(1)
        if removed.get("tool_calls"):
            while len(compiled) > 2 and compiled[1].get("role") == "tool":
                compiled.pop(1)
    return compiled
```

---

### 七、易混淆点

1. **误区：用小模型做压缩一定更省钱。**
   - **纠正**：要算**全局总账**而不是单步账。如果小模型把关键报错堆栈或用户硬约束压丢了，导致主大模型误判重做、额外多跑 2 轮长上下文调用，总费用和延迟反而更高。因此压缩小模型必须配合“硬约束账本外置”和“端到端成功率回归测试”。
2. **误区：中途切换模型只需要改一下配置里的 `model_name` 字符串就行。**
   - **纠正**：直接改 `model_name` 极易触发三大故障：① 历史消息里的加密 `thinking`/私有工具格式导致 400 报错；② 切到弱模型后不遵守旧工具 Schema 产生死循环；③ 前缀 KV Cache 彻底失效引发 TTFT 飙升和输入费用陡增。必须经过协议适配层并在合理的轮次边界切换。

---

### 八、高频连续追问

1. **追问**：*“在级联路由里，你怎么判断小模型对当前问题‘搞不定’，需要升级给大模型？”*
   - **思路**：四类信号组合触发升级：① **显式自评信号**（小模型路由时输出 `confidence` 或 `needs_deep_reasoning` 标志）；② **采样不确定性**（分类关键 Token 的 `logprobs` 熵过高或 Top1/Top2 概率差过小）；③ **硬校验失败**（输出 JSON 解析/Schema 校验失败、调了不存在的工具或参数校验不过）；④ **执行轨迹异常**（小模型连续 2 步工具报错或被循环检测器捕获），立即无缝升级大模型接管。
2. **追问**：*“上下文压缩如果用新开的独立小模型，会不会破坏主模型的 Prompt Cache？”*
   - **思路**：压缩这件事本身（把旧历史替换为摘要）**无论谁来做，只要改写了主模型的历史前缀，都会让下一次主模型调用从改动点之后失效 KV Cache**。所以最佳实践是**不要每轮都频繁小碎步压缩**，而是设高水位线（如达到窗口 70%～80%）才一次性做大块归档压缩，同时保持 System Prompt + 工具定义前缀纹丝不动，把缓存失效摊薄到极低频率。
