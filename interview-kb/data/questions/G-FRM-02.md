---
id: G-FRM-02
tier1: general
project_id: null
module: 15-frameworks-products
subtopic: Claude Code、Codex、Cursor 架构差异与回车到输出全链路
qtype: 底层原理题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-002
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: 介绍下AICoding笔试题，拿到题目后如何解读、实现？
  - note_id: XHS-004
    company: 网易互娱
    role: Agent开发
    round: 未知
    original_phrasing: 做了多久，用AI开发的吗，怎么用AI开发的？
  - note_id: XHS-005
    company: 字节跳动
    role: Agent开发
    round: 二面
    original_phrasing: 你觉得Claude Code的亮点是什么？
  - note_id: XHS-007
    company: 阿里巴巴
    role: AI应用开发
    round: 二面
    original_phrasing: 这个助手一定程度上参考了 Claude Code 的架构，是吗？
  - note_id: XHS-009
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: 你平时用什么AI编程工具？
  - note_id: XHS-014
    company: 快手
    role: Agent岗
    round: 一面
    original_phrasing: AI Coding 投屏：用自己的或官方工具完成一道工程题（格式校验 / 出报告），考察过程，做到什么程度算可以交
  - note_id: XHS-015
    company: 快手
    role: Agent研发
    round: 一面
    original_phrasing: 你平时 vibe coding 怎么去做交付？
  - note_id: XHS-018
    company: 京东
    role: 后端实习（Agent）
    round: 一面/二面(HR面)
    original_phrasing: codex 和 cursor 有什么区别？
  - note_id: XHS-020
    company: 蚂蚁集团
    role: AI Agent实习生
    round: 二面
    original_phrasing: 平时怎么用 AI Coding？主要用在哪些开发环节？AI Coding 流程是什么？怎么验证结果？
  - note_id: XHS-022
    company: 高德（阿里）
    role: Agent后端开发
    round: 一面
    original_phrasing: 你目前日常使用哪些 AI 工具？是否了解 Spec Coding 与 Vibe Coding 的区别？是否了解 KPC、Plan mode 等 AI 编程模式？
  - note_id: XHS-023
    company: 小红书
    role: AI Coding方向
    round: 一面
    original_phrasing: 在使用 Claude Code 或 Codex 这类 Coding Agent 产品时，从用户输入 Prompt、按下回车开始，一直到 AI 将所有内容展示在屏幕上，整个过程中可能经历哪些步骤？
  - note_id: XHS-025
    company: 虾皮（Shopee）
    role: Agent开发
    round: 二面
    original_phrasing: 那你知道现在你接触过哪些 Harness 的开源项目？有接触过吗？像 Codex、OpenClaw、Claude Code 这种，源码泄漏你有读过吗
  - note_id: XHS-028
    company: 滴滴
    role: Agent开发
    round: 一面/二面
    original_phrasing: 用过的 AI Coding 工具，遇到过什么难点
  - note_id: XHS-036
    company: 联想
    role: AI全栈
    round: 一面
    original_phrasing: 工作中是否用到 AI 代码助手？训练相关工作是手写为主还是借助 AI 解决？
  - note_id: XHS-038
    company: 月之暗面（Kimi）
    role: Agent开发
    round: 一面
    original_phrasing: 平时 AI 编程用得多吗？如果学弟学妹请你分享 AI 编程经验，请讲三个技巧。
chains:
  - chain-multi-agent-coding
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - Claude Code
  - Codex
  - Cursor
  - Coding Agent
  - Spec Coding
