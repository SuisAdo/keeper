---
id: G-TOL-02
tier1: general
project_id: null
module: 06-tool-calling
subtopic: Skill 机制、与 Tool/MCP/RAG 对比及渐进式披露落地
qtype: 技术对比题
difficulty: 深入
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-001
  company: 腾讯
  role: Agent开发
  round: 一面
  original_phrasing: "你怎么理解 Skill？为什么会出现 Skill？它主要解决什么场景？如果接入你的编程助手，要怎么装载？"
- note_id: XHS-002
  company: 美团
  role: Agent开发
  round: 一面
  original_phrasing: "项目里封装了CLI工具，介绍下CLI的实际开发内容？"
- note_id: XHS-006
  company: 字节跳动
  role: Agent开发
  round: 一面
  original_phrasing: "如何记录自动研究过程中的实验，并比较两个 Skill 的效果？"
- note_id: XHS-008
  company: 腾讯
  role: Agent开发
  round: 一面
  original_phrasing: "Skill 被折叠或移出上下文后，对缓存复用有什么影响？是否比较过保留与移除正文的实际成本？"
- note_id: XHS-012
  company: 阿里云
  role: Agent开发
  round: 一面
  original_phrasing: "你做的 skill 管理工具与 skill hub 有什么关系？是否支持多人编写和协作？"
- note_id: XHS-016
  company: 百度
  role: Agent开发
  round: 一面
  original_phrasing: "Skill 了解吗"
- note_id: XHS-017
  company: 百度
  role: Agent Harness
  round: 一面/二面/三面
  original_phrasing: "Skill 提到的渐进式披露，你是怎么理解的？解决了什么问题？"
- note_id: XHS-019
  company: 蚂蚁集团
  role: 智能体与大模型应用工程
  round: 一面/二面
  original_phrasing: "有没有 skill 的可观测性设计"
- note_id: XHS-020
  company: 蚂蚁集团
  role: AI Agent实习生
  round: 二面
  original_phrasing: "合同审阅 Skill 具体怎么组织？各步骤的输入输出怎么传递？"
- note_id: XHS-021
  company: 字节跳动
  role: AI Agent后端
  round: 一面/二面/三面汇总
  original_phrasing: "MCP、RAG、Skill 工具三者概念与落地区别；项目选用 LangGraph 而非原生 Agent 框架的理由。"
- note_id: XHS-026
  company: 拼多多
  role: AI Agent研发
  round: 一面
  original_phrasing: "产出的 workflow 的架构，给谁用，怎么用，指标计算每次都是 LLM 做吗？skill 是怎么写的"
- note_id: XHS-030
  company: 小米
  role: Java后端（含AI应用工程）
  round: 一面
  original_phrasing: "Agent：Skill 与 Tool、多智能体路由、模型误判兜底"
- note_id: XHS-041
  company: 理想汽车
  role: Agent开发
  round: 一面
  original_phrasing: "动态 skill 注入是怎么做的；你提到的 grill-me 这个 skill 是如何实现的，是一个 md 文档吗，还是有复杂的工具调用等？有没有想过把这个 skill 独立出来开发一个 agent？"
- note_id: XHS-042
  company: 淘天（阿里）
  role: AI应用开发
  round: 一面
  original_phrasing: "Agent 中会有 Tool 和 Skill，这些能力是怎么管理和加载的？加载机制有什么区别？Tool Schema 是什么样的？"
chains:
- chain-tool-mcp-skill
keeper_status: 已实现
keeper_refs:
- path: keeper/agent/tools/skill.py
  note: SkillReadTool 按需读取完整 Skill 指南
- path: keeper/context_engine/segments/skills.py
  note: L1 轻量 Skill 目录索引注入静态前缀
- path: keeper/context_engine/segments/active_skills.py
  note: L2 激活态 Skill 正文注入段
- path: keeper/memory_engine/skill_local/registry.py
  note: 本地 Skill 注册、校验与热更新监控
