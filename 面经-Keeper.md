# 面经-Keeper（真实大厂面经驱动 · Agent 面试知识库）

> **交互式四入口网页版**：直接双击打开 [面经-Keeper.html](面经-Keeper.html)（零后端服务、`file://` 离线即用，支持**知识模块 / 个人项目专项 / 场景设计 / 真实面经原卷 / 高频排行与追问链**、盲测遮罩、掌握打卡与全文检索），与 [导学-Keeper.md](导学-Keeper.md)、[全解-Keeper.md](全解-Keeper.md) 配套使用。
> Java 后端项目专项（仅场景题设计与故障排查）见独立文档：`面经-BlindTalk.md` / `面经-BlindTalk.html`。

## 一、知识库实时统计总览

| 统计维度 | 数值 | 说明 |
| :--- | :---: | :--- |
| 实际阅读小红书笔记数 | **98** | 去重后有效独立面经 **98** 篇（剔除转载 0 篇） |
| 覆盖企业 / 岗位数 | **42 家 / 44 类** | 以实际采集为准，未知公司不虚构 |
| 提取原始 Agent 面试题 | **894** | 非 Agent 算法题另行关联 371 道 |
| 语义去重后核心题库 | **75** | 单一事实源，支持四入口共享 |
| 面试连续追问链 | **9 条** | 明确区分真实追问与扩展追问 |

## 二、高频真题排行（按独立面经样本统计）