title: 主流 Coding Agent（Claude Code、Codex、Cursor）的核心架构差异是什么？从用户输入 Prompt 按下回车到屏幕输出全链路经历了哪些步骤？
oral_script: |
  谈 Claude Code、Codex 和 Cursor 的架构差异，我会明确区分**公开文档/开源可验证的形态设计**与**通用 Coding Agent 参考实现模式**，不把未公开的闭源私有细节当官方事实乱说。

  从产品形态与核心设计哲学看，三者代表了三条清晰路线：
  - **Cursor（AI 原生 IDE 路线）**：基于 VS Code 深度集成，核心优势是**极致的编辑器视觉上下文与人机高频协同**——能直接拿到当前打开文件、光标位置、LSP 语法诊断报错、内联 Diff 审阅和 Tab 级实时补全；同时为了快速定位大仓库代码，官方公开方案结合了代码库语义索引（Codebase Indexing）与多文件 Agent 模式，适合开发者深度在场、边看边改的交互式研发。
  - **Claude Code（终端原生 + 极简 Agentic Harness 路线）**：Anthropic 推出的终端原生 Agent，公开定位强调“贴近 Unix 哲学、不绑定特定 IDE”，核心亮点是**重 Agentic Search 而轻静态向量索引**——直接用少量高复用原语工具（读文件、局部编辑、`glob/grep`、受控 Bash、子代理隔离探索与项目级 `CLAUDE.md` 规范文件）动态探索实时工作区，配合 Plan Mode 先审方案再动刀、权限分级确认以及自动上下文压缩，天然可嵌入本地终端、CI 管道与无头自动化脚本。
  - **Codex（开源本地 CLI 沙箱 + 云端异步任务双形态）**：OpenAI 既有开源的 **Codex CLI**（公开源码可见基于操作系统原生沙箱如 macOS Seatbelt / Linux Landlock + 审批模式、阅读 `AGENTS.md` 规范并在本地跑迭代闭环），也提供**云端异步 Codex 形态**（在隔离云容器里拉取仓库、并行执行多任务、跑测试并产出可审查 PR Diff），更偏向**“任务委派 + 隔离沙箱异步交付”**。

  再答小红书极爱考的全链路题：**“在 Claude Code / Codex 里输入 Prompt 按下回车，一直到屏幕渲染出最终回答，经历了哪些步骤？”** 可以按标准 Coding Agent 架构拆成 8 步：
  1. **输入预处理与本地指令解析**：拦截 `/compact`、`/plan` 等斜杠命令或 `@file` 引用，读取本地会话历史；
  2. **分层上下文组装（对齐 Prompt Cache）**：静态前缀置顶（System Prompt + 工具 Schema + `CLAUDE.md`/`AGENTS.md` 项目规范 + Skill 元数据），尾部追加当前工作目录、Git 分支/状态、历史轨迹与本次用户输入；
  3. **窗口预算检查与自动压缩**：估算 Token 占比，若逼近安全水位则按成对边界触发历史摘要压缩，保住硬约束与最近工具轮次；
  4. **流式请求模型 API**：带上 Prefix Cache 复用，发起流式调用并由增量解析器分离思考流、正文流与工具调用意图；
  5. **工具安全门控与并发调度**：遇到 `tool_calls` 时，先过 Pre-tool 权限/沙箱校验（高危命令挂起弹窗要用户确认），把多个只读工具并发执行、写工具串行执行，输出做头尾分层截断防撑爆窗口；
  6. **循环观察与自我修正（Agent Loop）**：把 `tool_result` 追加回上下文进入下一轮推理，持续“搜索 → 改码 → 跑编译/测试 → 按报错修复”直到任务收敛或触发步数/循环护栏；
  7. **持久化与可观测落盘**：把本轮消息、Token/费用统计和状态快照持久化到本地会话文件；
  8. **终端/UI 增量渲染与收口**：将 Markdown、代码块高亮、Unified Diff 与最终总结流式渲染到屏幕，归还输入焦点。
---

### 一、考察点

1. **真实工程视角看主流产品**：是否真正深度用过并思考过 Claude Code、Codex、Cursor 的设计哲学（IDE 耦合 vs 终端原语 vs 云端/本地沙箱异步委派），且具备技术诚实度（清楚区分公开/开源事实与通用参考模式）。
2. **Coding Agent 端到端链路还原**：从“按下回车”到“屏幕输出”的 8 步完整剖析，覆盖前缀组装、压缩、流式解析、权限确认、并发读写工具循环与终端渲染。
3. **研发交付方法论（Spec Coding vs Vibe Coding）**：考察候选人在真实写代码时是否盲目乱让 AI 吐代码（Vibe Coding），还是懂得先写规格/计划（Spec/Plan Mode）+ 自动化测试验收 + 逐行 Diff 审查的工程交付习惯。

---

### 二、核心概念与动机

为什么同样调用顶级大模型，优秀 Coding Agent 的实测成功率却能比裸对话 API 高出数倍？
核心秘密不在“某句神奇的 Prompt”，而在于**围绕模型搭建的 Harness（确定性工程外壳）**：
- **实时真相获取**：代码每秒都在变，靠精确搜索 + 符号导航 + 真实运行测试获取环境反馈（Environment Grounding），而不是靠模型凭记忆瞎编；
- **人机可控边界**：通过 Plan Mode（先对齐方案再写代码）、权限分级审批、Git Diff 预览与自动化单测回归，让人类牢牢掌握架构方向与合并权；
- **抗长程退化**：靠规范文件（`CLAUDE.md` / `AGENTS.md`）、子代理探索隔离、高水位压缩与 Prefix Cache 对齐，让 Agent 跑 20～50 步依然不失忆、不爆预算。

---

### 三、底层实现原理

#### 从按下回车到屏幕输出：Coding Agent 标准 8 步全链路（通用参考架构）