tags:
- Skill机制
- 渐进式披露
- Skill vs Tool vs MCP vs RAG
- 缓存保护
- 可观测性
title: "Skill 机制到底是什么？Skill、Tool/Function Calling、MCP、RAG 的本质区别，以及渐进式披露（Progressive Disclosure）与动态触发如何落地？"
oral_script: |-
  如果用最通俗的工程类比把这四个高频概念一次说透：
  - **Tool / Function Calling** 是**单个原子工具（手脚动作）**，比如“查订单”“跑 bash”“读文件”；
  - **MCP（Model Context Protocol）** 是**连接外部工具与数据源的标准化 USB-C 接口协议**，解决 N 个 Agent 对接 M 个外部系统的适配爆炸；
  - **RAG** 是**外部只读知识检索库**，解决“从海量文档里捞出相关背景事实”；
  - **Skill** 则是**可复用、可按需装载的“领域工作手册 / SOP 能力包”（程序性知识）**——它通常以标准目录组织（`SKILL.md` 声明元数据与分步作业指南 + 可选的辅助脚本、校验模板和参考文档），教通用 Agent **在特定领域任务里如何组合现有 Tool/MCP/CLI，一步步高质量交付**。

  为什么 2025-2026 年 Claude Code、Codex 和大厂 Agent 都在推 Skill？因为如果把公司几十个业务 SOP（发版规范、合同审阅、前端单测、故障排查）全写进 System Prompt，Prompt 立刻膨胀到几万字、注意力严重稀释、且不同任务间规则互相打架；而如果每个 SOP 都单独起一个专用 SubAgent，开发运维成本又太高。**Skill 通过“渐进式披露（Progressive Disclosure）”完美解决这个矛盾**：
  - **Level 1（元数据索引层，常驻静态前缀）**：启动时只把所有可用 Skill 的 `name + 一句话触发条件 description` 拼成极短目录（每个几十 Token），锁死在静态前缀保 Prompt Cache；
  - **Level 2（核心作业指南 `SKILL.md`，按需触发加载）**：只有当用户显式 `/skill` 或模型判断当前任务命中某 Skill 触发条件时，才调用 `read_skill`（像 Keeper 的 `SkillReadTool`）拉取完整步骤指南进入上下文；
  - **Level 3（附带脚本与深层参考资料，按需再读）**：只有执行到具体子步骤时，才进一步读 `references/` 或直接跑打包好的确定性脚本（把复杂指标计算交给脚本而非 LLM 盲算）。

  最后补充一个腾讯面试官极爱追问的**缓存细节**：动态加载的 Skill 正文**不要插入到静态 System Prompt 中间**，否则会打穿前缀缓存；更好的做法是作为工具返回消息追加在对话尾部，或者挂在缓存断点之后的独立激活区；同时不要频繁反复“加载 → 立刻折叠移除 → 下轮又加载”，因为**移除已缓存的旧消息本身就会让该位置之后的 KV Cache 全部失效**，往往比留到自然压缩点更贵。
---

### 一、考察点

1. **四大概念精准切割**：能否用一句话讲清 **Skill、Tool/FC、MCP、RAG** 的本质边界与协作关系，不把 Skill 误说成“换个名字的 Prompt 模板”或“另一种 MCP”。
2. **渐进式披露（Progressive Disclosure）深度理解**：能否讲清 L1 目录 → L2 正文 → L3 附带脚本/参考文档的三层懒加载机制，以及它为何同时解决了 **Token 爆炸、规则串扰、缓存保护** 三个问题。
3. **生产治理与深水追问**：能否回答腾讯/蚂蚁/理想汽车的进阶追问——Skill 折叠移出对 KV Cache 的影响、何时用 Skill 何时独立成 SubAgent、以及 Skill Hub 版本协作与可观测评测。

---

### 二、核心概念与设计动机

一个具备基础文件读写、Shell、网络请求能力的通用 Agent（如 Coding Agent），能力上限往往不是受限于“少一个原子工具”，而是受限于**缺乏领域专家的作业方法论（Procedural Knowledge）**：
- 比如“代码发版”需要：先查 CHANGELOG → 校验版本号规范 → 跑全量单测 → 生成标准化 PR 描述 → 禁止直接 push main；
- 比如“法务合同审阅”需要：按 7 大风险维度逐条比对法务条款模板 → 提取原文引用行号 → 输出固定风险等级表。