| 排名 | 题号 | 核心问题 | 来源类型 | 独立面经数 | 涉及公司 | 模块导出 |
| :---: | :---: | :--- | :---: | :---: | :--- | :--- |
| 1 | `G-EVL-01` | 如何从零构建公平的 Agent Benchmark 与黄金集？如何用 LLM-as-a-Judge + Rubric 评估非确定性输出与幻觉，并解决同源模型盲点与评分标准漂移？ | `真实面经归纳题` | **37** | 京东、华为、字节跳动、字节跳动（剪映）、字节跳动（抖音）、小米、快手、拼多多、携程、月之暗面（Kimi）、滴滴、百度、网易互娱、美团、联想、腾讯、腾讯元宝、腾讯（IEG）、腾讯（WXG）、蚂蚁集团、通义千问（阿里）、阶跃星辰、阿里巴巴（淘天） | [13. Agent 评测与可观测性](interview-kb/exports/13-eval-observability.md) |
| 2 | `G-TOL-02` | Skill 机制到底是什么？Skill、Tool/Function Calling、MCP、RAG 的本质区别，以及渐进式披露（Progressive Disclosure）与动态触发如何落地？ | `真实面经归纳题` | **31** | 字节跳动、字节跳动（抖音开发）、字节跳动（抖音）、小米、小米（miclaw）、小红书、快手、拼多多、智谱、淘天（阿里）、理想汽车、百度、科大讯飞、网易、美团、腾讯、腾讯（IEG）、蚂蚁国际、蚂蚁集团、通义千问（阿里）、阿里云 | [06. Tool Calling 工具调用](interview-kb/exports/06-tool-calling.md) |
| 3 | `G-RAG-01` | RAG 的离线入库与在线问答全链路如何拆解？面对 PDF 表格、无标题 Markdown、层级合同等不同文档，Chunk 切分与 Overlap 怎么选？ | `真实面经归纳题` | **30** | MiniMax、字节跳动、字节跳动（剪映 CapCut）、小米、小红书、快手、拼多多、携程、淘天（阿里）、百度、科大讯飞、网易互娱、美团、腾讯（IEG）、腾讯（WXG）、蚂蚁集团、阿里云、阿里巴巴（淘天） | [08. RAG 与知识检索](interview-kb/exports/08-rag.md) |
| 4 | `G-MAG-01` | 单 Agent 什么时候该拆成 Multi-Agent？常见协作模式（Supervisor / Router-Worker / SubAgent）与职责划分原则是什么？盲目拆分有哪些风险？ | `真实面经归纳题` | **28** | 华为（2012实验室）、字节跳动、字节跳动（剪映）、字节跳动（抖音开发）、小红书、希音、得物、快手、携程、淘天（阿里）、百度、美团、蚂蚁国际、蚂蚁集团、通义千问（阿里）、阿里云、阿里巴巴 | [09. Multi-Agent 与 SubAgent](interview-kb/exports/09-multi-agent.md) |
| 5 | `G-FRM-01` | LangChain、LangGraph、Spring AI Alibaba Graph 与自研编排如何选型？什么场景不该直接用 Dify 类低代码 Workflow 平台？ | `真实面经归纳题` | **27** | 字节跳动、小米、小红书、希音、快手、拼多多、携程、滴滴、理想汽车、百度、美团、腾讯、腾讯（IEG）、通义千问（阿里）、长鑫存储 | [15. Agent 框架与主流产品设计](interview-kb/exports/15-frameworks-products.md) |
| 6 | `G-MEM-01` | 短期、中期/工作记忆与长期记忆如何划分？跨会话长期记忆的提取、准入筛选、表结构存储与检索重排如何设计？ | `真实面经归纳题` | **26** | 字节跳动、字节跳动（抖音）、小红书、快手、拼多多、携程、月之暗面（Kimi）、百度、科大讯飞、网易互娱、美团、腾讯（IEG）、蚂蚁集团、阿里云、阿里巴巴、阿里巴巴（淘天） | [05. Memory 记忆系统](interview-kb/exports/05-memory.md) |
| 7 | `G-TOL-01` | Function Calling 的 JSON Schema 设计有哪些坑？如何提升参数生成准确率、区分错误码消费方并防止工具失败重试雪崩？ | `真实面经归纳题` | **26** | 京东、华为（2012实验室）、字节跳动、字节跳动（抖音开发）、字节跳动（抖音）、小米、小红书、快手、月之暗面（Kimi）、百度、美团、联想、蚂蚁国际、蚂蚁集团、通义千问（阿里） | [06. Tool Calling 工具调用](interview-kb/exports/06-tool-calling.md) |
| 8 | `K-01` | 先简单介绍一下 Keeper 这个项目，它和你平时用的本地 Coding Agent（比如 Claude Code）有什么区别？ | `真实面经归纳题` | **24** | 华为（2012实验室）、字节跳动、字节跳动（剪映）、小米、小红书、智谱、月之暗面（Kimi）、滴滴、网易互娱、美团、腾讯、腾讯（IEG）、蚂蚁集团、通义千问（阿里）、阿里云、阿里巴巴 | [项目专项 · 项目介绍与整体架构](interview-kb/exports/proj-arch.md) |
| 9 | `G-FRM-02` | 主流 Coding Agent（Claude Code、Codex、Cursor）的核心架构差异是什么？从用户输入 Prompt 按下回车到屏幕输出全链路经历了哪些步骤？ | `真实面经归纳题` | **20** | 京东、字节跳动、小红书、希音、快手、智谱、月之暗面（Kimi）、滴滴、网易互娱、美团、联想、腾讯（IEG）、虾皮（Shopee）、蚂蚁集团、阿里云、阿里巴巴、高德（阿里） | [15. Agent 框架与主流产品设计](interview-kb/exports/15-frameworks-products.md) |
| 10 | `G-EVL-02` | Agent 全链路可观测性（Tracing）核心关注哪些指标？海量 JSONL 日志如何排查 Badcase，并建立“评测 → 归因 → 策略迭代”的数据闭环？ | `真实面经归纳题` | **19** | 小米（miclaw）、小红书、快手、携程、月之暗面（Kimi）、百度、网易互娱、美团、联想、腾讯、腾讯元宝、通义千问（阿里）、阿里云 | [13. Agent 评测与可观测性](interview-kb/exports/13-eval-observability.md) |
| 11 | `G-RAG-02` | 为什么需要 BM25 + 向量混合检索与 RRF 融合？Query Rewrite 改写偏移怎么办？Rerank 什么时候必须加、什么时候可以不加？ | `真实面经归纳题` | **18** | MiniMax、京东、字节跳动、字节跳动（剪映 CapCut）、字节跳动（抖音开发）、字节跳动（抖音）、快手、拼多多、理想汽车、百度、网易互娱、美团、蚂蚁集团、通义千问（阿里） | [08. RAG 与知识检索](interview-kb/exports/08-rag.md) |
| 12 | `G-PLN-01` | ReAct、Plan-and-Execute、Reflection 与确定性 Workflow 的原理、优缺点与业务选型边界是什么？ | `真实面经归纳题` | **18** | 字节跳动、字节跳动（抖音开发）、字节跳动（抖音）、小红书、携程、百度、美团、联想、阿里云 | [02. Agent 推理与任务规划](interview-kb/exports/02-reasoning-planning.md) |
| 13 | `G-MCP-01` | MCP 是什么？核心架构、Tools/Resources/Prompts、Streamable HTTP 传输与动态工具发现流程是什么？它和 Function Calling、传统 API、CLI 如何取舍？ | `真实面经归纳题` | **15** | 字节跳动、小米（miclaw）、小红书、快手、百度、联想、腾讯、腾讯（IEG）、虾皮（Shopee）、蚂蚁国际、通义千问（阿里）、阿里巴巴（淘天）、高德（阿里） | [07. MCP 与 Agent 通信协议](interview-kb/exports/07-mcp-a2a.md) |
| 14 | `G-SEC-01` | Agent 陷入死循环、路径反复或“每次换参数干同一件事”的语义循环如何检测与熔断？（附轨迹循环检测核心代码） | `真实面经归纳题` | **14** | 字节跳动（剪映）、字节跳动（抖音开发）、字节跳动（抖音）、小红书、快手、携程、月之暗面（Kimi）、百度、科大讯飞、美团、联想、蚂蚁集团、阿里巴巴（淘天） | [12. Agent 可靠性、安全与异常处理](interview-kb/exports/12-reliability-security.md) |
| 15 | `G-HRN-01` | 怎么理解 Agent Harness？它与模型能力、Agent Framework（如 LangGraph）的关系和区别是什么？ | `真实面经归纳题` | **14** | 华为、字节跳动、字节跳动（抖音）、得物、快手、智谱、理想汽车、百度、科大讯飞、腾讯、阶跃星辰、阿里云 | [03. Agent Harness 设计](interview-kb/exports/03-harness.md) |