```mermaid
flowchart TB
    S1["1. 输入解析<br/>拦截 /命令、展开 @文件引用、校验会话状态"] --> S2["2. 缓存友好上下文组装<br/>[静态前缀: System + Tools + CLAUDE.md/AGENTS.md]<br/>+ [Append-Only 历史] + [动态尾挂: cwd/git状态/User Prompt]"]
    S2 --> S3{"3. 上下文预算检查<br/>是否逼近压缩水位?"}
    S3 -- "是" --> COMP["成对安全摘要压缩<br/>(保留目标约束 + 最近轮次)"]
    S3 -- "否" --> S4
    COMP --> S4["4. 流式调用 LLM API (复用 Prefix Cache)<br/>增量拆分 Thinking / ToolCalls / Content"]

    S4 --> S5{"5. 是否包含 tool_calls?"}
    S5 -- "是" --> PERM["Pre-tool 权限 & 沙箱门控<br/>只读放行 / 高危写或命令弹窗 HITL 确认"]
    PERM --> EXEC["工具调度器<br/>只读并发批处理 / 写工具串行 + 输出分层截断"]
    EXEC --> LOOP["追加 tool_result -> 死循环/预算检查 -> 回到 Step 3"]
    LOOP --> S3

    S5 -- "否 (收敛完成)" --> S7["7. 持久化会话快照 & Token/成本统计落盘"]
    S7 --> S8["8. TUI / IDE 渲染引擎<br/>流式 Markdown 高亮 + Unified Diff 展示 + 归还焦点"]
```

---

### 四、实例推演

#### Spec Coding（规格驱动）vs Vibe Coding（直觉驱动）实战交付对比

面试官常问：“你平时用 AI Coding 怎么交付？如何确保质量？”

| 维度 | Vibe Coding（直觉随性流） | **Spec Coding + Plan Mode（工程规格流 — 推荐回答）** |
| :--- | :--- | :--- |
| **开场动作** | 直接丢一句模糊需求：“帮我写个订单导出模块”，让 AI 一口气狂改 15 个文件 | 先在 **Plan Mode** 或文档里明确写清 **Spec**：接口契约、数据结构、边界条件、不在范围内的改动、验收测试清单 |
| **上下文供给** | 不限范围任由 AI 乱扫全仓，很快上下文爆炸失忆 | 显式指明入口文件、现有同类代码范例与项目规范（`AGENTS.md`/`CLAUDE.md`），先用只读子代理摸清调用链 |
| **变更节奏** | 一次性大改几千行，报错后反复贴日志让 AI 盲修 | **小步闭环（Small Diff）**：每实现一个小模块立刻跑编译、Lint、单测，绿灯后再推下一步 |
| **最终验收标准** | “看起来能跑了就提交” | ① 自动化门控全绿（单测 + 边界/异常用例 + 类型/静态检查）；② **人工逐行 Review Git Diff**（查隐蔽安全、并发、边界和无用冗余改动）；③ 确认无回归后再提交 PR |

---

### 五、方案对比

#### Claude Code vs Codex vs Cursor 核心架构维度对比

> **事实边界声明**：下表严格基于各产品公开文档、开源仓库（如 Codex CLI）及公开可观测交互行为整理；不臆测未公开的闭源服务端私有实现细节。

| 对比维度 | **Cursor** | **Claude Code** | **Codex（CLI + Cloud 双形态）** |
| :--- | :--- | :--- | :--- |
| **宿主形态** | AI 原生 IDE（深度定制 VS Code 桌面编辑器） | 终端原生 CLI（同时延伸至 IDE 扩展/CI 无头模式） | 开源本地终端 CLI（Rust/TS 演进）+ 云端隔离容器异步工作台 |
| **核心优势场景** | 人在场高频互动：Tab 实时补全、内联 Diff 审阅、LSP 诊断联动 | 复杂跨文件探索、深度终端工程闭环、脚本化/自动化管道集成 | 强沙箱边界的本地执行 + 多任务云端并行异步委派与 PR 交付 |
| **代码库感知方式** | 公开支持代码库语义索引（Codebase Indexing）+ 编辑器实时状态 + 工具检索 | 偏向 **Agentic Search**（按需 `glob/grep/read` 动态探索实时文件，避免索引滞后） | 本地 CLI 偏向工作区工具/命令探索；云端任务在预拉取仓库镜像的容器内检索执行 |
| **规范注入机制** | `.cursor/rules` 等项目规则文件 | `CLAUDE.md` 层级规范文件 + Skills/Hooks | `AGENTS.md` 层级规范文件 |
| **隔离与安全机制** | 编辑器内权限提示 + 命令确认/工作区限制 | 分级权限模式（默认确认 / 计划只读 / 自动编辑）+ Hooks 拦截 | 本地 CLI 结合 OS 原生沙箱（Seatbelt/Landlock 等）与审批策略；云端任务天然运行在隔离容器（默认断外网） |
| **人机协作节奏** | 同步紧耦合（开发者逐块 Accept/Reject） | 同步半自治（Plan 对齐 → 连续多步自测自修 → 人工审 Diff） | 本地同步 + 云端高度异步（发多个 Task 后台并行跑，统一审 PR） |