如果用传统做法会有两个极端痛点：
1. **全塞 System Prompt**：接入 30 个业务 SOP 后，静态 Prompt 暴涨到 60,000 Token，日常简单提问也要背着全公司手册跑，既烧钱又触发 Context Rot；
2. **每个 SOP 写死一套独立 Workflow/Agent**：开发周期长、工具和上下文难以复用、运维几十套 Agent 编排代码成本失控。

**Skill 机制的本质就是“程序性知识的模块化封装 + 懒加载运行时”**：用纯声明式 Markdown 指令 + 可选确定性脚本组成轻量化能力包，让**同一个通用 Agent 通过热插拔 Skill 瞬间变身领域专家**。

---

### 三、底层实现原理

Skill 的 **三层渐进式披露（Progressive Disclosure）+ 动态触发 + 缓存友好装载** 流程如下：

```mermaid
flowchart TB
    subgraph Hub["Skill 仓库 / 本地池 (Git / Skill Hub)"]
        Dir["my-skill/\n├── SKILL.md (YAML frontmatter + 步骤指南)\n├── scripts/ (确定性校验/计算脚本)\n└── references/ (长参考文档/模板)"]
    end

    subgraph L1["Level 1: 轻量索引常驻 (约 30-50 Token/Skill)"]
        Cat["静态前缀末尾注入 Skill Catalog\n(仅含 name + trigger description, 跨轮锁死保缓存)"]
    end

    subgraph Trigger["动态触发路由 (双路径)"]
        T1["显式触发: 用户输入 /skill-name (确定性 0 误判)"]
        T2["隐式语义触发: 模型看 L1 目录自主调用 read_skill(name)"]
        T3["规则/向量前置建议: 轻量匹配器提示候选 Skill"]
    end

    subgraph L2["Level 2: 正文按需装载 (追加到对话尾/独立激活区)"]
        Body["加载 SKILL.md 核心 SOP 步骤与输出契约\n(不改前面静态前缀 -> 保住 Breakpoint 1/2 缓存)"]
    end

    subgraph L3["Level 3: 深度按需执行"]
        Sub["需要时才读 references/ 或运行 scripts/ 确定性计算"]
    end

    Hub -- "启动/热重载扫描 frontmatter" --> L1
    L1 --> Trigger
    T1 & T2 & T3 --> L2
    L2 --> L3
```

**四个关键工程细节**：
1. **标准目录结构**：
   - `SKILL.md` 头部 YAML Frontmatter 只放 `name`、`version`、`description`（**触发条件写得越精确，误触发率越低**）和 `allowed_tools`；正文写清晰的执行步骤、输入输出格式和避坑清单；
   - `scripts/` 放确定性 Python/Shell/CLI 工具——回应拼多多追问：**指标计算、格式校验绝不交给 LLM 心算，而是由 Skill 引导模型调用打包脚本完成确定性计算**；
   - `references/` 放动辄几千行的规范/词典，仅在命中特定子分支时按需 `read_file`。
2. **Skill 折叠/移除与 KV Cache 的成本账（腾讯一面高频深挖）**：
   - **反直觉真相**：如果一个 2,000 Token 的 Skill 正文已经被追加进历史消息并进入服务端 KV Cache（1 折读取价），你在下一轮立刻把它从历史中间删除/折叠，会导致**该位置之后的所有历史 KV Cache 全部失效并重新按全价 Prefill**！
   - **正确策略**：在未达到整体上下文压缩水位前，**保留已加载 Skill 正文直到本任务完成或随批处理压缩统一归档**（单轮 1 折缓存读取 2,000 Token 仅相当于 200 全价 Token，远低于打穿后续 20,000 Token 缓存的代价）；如果是完全独立且极重的一次性 Skill，则直接放进独立 **SubAgent** 跑完只回结论，彻底不污染主会话缓存。
