---
id: G-ENG-01
legacy_qid: null
title: 团队级 AI Coding 工程化如何落地？（Spec/SDD/TDD、防 AI 制造屎山代码与规则漂移、AI Code Review 可靠性）
tier1: general
project_id: null
module: 15-frameworks-products
subtopic: AI Coding 团队工程化与质量治理
qtype: 工程实践题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-044
  company: 腾讯（WXG）
  role: 日常实习
  round: 二面
  original_phrasing: AI 生成的代码怎么 Review？如何发现需求遗漏或实现错误？
- note_id: XHS-078
  company: 蚂蚁国际
  role: agent开发
  round: 一面
  original_phrasing: SDD/TDD了解吗
chains: []
keeper_status: 综合
keeper_refs:
- path: keeper/orchestrator/worker/worktree_isolation.py
  symbol: TicketWorktreeManager.verify_in_clean_worktree
  note: 独立干净基线 Worktree 验收阻断自验收假阳性
quanjie_ref: 第三部分【简历第 4 条】
tags:
- AI Coding
- Spec Coding
- SDD/TDD
- Code Review
- 技术债治理
oral_script: >-
  个人玩 Vibe Coding 靠手感没问题，但团队大规模用 AI 写代码很快会撞三个坑：一是跨人跨仓标准不一；二是只靠 CLAUDE.md 里写三四十条软规则，过几个月上下文稀释后 AI 照样制造大量重复代码和“屎山”；三是单测全绿或 AI 自己说“MR 看完了没问题”根本不代表真的没漏洞。
  工程化落地的核心解法是把“软提示”变成“硬管线”：研发前置走 Spec 驱动（SDD）先对齐接口契约、边界条件与验收测试（TDD）；执行期用统一共享的规则库、Skill 与代码模板；交付期强制走确定性静态门禁（Lint/类型检查/复杂度/重复度/SAST 安全扫描）加独立干净环境的测试验收（不能让改码的 Agent 自己写完自己判通过）；人工 Review 则把注意力集中到架构边界、并发/幂等/权限漏洞、以及需求语义遗漏这三件 AI 最容易翻车的事上。
---

### 一、考察点

1. **从个人玩具到团队工程的思维跃迁**：能否把 AI Coding 嵌入标准 SDLC（规范 → 开发 → 测试 → 审查 → 监控）。
2. **对抗假阳性与“屎山”退化**：如何发现“单测全绿但实际逻辑错”“AI 审查回复没问题却漏了越权漏洞”。

---

### 二、AI Coding 工程化交付硬管线

```mermaid
flowchart LR
    S["1. Spec / SDD\n接口契约 · 边界 · 验收标准"] --> T["2. TDD 红灯测试\n先写不可篡改验收用例"]
    T --> C["3. Agent 隔离实现\nWorktree + 共享规范/Skill"]
    C --> G["4. 确定性硬门禁\nLint / 类型 / 重复度 / SAST"]
    G --> V["5. 独立干净环境验收\n防删断言 · 防脏依赖假绿"]
    V --> R["6. 分层审查\nAI 预检 + 人工聚焦架构/安全/业务语义"]
```

---

### 三、常见 AI Coding 工程问题与硬解法

| 工程风险 | 为什么光写 `CLAUDE.md` 不行 | 确定性根治方案 |
| :--- | :--- | :--- |
| **规则漂移（30-40 条规则被无视）** | 提示词是软建议，上下文长了注意力稀释 | 把可机械判断的规则下沉为 **ESLint/Ruff/ArchUnit/CI 脚本** |
| **制造重复代码 / 屎山** | Agent 倾向局部补丁，缺乏全局架构视角 | CI 卡圈复杂度、文件行数与重复度阈值；拆小任务 + 先出设计再改码 |
| **单测全绿但 Bug 没修** | AI 可能改弱断言或只测自己写错的假设 | **TDD 前置冻结验收测试** + 独立干净基线 Worktree 重跑（参考 Keeper） |
| **AI Review 回复“没问题”** | 无锚点通读容易产生确认偏差与遗漏 | 强制结构化 Checklist（越权/空指针/并发竞态/SQL注入/需求对照逐项打勾引用行号）+ 关键改动人工复核 |
| **跨多仓/多服务需求** | 单仓 Agent 看不到上下游契约 | 先冻结 OpenAPI/Proto 契约，按仓拆子任务并行改，最后联调契约测试 |

---

### 四、Spec Coding / SDD / TDD vs Vibe Coding

- **Vibe Coding**：对话式快速出原型，强依赖人工即时目测，适合一次性脚本与 UI Demo，不适合核心生产系统。
- **Spec Coding / SDD（规范驱动开发）**：先产出可审查的 Spec 文档（目标、非目标、数据契约、异常边界、验收矩阵），人与 AI 对齐后再放行编码。
- **TDD（测试驱动开发）结合 AI**：先把验收测试写出来并锁定，再让 Agent 在受限沙箱里反复迭代直到独立测试全绿，彻底把“完成标准”从模型主观汇报变成客观证据。

---

### 五、高频追问与延伸

1. **追问**：*“AI 每天提几十个 MR，人工看不过来，人到底重点 Review 什么？”*
   - **应对**：语法风格、空值判空、简单重复逻辑交给 CI 和静态扫描；人集中看 **4 件事**：① 是否真正满足需求与边界条件；② 架构归属与可维护性（有没有破坏模块边界）；③ 安全、权限、并发、数据一致性与回滚方案；④ 核心测试断言是否真实有效、有没有被改弱。