## 三、知识库分模块导航（按模块阅读完整深度解析）

### 一级模块一：个人项目专项面经（Keeper 源码深挖）

- **[项目介绍与整体架构](interview-kb/exports/proj-arch.md)**（2 题）— 项目解决的核心痛点、端到端执行流、四层权限边界与主流 Coding Agent 差异
- **[核心机制与源码深挖](interview-kb/exports/proj-impl.md)**（4 题）— Agent Loop、只读 Router + 隔离 Worker、上下文组装与压缩、约束账本、双 Worktree 验收、Watchdog 熔断
- **[技术选型与方案对比](interview-kb/exports/proj-tradeoff.md)**（3 题）— 为什么自研编排而非套框架、为什么默认关长期记忆、为什么用 Agentic Search 而非向量 RAG、为什么默认关工具披露
- **[项目难点与工程实践](interview-kb/exports/proj-practice.md)**（2 题）— Prompt Cache 72.1% 降本、8 路只读并发提速 72.2%、SQLite WAL 崩溃 5/5 恢复、Eval 质量门控与 2.25ms Tracing
- **[项目缺陷与压力追问](interview-kb/exports/proj-pressure.md)**（3 题）— 开源底座复用边界、离线假模型对照口径、Worktree 非内核沙箱边界、并发/死循环/投毒/幻觉压力追问
- **[项目演进与系统设计](interview-kb/exports/proj-evolution.md)**（2 题）— 单机 SQLite 向多用户分布式演进、接入沙箱隔离、以及结合 BlindTalk 落地 Java + Agent 高并发生产平台

### 一级模块二：Agent 通用技术面经与场景设计

- **[01. Agent 基础与整体架构](interview-kb/exports/01-foundation.md)**（2 题）— Agent 定义与组成、Agent vs LLM 应用 / Workflow、Agent Loop 与感知-规划-执行-反馈闭环
- **[02. Agent 推理与任务规划](interview-kb/exports/02-reasoning-planning.md)**（3 题）— ReAct、Plan-and-Execute、Reflection、动态重规划、任务依赖管理与终止条件
- **[03. Agent Harness 设计](interview-kb/exports/03-harness.md)**（4 题）— Harness 确定性控制外壳、执行环境、状态与生命周期管理、Checkpoint 恢复、权限边界与 Coding Agent 架构
- **[04. Context Engineering 上下文工程](interview-kb/exports/04-context-engineering.md)**（3 题）— Context Window 预算分配、两阶段组装、滑动窗口/摘要/归档压缩、成对裁剪、长上下文退化与信息防丢失
- **[05. Memory 记忆系统](interview-kb/exports/05-memory.md)**（3 题）— 工作/情景/语义/程序性记忆、Context vs Memory、记忆提取/写入/存储/检索、冲突消解与遗忘机制
- **[06. Tool Calling 工具调用](interview-kb/exports/06-tool-calling.md)**（4 题）— Function Calling、JSON Schema、并发读写控制、海量工具动态披露、超长工具输出截断、失败重试与幂等
- **[07. MCP 与 Agent 通信协议](interview-kb/exports/07-mcp-a2a.md)**（2 题）— MCP Host/Client/Server、能力协商、Tools/Resources/Prompts、stdio/Streamable HTTP 传输、MCP vs FC/API、A2A 协议
- **[08. RAG 与知识检索](interview-kb/exports/08-rag.md)**（4 题）— 文档解析、Chunk 切分、Embedding、混合检索、Query Rewrite、Rerank、Agentic RAG 与代码场景选型
- **[09. Multi-Agent 与 SubAgent](interview-kb/exports/09-multi-agent.md)**（2 题）— 单 Agent vs 多 Agent、Supervisor/Router-Worker/SubAgent、职责划分、上下文隔离、通信协作与结果聚合
- **[10. Prompt Engineering 与模型调用](interview-kb/exports/10-prompt-llm.md)**（4 题）— System Prompt 指令层级、结构化输出、大小模型协同与路由、Prompt Cache 原理、幻觉成因与缓解
- **[11. Agent 性能优化与成本控制](interview-kb/exports/11-perf-cost.md)**（2 题）— Prompt Cache 命中率优化、Token 预算治理、TTFT 与端到端延迟、工具并行、大小模型分工与成本-成功率权衡
- **[12. Agent 可靠性、安全与异常处理](interview-kb/exports/12-reliability-security.md)**（3 题）— 死循环与重复执行治理、超时重试与幂等、任务断点恢复、Prompt Injection 防护、沙箱隔离与 Human-in-the-Loop
- **[13. Agent 评测与可观测性](interview-kb/exports/13-eval-observability.md)**（3 题）— 离线/在线 Eval、Benchmark、过程与结果评估、LLM-as-a-Judge、全链路 Trace、Bad Case 归因与质量门控
- **[14. Agent 后端工程化（Java / Python）](interview-kb/exports/14-java-agent-backend.md)**（5 题）— SSE/WebSocket 流式输出、异步调度与协程/线程池、多渠道会话隔离、状态机持久化、Redis/MQ 与高可用扩展
- **[15. Agent 框架与主流产品设计](interview-kb/exports/15-frameworks-products.md)**（4 题）— LangGraph、Spring AI / Spring AI Alibaba、Dify、Claude Code、Codex、Cursor 架构思想与工程取舍
- **[16. Agent 场景设计题（独立重点模块）](interview-kb/exports/16-scenario-design.md)**（11 题）— Coding Agent、长任务恢复、长期记忆系统、海量工具路由、多 Agent 协作平台、高并发低成本 Agent 服务系统设计