3. **何时写成 Skill，何时独立开发成 SubAgent（理想汽车追问）**：
   - **优先用 Skill**：复用主 Agent 的完整对话上下文和现有工具、步骤在 3~10 步内、需要和用户交互（如 `grill-me` 需求澄清、代码规范审查）；
   - **独立成 SubAgent**：需要**隔离脏探索上下文**（如深搜 50 个文件）、需要**完全不同的权限隔离/沙箱或专用模型**、或需要与主任务**并行异步执行**。
4. **Skill 可观测性与 A/B 对比（字节/蚂蚁追问）**：
   - 埋点四大指标：`trigger_precision / trigger_recall`（该触发时触发了没、不该触发时有没有误触发）、`skill_completion_rate`（遵循 SOP 步骤完成率）、`script_error_rate`、`net_token_and_latency_delta`；
   - 比较两个 Skill 版本（`v1` vs `v2`）时，固定同一 Benchmark 题集、同一底层模型与评测脚本，跑多轮对照统计通过率、步骤偏差率与总成本。

---

### 四、具体业务实例推演

以 **蚂蚁一面真题：“合同审阅 Skill 如何组织、各步骤输入输出怎么传递？”** 为例：

- **目录组织**：
  ```text
  skills/contract-review/
  ├── SKILL.md                  # 4步审阅SOP、风险分级定义、强制引用原文规范
  ├── scripts/extract_clauses.py # 确定性切分合同条款编号并生成行号索引
  └── references/
      ├── nda_checklist.md      # 保密协议专项检查表（L3 按需读）
      └── saas_checklist.md     # SaaS 采购合同专项检查表（L3 按需读）
  ```
- **运行期渐进披露与步骤数据传递**：
  1. **L1 命中**：用户上传《云服务采购合同.pdf》说“帮我审一下风险”。主 Agent 看到 L1 目录里 `contract-review` 的描述，调用 `read_skill("contract-review")` 载入 L2 `SKILL.md`；
  2. **Step 1（确定性抽取）**：按指南调用 `scripts/extract_clauses.py` 解析合同，落盘结构化中间产物 `work/clauses.json`（含 `clause_id / page / line / text`），**步骤间大体积数据通过文件/工件 URI 传递而非全塞进对话**；
  3. **Step 2（L3 按需读参考表）**：识别合同类型为 SaaS 采购，仅读取 `references/saas_checklist.md`（完全不加载无关的 NDA 检查表，省掉 70% Token）；
  4. **Step 3（逐项核验）**：对照检查表核查付款违约金、数据归属、不可抗力条款，输出带精确 `clause_id` 原文引用的 `work/risk_report.json`；
  5. **Step 4（确定性校验与交付）**：跑 Schema 校验脚本确认每条高风险项都有真实存在的原文行号引用，通过后渲染给用户审阅。

> **Keeper 工程对照**：Keeper 完整落地了本地 Skill 渐进披露体系——`keeper/memory_engine/skill_local/registry.py` 扫描与热重载 Skill 元数据，`keeper/context_engine/segments/skills.py` 将轻量目录注入前缀，`keeper/agent/tools/skill.py`（`SkillReadTool`）按需拉取正文，`keeper/context_engine/segments/active_skills.py` 管理激活态注入；且对比评测证明 Skill 渐进披露正收益显著，因此**默认保持开启**（与默认关闭的海量工具搜索形成鲜明对照）。

---

### 五、方案对比与设计取舍

| 维度 | Tool / Function Calling | MCP（Model Context Protocol） | RAG（检索增强生成） | Skill（领域能力包） |
| :--- | :--- | :--- | :--- | :--- |
| **一句话本质** | 单个原子执行动作 | 连接工具与数据源的标准通信协议 | 非结构化知识片段按需检索 | 可热插拔的领域 SOP 与脚本能力包 |
| **知识/能力类型** | 原子执行能力（Hand） | 标准化连接层（USB-C 接口） | 陈述性事实知识（Know-What） | 程序性方法知识（Know-How） |
| **装载与触发方式** | 请求参数传入固定 Schema | Client-Server 握手发现工具/资源 | Query 向量/BM25 召回 Top-K | **三层渐进式披露**（L1 目录 → L2 正文 → L3 脚本/参考） |
| **是否含确定性代码** | 是（单次函数执行） | 是（Server 端执行） | 否（纯只读文本片段） | **混合**（自然语言 SOP + 可选本地确定性脚本） |
| **协作关系** | 被 Skill 编排调用 | 为 Agent 标准化供给 Tool 与 Resource | 作为一个检索 Tool 被 Skill 或主循环调用 | **顶层胶水**：编排 Tool / MCP / RAG / CLI 完成端到端专业任务 |