---

### 六、工程实现

#### Python：最小透明 Coding Agent 回车到输出的参考主循环骨架（参考模式示意）

```python
from typing import Any


async def run_coding_turn(
    session: Any,
    user_input: str,
    llm_client: Any,
    tool_gateway: Any,
    renderer: Any,
    max_steps: int = 25,
) -> None:
    """Coding Agent 单次用户输入（回车到屏幕输出）的典型参考实现骨架。"""
    # Step 1: 拦截本地斜杠命令（如 /compact, /plan, /clear）
    if user_input.startswith("/"):
        await session.handle_slash_command(user_input, renderer)
        return

    session.append_user_message(user_input)

    for step in range(max_steps):
        # Step 2 & 3: 预算检查 + 缓存友好组装（静态前缀不动，动态 cwd/git 放尾部）
        if session.needs_compaction():
            await session.compact_preserving_constraints()
        payload = session.build_cache_aligned_payload()

        # Step 4: 流式推理并实时增量渲染思考/正文，收集 tool_calls
        assistant_msg = await llm_client.stream_chat(
            payload,
            on_thinking_delta=renderer.render_thinking,
            on_text_delta=renderer.render_markdown_delta,
        )
        session.append_assistant_message(assistant_msg)

        # Step 5: 若无工具调用，任务收敛
        if not assistant_msg.tool_calls:
            session.persist_snapshot()
            renderer.finish_turn(usage=assistant_msg.usage)
            return

        # Step 6: 读写分组调度（只读并发 + 写工具串行 + Pre-tool 权限门控 + 输出截断）
        results = await tool_gateway.execute_batch_with_guard(
            assistant_msg.tool_calls,
            ask_user_approval=renderer.prompt_approval,
        )
        for tc_id, obs_text in results:
            session.append_tool_result(tc_id, obs_text)

        if session.detect_loop_or_budget_exceeded():
            renderer.render_warning("已触发循环或预算保护，停止自动执行并保留当前现场。")
            session.persist_snapshot()
            return
```

---

### 七、易混淆点

1. **误区：面试中被问到“某闭源 Coding Agent 泄漏源码”时，把网上道听途说的未证实细节当成官方架构背诵。**
   - **纠正**：切忌装懂瞎编！高情商且专业的答法是：**基于官方公开文档、开源参考实现（如 Codex CLI 等）及自身动手做 Coding Agent Harness 的一手实践**来拆解核心共性机制（Agentic Search、缓存对齐前缀、读写并发屏障、子代理隔离、压缩防丢约束、权限沙箱），坦诚标明哪些是公开行为、哪些是工程参考模式，面试官反而更认可你的技术严谨性。
2. **误区：用 AI 编程越快越好，代码全让模型写、自己不看直接提交。**
   - **纠正**：大厂面试官考“AI Coding 实战技巧”最看重**工程底线**：AI 极大加速了实现与探索，但**架构边界、安全风险、并发一致性、可维护性和最终线上稳定性永远由工程师本人兜底**。

---

### 八、高频连续追问

1. **追问**：*“如果让你给学弟学妹分享 3 个最实用的 AI 编程实战技巧，你会讲哪 3 条？”*
   - **思路**：① **先对齐 Plan/Spec 再写代码**——先让模型读清楚相关文件列出改动计划和边界条件，确认无误再动刀，杜绝一上来乱改十几个文件；② **给 AI 闭环验证工具而不是当人肉复制粘贴器**——把编译、Lint、定向单元测试直接交给它跑，让它根据真实报错自我迭代直到绿灯；③ **勤控上下文卫生（及时开新会话 / 压缩 / 小步提交）**——一个任务完成后立刻 `git diff` 逐行审查并提交，开启下一个无关任务前清理旧上下文，避免历史噪声拖垮模型精度。
2. **追问**：*“Cursor 做了代码库向量索引，为什么 Claude Code 更偏向直接用 `grep/glob` 做 Agentic Search？两者怎么取舍？”*
   - **思路**：向量索引适合“开发者连关键词和模块名都不知道、想用自然语言找大仓库业务入口”的场景，但存在索引同步延迟、代码频繁重构后召回旧切片、以及隐私上传顾虑；而 `grep/glob` + 文件读取属于实时精确检索，零索引延迟、天然贴合符号/调用链精准定位，随着长上下文和模型多步规划变强，**小到中型仓库直接 Agentic Search 更精准轻便，超大型千万行多仓场景可用轻量语义/符号索引做第一跳粗定位、再由 Agentic Search 精读确认**。