## 四、已收录真实面经原卷台账

| 编号 | 公司 | 岗位 | 轮次 | 招聘类型 | 发布日期 | Agent 题数 | 原始来源 |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `SEED-001` | 小红书 | Agent 与全栈方向 | 二面 | 未知 | 未知 | 17 | [查看原帖](https://www.xiaohongshu.com/explore/6acc6af1000000000202b70d) |
| `XHS-001` | 腾讯 | Agent开发 | 一面 | 实习 | 2026-10-04 | 12 | [查看原帖](https://www.xiaohongshu.com/explore/6ac1c263000000000a020b3d) |
| `XHS-002` | 美团 | Agent开发 | 一面 | 校招 | 2026-10-16 | 21 | [查看原帖](https://www.xiaohongshu.com/explore/6acc4c530000000015011b68) |
| `XHS-003` | 小红书 | Agent开发 | 二面 | 实习 | 2026-08-25 | 19 | [查看原帖](https://www.xiaohongshu.com/explore/6a8d2cc40000000017008bdd) |
| `XHS-004` | 网易互娱 | Agent开发 | 未知 | 未知 | 2026-10-12 | 23 | [查看原帖](https://www.xiaohongshu.com/explore/6accaec100000000020130e4) |
| `XHS-005` | 字节跳动 | Agent开发 | 二面 | 实习 | 2026-09-17 | 13 | [查看原帖](https://www.xiaohongshu.com/explore/6aac0d7200000000270141c9) |
| `XHS-006` | 字节跳动 | Agent开发 | 一面 | 未知 | 2026-11-20 | 17 | [查看原帖](https://www.xiaohongshu.com/explore/6b005a39000000002a02c5b7) |
| `XHS-007` | 阿里巴巴 | AI应用开发 | 二面 | 实习 | 2026-10-27 | 12 | [查看原帖](https://www.xiaohongshu.com/explore/6ae00a2f000000001803addc) |
| `XHS-008` | 腾讯 | Agent开发 | 一面 | 未知 | 2026-11-06 | 10 | [查看原帖](https://www.xiaohongshu.com/explore/6aede1ac00000000220398ab) |
| `XHS-009` | 美团 | Agent开发 | 一面 | 实习 | 2026-09-11 | 14 | [查看原帖](https://www.xiaohongshu.com/explore/6aa3f385000000000b00032b) |
| `XHS-010` | 美团 | Agent开发 | 一面/二面/三面 | 校招 | 2026-09-21 | 10 | [查看原帖](https://www.xiaohongshu.com/explore/6ab00cc7000000002a00505f) |
| `XHS-011` | 美团 | AI全栈工程师 | 未知 | 校招 | 2026-12-11 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6b1b86b0000000000e001df4) |
| `XHS-012` | 阿里云 | Agent开发 | 一面 | 校招 | 2026-12-16 | 28 | [查看原帖](https://www.xiaohongshu.com/explore/6b21037f00000000040193b5) |
| `XHS-013` | 快手 | AI应用开发 | 一面 | 未知 | 2026-08-21 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6a87c4b700000000080156f8) |
| `XHS-014` | 快手 | Agent岗 | 一面 | 未知 | 2026-08-20 | 14 | [查看原帖](https://www.xiaohongshu.com/explore/6a86c96b0000000032020d90) |
| `XHS-015` | 快手 | Agent研发 | 一面 | 实习 | 2026-07-13 | 14 | [查看原帖](https://www.xiaohongshu.com/explore/6a54c777000000001502718d) |
| `XHS-016` | 百度 | Agent开发 | 一面 | 实习 | 2026-12-12 | 28 | [查看原帖](https://www.xiaohongshu.com/explore/6b1cd3fa0000000028012c26) |
| `XHS-017` | 百度 | Agent Harness | 一面/二面/三面 | 校招 | 2026-09-03 | 12 | [查看原帖](https://www.xiaohongshu.com/explore/6a9830f5000000002802c68e) |
| `XHS-018` | 京东 | 后端实习（Agent） | 一面/二面(HR面) | 实习 | 2026-09-27 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6ab896b300000000150061c4) |
| `XHS-019` | 蚂蚁集团 | 智能体与大模型应用工程 | 一面/二面 | 未知 | 2026-09-24 | 14 | [查看原帖](https://www.xiaohongshu.com/explore/6ab4d0ff0000000018011bd7) |
| `XHS-020` | 蚂蚁集团 | AI Agent实习生 | 二面 | 实习 | 2026-10-20 | 20 | [查看原帖](https://www.xiaohongshu.com/explore/6ad7391d000000002a02f3c9) |
| `XHS-021` | 字节跳动 | AI Agent后端 | 一面/二面/三面汇总 | 校招 | 2026-06-04 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6a210f340000000036019529) |
| `XHS-022` | 高德（阿里） | Agent后端开发 | 一面 | 实习 | 2026-05-14 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6a055df60000000008000133) |
| `XHS-023` | 小红书 | AI Coding方向 | 一面 | 实习 | 2026-11-25 | 10 | [查看原帖](https://www.xiaohongshu.com/explore/6b06d32c0000000023010648) |
| `XHS-024` | 小红书 | 日常研发偏后端（Coding Agent + 后端） | 一面 | 实习 | 2026-10-19 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6ad1c48200000000140388b3) |
| `XHS-025` | 虾皮（Shopee） | Agent开发 | 二面 | 实习 | 2026-12-09 | 10 | [查看原帖](https://www.xiaohongshu.com/explore/6b18f29b000000002903eafc) |
| `XHS-026` | 拼多多 | AI Agent研发 | 一面 | 校招 | 2026-08-27 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6a9019ec00000000260052de) |
| `XHS-027` | 华为（2012实验室） | AI技术应用 | 技术面+主管面 | 实习 | 2026-07-20 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6a5b2adb000000000f03d279) |
| `XHS-028` | 滴滴 | Agent开发 | 一面/二面 | 实习 | 2026-09-29 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6ab3b6f90000000015008c3a) |
| `XHS-029` | 小米 | 全栈开发（Agent方向） | 未知 | 未知 | 2026-12-14 | 21 | [查看原帖](https://www.xiaohongshu.com/explore/6b168141000000000401c79b) |
| `XHS-030` | 小米 | Java后端（含AI应用工程） | 一面 | 校招 | 2026-12-03 | 2 | [查看原帖](https://www.xiaohongshu.com/explore/6b10d256000000001600b7c8) |
| `XHS-031` | 华为 | AI应用开发 | 一面 | 校招 | 2026-12-07 | 2 | [查看原帖](https://www.xiaohongshu.com/explore/6b165556000000000c00c4ea) |
| `XHS-032` | 携程 | Agent开发 | 一面 | 校招 | 2026-10-18 | 8 | [查看原帖](https://www.xiaohongshu.com/explore/6ad463c20000000029013834) |
| `XHS-033` | 携程 | Agent开发 | 一面 | 校招 | 2026-09-11 | 10 | [查看原帖](https://www.xiaohongshu.com/explore/6aa3e2730000000028030523) |
| `XHS-034` | 携程 | Agent开发 | 二面 | 未知 | 2026-09-21 | 1 | [查看原帖](https://www.xiaohongshu.com/explore/6ab1133b000000003101f453) |
| `XHS-035` | 联想 | AI Agent开发 | 二面（技术主管面） | 未知 | 2026-12-22 | 9 | [查看原帖](https://www.xiaohongshu.com/explore/6b291ec8000000000d033835) |
| `XHS-036` | 联想 | AI全栈 | 一面 | 校招 | 2026-10-10 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6ac99ab10000000018004be3) |
| `XHS-037` | 月之暗面（Kimi） | Agent开发 | 一面 | 未知 | 2026-11-03 | 12 | [查看原帖](https://www.xiaohongshu.com/explore/6ae959240000000003000b91) |
| `XHS-038` | 月之暗面（Kimi） | Agent开发 | 一面 | 实习 | 2026-10-15 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6ad07ce0000000001c01f697) |
| `XHS-039` | 月之暗面（Kimi） | Agent评测 | 未知 | 未知 | 2026-10-10 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6aca1e3800000000150079fd) |
| `XHS-040` | 字节跳动 | Agent评测 | 一面 | 未知 | 2026-08-17 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6a82c7e1000000000502a0fc) |
| `XHS-041` | 理想汽车 | Agent开发 | 一面 | 实习 | 2026-09-28 | 8 | [查看原帖](https://www.xiaohongshu.com/explore/6ab9f69600000000150072fe) |
| `XHS-042` | 淘天（阿里） | AI应用开发 | 一面 | 未知 | 2026-08-25 | 8 | [查看原帖](https://www.xiaohongshu.com/explore/6a8d9424000000002501aa7b) |
| `XHS-043` | 腾讯（IEG） | 后台开发（实习） | 二面 | 实习 | 2026-11-07 | 16 | [查看原帖](https://www.xiaohongshu.com/explore/6aeedbdf0000000015016f28) |
| `XHS-044` | 腾讯（WXG） | 日常实习 | 二面 | 实习 | 2026-10-20 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6ad1c6e3000000000a02674a) |
| `XHS-045` | 字节跳动 | Agent开发（日常实习） | 一面 | 实习 | 2026-09-15 | 9 | [查看原帖](https://www.xiaohongshu.com/explore/6aa911370000000028035aec) |
| `XHS-046` | 字节跳动（抖音） | Agent开发 | 一面 | 未知 | 2026-09-18 | 12 | [查看原帖](https://www.xiaohongshu.com/explore/6aac9922000000002b01355c) |
| `XHS-047` | 字节跳动（剪映 CapCut） | AI Agent开发（实习） | 二面 | 实习 | 2026-08-28 | 10 | [查看原帖](https://www.xiaohongshu.com/explore/6a918fcf0000000021024e12) |
| `XHS-048` | 字节跳动（剪映） | AI Agent开发（全栈组） | 二面 | 未知 | 2026-09-19 | 8 | [查看原帖](https://www.xiaohongshu.com/explore/6aae55b70000000029010a94) |
| `XHS-049` | 字节跳动（抖音开发） | Agent开发 | 一面 | 未知 | 2026-08-28 | 8 | [查看原帖](https://www.xiaohongshu.com/explore/6a918ac70000000021027cb0) |
| `XHS-050` | 字节跳动 | Agent开发 | 二面 | 校招 | 2026-12-17 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6b229699000000000902f464) |
| `XHS-051` | 阿里巴巴（淘天） | AI应用开发 | 一面 | 未知 | 2026-04-20 | 7 | [查看原帖](https://www.xiaohongshu.com/explore/69e4fffd0000000021004d25) |
| `XHS-052` | 快手 | AI Agent开发实习生 | 一面+二面 | 实习 | 2026-01-15 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6968e1fb000000000a03c4b4) |
| `XHS-053` | 快手 | AI应用开发实习生 | 一面+二面 | 实习 | 2026-09-16 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6aa995af000000002902c914) |
| `XHS-054` | 小红书 | Agent校招 | 一面 | 校招 | 2026-12-14 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6b1fe9600000000009016c0e) |
| `XHS-055` | 小红书 | Agent开发（实习） | 一面 | 实习 | 2026-09-10 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6aa2c80e0000000012002384) |
| `XHS-056` | 小米（miclaw） | Agent开发 | 一面 | 实习 | 2026-12-07 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6b166574000000002a00d488) |
| `XHS-057` | 科大讯飞 | Agent开发 | 一面 | 秋招 | 2026-11-13 | 10 | [查看原帖](https://www.xiaohongshu.com/explore/6af6b9f9000000002b011598) |
| `XHS-058` | 美团 | AI Agent开发 | 二面 | 实习 | 2026-06-22 | 13 | [查看原帖](https://www.xiaohongshu.com/explore/6a394efc000000000803f0e8) |
| `XHS-059` | 美团 | AI应用开发 | 一面 | 未知 | 2026-09-05 | 9 | [查看原帖](https://www.xiaohongshu.com/explore/6a9af17000000000120256e0) |
| `XHS-060` | 阿里云 | AI应用研发 | 二面 | 未知 | 2026-08-24 | 19 | [查看原帖](https://www.xiaohongshu.com/explore/6a8bf9f40000000033023553) |
| `XHS-061` | 阿里云 | Agent Infra | 二面+HRG面 | 实习 | 2026-05-16 | 2 | [查看原帖](https://www.xiaohongshu.com/explore/6a087141000000000702f05f) |
| `XHS-062` | 蚂蚁集团 | Agent开发 | 一面 | 实习 | 2026-12-17 | 7 | [查看原帖](https://www.xiaohongshu.com/explore/6b227794000000000b03bd3a) |
| `XHS-063` | 百度 | Agent研发 | 二面 | 未知 | 2026-06-02 | 7 | [查看原帖](https://www.xiaohongshu.com/explore/6a019ff80000000035023683) |
| `XHS-064` | 百度 | Agent开发 | 二面 | 校招 | 2026-11-24 | 13 | [查看原帖](https://www.xiaohongshu.com/explore/6afec9a30000000016032e13) |
| `XHS-065` | 未知 | Agent开发 | 未知 | 未知 | 2026-12-15 | 22 | [查看原帖](https://www.xiaohongshu.com/explore/6b1687c1000000000d004533) |
| `XHS-066` | 京东 | Agent开发 | 二面（交叉面） | 未知 | 2026-10-20 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6ad71cd100000000260220c7) |
| `XHS-067` | 通义千问（阿里） | Agent开发 | 二面 | 未知 | 2026-11-02 | 14 | [查看原帖](https://www.xiaohongshu.com/explore/6ae8926f000000002c014b6d) |
| `XHS-068` | 通义千问（阿里） | Agent开发（社招P7） | 一面 | 社招 | 2026-11-01 | 19 | [查看原帖](https://www.xiaohongshu.com/explore/6ae5f7cb000000001a022867) |
| `XHS-069` | 未知 | Agent中台/全栈 | 未知 | 未知 | 2026-08-31 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6a94fc0000000000250136a8) |
| `XHS-070` | 未知 | Agent开发 | 未知 | 未知 | 2026-12-20 | 20 | [查看原帖](https://www.xiaohongshu.com/explore/6b263efa000000000901d18b) |
| `XHS-071` | 未知 | Agent开发（运维/排障方向） | 未知 | 未知 | 2026-12-08 | 14 | [查看原帖](https://www.xiaohongshu.com/explore/6b124e57000000000b006834) |
| `XHS-072` | 美团 | Agent开发 | 未知 | 未知 | 2026-12-11 | 23 | [查看原帖](https://www.xiaohongshu.com/explore/6b153efb0000000013009831) |
| `XHS-073` | 阿里云 | Agent开发 | 一面/二面 | 未知 | 2026-12-04 | 2 | [查看原帖](https://www.xiaohongshu.com/explore/6b113a16000000000b03992a) |
| `XHS-074` | MiniMax | Agent开发 | 一面 | 社招 | 2026-03-02 | 1 | [查看原帖](https://www.xiaohongshu.com/explore/6984ceec0000000021030cbf) |
| `XHS-075` | MiniMax | agent服务端开发 | 一面 | 日常实习 | 2026-02-04 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6983030500000000210323dd) |
| `XHS-076` | 智谱 | maas实习 | 一面 | 实习 | 2026-09-16 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6aa996940000000028037f04) |
| `XHS-077` | 智谱 | Agent | 一面 | 未知 | 2026-10-28 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6ae0b1040000000034028eeb) |
| `XHS-078` | 蚂蚁国际 | agent开发 | 一面 | 校招 | 2026-04-30 | 11 | [查看原帖](https://www.xiaohongshu.com/explore/69f34eb8000000002202792d) |
| `XHS-079` | 腾讯元宝 | Agent算法 | 一面+二面 | 未知 | 2026-12-14 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/6b1f9a35000000000901dd58) |
| `XHS-080` | 腾讯 | Agent算法 | 一面 | 未知 | 2026-12-02 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6aeef0ca0000000003007c52) |
| `XHS-081` | 阶跃星辰 | Agent | 一面 | 未知 | 2026-10-30 | 2 | [查看原帖](https://www.xiaohongshu.com/explore/6ae0b3e6000000002000bc12) |
| `XHS-082` | 阶跃星辰 | Agent研发 | 未知 | 未知 | 2026-12-03 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6b115d80000000000d03921c) |
| `XHS-083` | 字节跳动 | agent开发 | 二面 | 实习 | 2026-03-26 | 9 | [查看原帖](https://www.xiaohongshu.com/explore/69c3ab60000000002302297e) |
| `XHS-084` | 百度 | agent开发 | 一面 | 日常实习 | 2026-09-07 | 13 | [查看原帖](https://www.xiaohongshu.com/explore/6a9e6ec0000000000b0022d4) |
| `XHS-085` | 得物 | agent研发 | 一面 | 实习 | 2026-11-05 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6aec9db5000000001b0307f4) |
| `XHS-086` | 字节跳动 | Agent评测 | 一面 | 未知 | 2026-10-27 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6ae078cd0000000034022e11) |
| `XHS-087` | 字节跳动 | Agent研发工程师（基础设施） | 一面 | 校招 | 2026-09-17 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6aabb8e2000000002802deff) |
| `XHS-088` | 快手 | AI应用 | 二面 | 校招 | 2026-10-26 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6adf1efd000000000d03bc98) |
| `XHS-089` | 快手 | AI应用开发 | 二面 | 实习 | 2026-03-23 | 6 | [查看原帖](https://www.xiaohongshu.com/explore/69c10f9b000000002301ea78) |
| `XHS-090` | 快手 | AI全栈 | 二面 | 未知 | 2026-12-11 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6b1819fa0000000009018c8f) |
| `XHS-091` | 未知 | Agent开发 | 未知 | 实习 | 2026-09-19 | 3 | [查看原帖](https://www.xiaohongshu.com/explore/6aad6a000000000029017c0e) |
| `XHS-092` | 网易 | AI应用开发 / Coding Agent | 一面+二面 | 实习 | 2026-10-16 | 5 | [查看原帖](https://www.xiaohongshu.com/explore/6ad215a2000000001800473f) |
| `XHS-093` | 百度 | Agent开发 | 二面 | 实习 | 2026-12-17 | 11 | [查看原帖](https://www.xiaohongshu.com/explore/6b22a97d000000001003e845) |
| `XHS-094` | 小红书 | AI全栈 | 一面 | 实习 | 2026-12-18 | 7 | [查看原帖](https://www.xiaohongshu.com/explore/6b24dada000000002903d317) |
| `XHS-095` | 未知 | Agent开发 | 未知 | 社招 | 2026-10-14 | 8 | [查看原帖](https://www.xiaohongshu.com/explore/6aa3b16e000000001001d751) |
| `XHS-096` | 希音 | Agent开发 | 一面+二面 | 实习 | 2026-12-22 | 4 | [查看原帖](https://www.xiaohongshu.com/explore/6b28ec63000000002501e240) |
| `XHS-097` | 长鑫存储 | AI应用开发 | 一面 | 实习 | 2026-12-03 | 1 | [查看原帖](https://www.xiaohongshu.com/explore/6b112c2e000000000a03fca4) |

## 五、详细统计与验收报告

完整 14 项验收统计（含大厂考察侧重点、Keeper 项目面试风险点与待核实清单）请见：[interview-kb/REPORT.md](interview-kb/REPORT.md)。

## 六、面试连续追问链索引

- **Keeper 多 Agent 项目四步深挖与演进追问链**：`K-01`(起) → `K-22`(真) → `K-04`(扩) → `K-05`(真) → `K-07`(真) → `K-08`(真) → `K-11`(扩) → `K-12`(扩) → `K-19`(扩)
- **上下文压缩 → 防丢失 → 小模型协同 → 长期记忆系统连环追问链**：`K-06`(起) → `G-CTX-01`(真) → `G-CTX-02`(真) → `K-05`(真) → `G-PRM-02`(真) → `G-CTX-03`(真) → `SD-01`(真) → `G-MEM-01`(真) → `G-MEM-02`(真)
- **工具调用 Schema → MCP 协议 → Skill 渐进披露 → 海量工具与权限沙箱追问链**：`G-TOL-01`(起) → `G-MCP-01`(真) → `G-TOL-02`(真) → `K-17`(真) → `K-18`(真) → `G-SEC-02`(真) → `G-MCP-02`(真)
- **Multi-Agent 选型 → 隔离与冲突解决 → Coding Agent 架构追问链**：`G-MAG-01`(起) → `G-MAG-02`(真) → `K-07`(真) → `SD-02`(真) → `G-FRM-02`(真)
- **Agent Loop 手撕 → Harness 护栏 → 死循环检测 → 长任务取消与恢复追问链**：`K-16`(起) → `G-HRN-01`(真) → `G-HRN-04`(真) → `G-SEC-01`(真) → `G-HRN-02`(真) → `K-21`(真) → `G-PRF-02`(真)
- **RAG 离线/在线架构 → 混合检索与改写 → 权限排查 → 10TB 知识库设计追问链**：`G-RAG-01`(起) → `G-RAG-02`(真) → `G-RAG-03`(真) → `SD-08`(真)
- **Prompt Cache 降本 → 大小模型路由 → 离线 Benchmark 评测 → 全链路可观测平台追问链**：`G-PRF-01`(起) → `G-PRM-02`(真) → `G-EVL-01`(真) → `G-EVL-03`(真) → `G-EVL-02`(真) → `SD-10`(扩)
- **多渠道接入 → 流式推送 → 高并发调度 → Spring AI vs LangGraph → 多租户 Agent 平台追问链**：`K-13`(起) → `K-14`(真) → `G-BKD-01`(真) → `G-BKD-02`(真) → `G-FRM-01`(真) → `SD-09`(真)
- **业务场景 Agent 落地：多模态理解 → 写副作用幂等与状态机 → 准确性与冷启动 → 人工接管 → 交易型客服实战**：`G-PRM-04`(起) → `G-BKD-02`(真) → `G-EVL-03`(真) → `G-SEC-03`(真) → `SD-11`(真)