---

### 六、工程实现

下面用 Java 实现一个 **轻量 Skill 注册中心与 L1/L2 渐进披露装载器**（含版本与可观测埋点）：

```java
public class SkillRegistry {
    public record SkillMeta(String name, String version, String triggerDesc, Path rootDir, Set<String> allowedTools) {}

    private final Map<String, SkillMeta> catalog = new ConcurrentHashMap<>();

    // 1. L1：构造极简静态目录（锁死排序，保证跨轮次字节级稳定，不打穿 Prompt Cache）
    public String renderL1CatalogPrompt() {
        return catalog.values().stream()
            .sorted(Comparator.comparing(SkillMeta::name))
            .map(m -> "- `" + m.name() + "`: " + m.triggerDesc())
            .collect(Collectors.joining("\n",
                "## Available Skills (Call `read_skill` ONLY when task matches)\n", ""));
    }

    // 2. L2：动态按需读取 SKILL.md（作为普通 tool_result 追加在对话尾，绝不篡改静态前缀）
    public ToolObservation loadSkillL2(RunContext ctx, String skillName) {
        SkillMeta meta = catalog.get(skillName);
        if (meta == null) {
            return ToolObservation.fail(ctx.currentCallId(), "未知 Skill: " + skillName);
        }
        // 权限检查：当前会话必须拥有该 Skill 所需的工具白名单子集
        if (!ctx.permissionScope().containsAll(meta.allowedTools())) {
            return ToolObservation.fail(ctx.currentCallId(), "当前会话权限不足，无法激活 Skill: " + skillName);
        }
        String body = Files.readString(meta.rootDir().resolve("SKILL.md"), StandardCharsets.UTF_8);
        // 埋点可观测：记录触发方式、版本与 Token 增量，支撑 Skill Hub 评测与 A/B 对比
        metrics.recordSkillLoaded(ctx.traceId(), meta.name(), meta.version(), TokenEstimator.count(body));
        return ToolObservation.success(ctx.currentCallId(),
            "[Skill Activated: " + meta.name() + "@" + meta.version() + "]\n" + body);
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：认为“Skill 就是一个写得比较长的 System Prompt”**
   - **纠偏**：Skill 的核心价值在于 **按需渐进加载（避免无关规则常驻污染）+ 目录化打包（SOP + 确定性脚本 + 分层参考文档）+ 跨项目/团队复用治理（Skill Hub 版本化与灰度评测）**。
2. **避坑二：把 L1 `description` 写得太宽泛导致高频误触发**
   - **现象**：描述写成“用于处理各种代码和文档任务”，结果用户随便问句“你好”模型都要先调 `read_skill` 浪费一轮延迟。
   - **正确做法**：描述写清 **正例触发条件 + 负例排除条件**（类似 Tool Description 的边界声明），并对误触发率做离线回归测试。
3. **避坑三：Skill 内部步骤之间把几十 KB 中间数据全塞在对话里传递**
   - **正确做法**：中间大产物落工作目录文件或对象存储（`artifact_uri`），对话里只传路径与摘要，避免上下文迅速爆炸。

---

### 八、连续追问与延伸

1. **追问 1**：MCP 协议的底层架构（Host/Client/Server、传输层 stdio vs Streamable HTTP）是什么？为什么很多工程场景下 CLI 比 MCP 更轻更好用？（→ 详见 `G-MCP-01`）
2. **追问 2**：如果工具本身（而不是 Skill）涨到几百上千个，类似渐进式披露的 `Tool Search` 怎么落地？为什么实测在中小工具规模下反而要默认关闭？（→ 详见 `K-17`）
3. **追问 3**：如何设计一个支持多人编写、版本发布、权限审计、本地 Runtime 装载与自进化的企业级内部 Skill Hub 平台？（→ 详见 `SD-05`）
