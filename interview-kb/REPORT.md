# 面经-Keeper 采集与建设验收报告（14 项指标）

> 自动生成时间：`2026-12-24 21:36`（由 `interview-kb/build.py` 基于持久化原始台账与单一事实源题库实时核算，禁止人工虚构数字）。

## 1～6. 核心采集与题库规模统计

| 序号 | 验收指标 | 实际统计结果 |
| :---: | :--- | :--- |
| 1 | 实际阅读的小红书笔记数量 | **98** 篇 |
| 2 | 去重后的有效独立面经数量 | **98** 篇（剔除转载重复 0 篇） |
| 3 | 涉及的企业与岗位数量 | **42** 家企业 / **44** 类岗位 |
| 4 | 提取的原始 Agent 面试题数量 | **894** 道（另有非 Agent 算法关联题 371 道） |
| 5 | 语义去重后的核心问题数量 | **75** 道 |
| 6 | 各来源类型题目数量分布 | 真实面经原题 **9** · 真实面经归纳题 **58** · 项目衍生题 **8** · 扩展追问题 **0** · 知识补充题 **0** |

## 7. 各知识模块的题目分布

| 知识模块 | 核心题数量 |
| :--- | :---: |
| 16. Agent 场景设计题（独立重点模块） (`16-scenario-design`) | 11 |
| 14. Agent 后端工程化（Java / Python） (`14-java-agent-backend`) | 5 |
| 15. Agent 框架与主流产品设计 (`15-frameworks-products`) | 4 |
| 03. Agent Harness 设计 (`03-harness`) | 4 |
| 10. Prompt Engineering 与模型调用 (`10-prompt-llm`) | 4 |
| 08. RAG 与知识检索 (`08-rag`) | 4 |
| 06. Tool Calling 工具调用 (`06-tool-calling`) | 4 |
| 核心机制与源码深挖 (`proj-impl`) | 4 |
| 04. Context Engineering 上下文工程 (`04-context-engineering`) | 3 |
| 13. Agent 评测与可观测性 (`13-eval-observability`) | 3 |
| 05. Memory 记忆系统 (`05-memory`) | 3 |
| 02. Agent 推理与任务规划 (`02-reasoning-planning`) | 3 |
| 12. Agent 可靠性、安全与异常处理 (`12-reliability-security`) | 3 |
| 技术选型与方案对比 (`proj-tradeoff`) | 3 |
| 项目缺陷与压力追问 (`proj-pressure`) | 3 |
| 01. Agent 基础与整体架构 (`01-foundation`) | 2 |
| 09. Multi-Agent 与 SubAgent (`09-multi-agent`) | 2 |
| 07. MCP 与 Agent 通信协议 (`07-mcp-a2a`) | 2 |
| 11. Agent 性能优化与成本控制 (`11-perf-cost`) | 2 |
| 项目介绍与整体架构 (`proj-arch`) | 2 |
| 项目难点与工程实践 (`proj-practice`) | 2 |
| 项目演进与系统设计 (`proj-evolution`) | 2 |

## 8. 高频面试问题排行榜（按独立面经样本数排序）

| 排名 | 题号 | 问题 | 独立面经样本数 | 涉及公司 | 来源类型 |
| :---: | :---: | :--- | :---: | :--- | :---: |
| 1 | `G-EVL-01` | 如何从零构建公平的 Agent Benchmark 与黄金集？如何用 LLM-as-a-Judge + Rubric 评估非确定性输出与幻觉，并解决同源模型盲点与评分标准漂移？ | **37** | 京东、华为、字节跳动、字节跳动（剪映）、字节跳动（抖音）、小米、快手、拼多多、携程、月之暗面（Kimi）、滴滴、百度、网易互娱、美团、联想、腾讯、腾讯元宝、腾讯（IEG）、腾讯（WXG）、蚂蚁集团、通义千问（阿里）、阶跃星辰、阿里巴巴（淘天） | `真实面经归纳题` |
| 2 | `G-TOL-02` | Skill 机制到底是什么？Skill、Tool/Function Calling、MCP、RAG 的本质区别，以及渐进式披露（Progressive Disclosure）与动态触发如何落地？ | **31** | 字节跳动、字节跳动（抖音开发）、字节跳动（抖音）、小米、小米（miclaw）、小红书、快手、拼多多、智谱、淘天（阿里）、理想汽车、百度、科大讯飞、网易、美团、腾讯、腾讯（IEG）、蚂蚁国际、蚂蚁集团、通义千问（阿里）、阿里云 | `真实面经归纳题` |
| 3 | `G-RAG-01` | RAG 的离线入库与在线问答全链路如何拆解？面对 PDF 表格、无标题 Markdown、层级合同等不同文档，Chunk 切分与 Overlap 怎么选？ | **30** | MiniMax、字节跳动、字节跳动（剪映 CapCut）、小米、小红书、快手、拼多多、携程、淘天（阿里）、百度、科大讯飞、网易互娱、美团、腾讯（IEG）、腾讯（WXG）、蚂蚁集团、阿里云、阿里巴巴（淘天） | `真实面经归纳题` |
| 4 | `G-MAG-01` | 单 Agent 什么时候该拆成 Multi-Agent？常见协作模式（Supervisor / Router-Worker / SubAgent）与职责划分原则是什么？盲目拆分有哪些风险？ | **28** | 华为（2012实验室）、字节跳动、字节跳动（剪映）、字节跳动（抖音开发）、小红书、希音、得物、快手、携程、淘天（阿里）、百度、美团、蚂蚁国际、蚂蚁集团、通义千问（阿里）、阿里云、阿里巴巴 | `真实面经归纳题` |
| 5 | `G-FRM-01` | LangChain、LangGraph、Spring AI Alibaba Graph 与自研编排如何选型？什么场景不该直接用 Dify 类低代码 Workflow 平台？ | **27** | 字节跳动、小米、小红书、希音、快手、拼多多、携程、滴滴、理想汽车、百度、美团、腾讯、腾讯（IEG）、通义千问（阿里）、长鑫存储 | `真实面经归纳题` |
| 6 | `G-MEM-01` | 短期、中期/工作记忆与长期记忆如何划分？跨会话长期记忆的提取、准入筛选、表结构存储与检索重排如何设计？ | **26** | 字节跳动、字节跳动（抖音）、小红书、快手、拼多多、携程、月之暗面（Kimi）、百度、科大讯飞、网易互娱、美团、腾讯（IEG）、蚂蚁集团、阿里云、阿里巴巴、阿里巴巴（淘天） | `真实面经归纳题` |
| 7 | `G-TOL-01` | Function Calling 的 JSON Schema 设计有哪些坑？如何提升参数生成准确率、区分错误码消费方并防止工具失败重试雪崩？ | **26** | 京东、华为（2012实验室）、字节跳动、字节跳动（抖音开发）、字节跳动（抖音）、小米、小红书、快手、月之暗面（Kimi）、百度、美团、联想、蚂蚁国际、蚂蚁集团、通义千问（阿里） | `真实面经归纳题` |
| 8 | `K-01` | 先简单介绍一下 Keeper 这个项目，它和你平时用的本地 Coding Agent（比如 Claude Code）有什么区别？ | **24** | 华为（2012实验室）、字节跳动、字节跳动（剪映）、小米、小红书、智谱、月之暗面（Kimi）、滴滴、网易互娱、美团、腾讯、腾讯（IEG）、蚂蚁集团、通义千问（阿里）、阿里云、阿里巴巴 | `真实面经归纳题` |
| 9 | `G-FRM-02` | 主流 Coding Agent（Claude Code、Codex、Cursor）的核心架构差异是什么？从用户输入 Prompt 按下回车到屏幕输出全链路经历了哪些步骤？ | **20** | 京东、字节跳动、小红书、希音、快手、智谱、月之暗面（Kimi）、滴滴、网易互娱、美团、联想、腾讯（IEG）、虾皮（Shopee）、蚂蚁集团、阿里云、阿里巴巴、高德（阿里） | `真实面经归纳题` |
| 10 | `G-EVL-02` | Agent 全链路可观测性（Tracing）核心关注哪些指标？海量 JSONL 日志如何排查 Badcase，并建立“评测 → 归因 → 策略迭代”的数据闭环？ | **19** | 小米（miclaw）、小红书、快手、携程、月之暗面（Kimi）、百度、网易互娱、美团、联想、腾讯、腾讯元宝、通义千问（阿里）、阿里云 | `真实面经归纳题` |
| 11 | `G-RAG-02` | 为什么需要 BM25 + 向量混合检索与 RRF 融合？Query Rewrite 改写偏移怎么办？Rerank 什么时候必须加、什么时候可以不加？ | **18** | MiniMax、京东、字节跳动、字节跳动（剪映 CapCut）、字节跳动（抖音开发）、字节跳动（抖音）、快手、拼多多、理想汽车、百度、网易互娱、美团、蚂蚁集团、通义千问（阿里） | `真实面经归纳题` |
| 12 | `G-PLN-01` | ReAct、Plan-and-Execute、Reflection 与确定性 Workflow 的原理、优缺点与业务选型边界是什么？ | **18** | 字节跳动、字节跳动（抖音开发）、字节跳动（抖音）、小红书、携程、百度、美团、联想、阿里云 | `真实面经归纳题` |
| 13 | `G-MCP-01` | MCP 是什么？核心架构、Tools/Resources/Prompts、Streamable HTTP 传输与动态工具发现流程是什么？它和 Function Calling、传统 API、CLI 如何取舍？ | **15** | 字节跳动、小米（miclaw）、小红书、快手、百度、联想、腾讯、腾讯（IEG）、虾皮（Shopee）、蚂蚁国际、通义千问（阿里）、阿里巴巴（淘天）、高德（阿里） | `真实面经归纳题` |
| 14 | `G-SEC-01` | Agent 陷入死循环、路径反复或“每次换参数干同一件事”的语义循环如何检测与熔断？（附轨迹循环检测核心代码） | **14** | 字节跳动（剪映）、字节跳动（抖音开发）、字节跳动（抖音）、小红书、快手、携程、月之暗面（Kimi）、百度、科大讯飞、美团、联想、蚂蚁集团、阿里巴巴（淘天） | `真实面经归纳题` |
| 15 | `G-HRN-01` | 怎么理解 Agent Harness？它与模型能力、Agent Framework（如 LangGraph）的关系和区别是什么？ | **14** | 华为、字节跳动、字节跳动（抖音）、得物、快手、智谱、理想汽车、百度、科大讯飞、腾讯、阶跃星辰、阿里云 | `真实面经归纳题` |
| 16 | `G-SEC-02` | 如何防御 Direct/Indirect Prompt Injection，以及对工具调用实施 Pre-tool / Post-tool 硬权限控制、多租户写权限隔离与执行沙箱？ | **14** | 字节跳动、小红书、快手、月之暗面（Kimi）、淘天（阿里）、科大讯飞、网易互娱、美团、腾讯（WXG）、虾皮（Shopee）、蚂蚁集团、阿里云 | `真实面经归纳题` |
| 17 | `G-PLN-02` | 复杂多步任务的拆解与前后依赖校验如何做？多意图识别、规则路由与 LLM 路由如何协同并兜底误判？ | **14** | 字节跳动、字节跳动（抖音开发）、快手、携程、百度、美团、腾讯（IEG）、蚂蚁集团 | `真实面经归纳题` |
| 18 | `G-MAG-02` | Multi-Agent 并发执行争抢哪些资源？上下文与状态如何隔离、通信，并发修改同一文件（含 Git Worktree 冲突）或公共记忆被污染怎么办？ | **13** | 字节跳动、小米、小红书、网易互娱、美团、联想、腾讯、蚂蚁集团、通义千问（阿里）、阿里云、阿里巴巴 | `真实面经归纳题` |
| 19 | `K-06` | 上下文压缩具体怎么做、自动触发时机是什么、怎么压才不丢关键信息？Prompt Cache 怎么把单任务成本降了 72.1%？ | **13** | 字节跳动、字节跳动（抖音开发）、小红书、快手、智谱、百度、网易互娱、美团、通义千问（阿里）、阶跃星辰 | `真实面经归纳题` |
| 20 | `G-CTX-01` | Context Engineering 与 Prompt Engineering 的本质区别是什么？百万 Token 大窗口时代为何仍必须做上下文压缩与预算治理？ | **13** | 华为（2012实验室）、字节跳动、小红书、快手、携程、智谱、百度、美团、腾讯（WXG） | `真实面经归纳题` |

## 9. 各大厂在 Agent 面试中的考察侧重点

| 公司 | 有效面经数 | 高频考察知识模块 |
| :--- | :---: | :--- |
| 字节跳动 | 9 | 08. RAG 与知识检索、02. Agent 推理与任务规划、06. Tool Calling 工具调用、13. Agent 评测与可观测性、04. Context Engineering 上下文工程 |
| 快手 | 8 | 15. Agent 框架与主流产品设计、08. RAG 与知识检索、06. Tool Calling 工具调用、10. Prompt Engineering 与模型调用、02. Agent 推理与任务规划 |
| 小红书 | 7 | 09. Multi-Agent 与 SubAgent、12. Agent 可靠性、安全与异常处理、02. Agent 推理与任务规划、06. Tool Calling 工具调用、16. Agent 场景设计题（独立重点模块） |
| 美团 | 7 | 02. Agent 推理与任务规划、05. Memory 记忆系统、06. Tool Calling 工具调用、15. Agent 框架与主流产品设计、08. RAG 与知识检索 |
| 百度 | 6 | 13. Agent 评测与可观测性、06. Tool Calling 工具调用、08. RAG 与知识检索、05. Memory 记忆系统、02. Agent 推理与任务规划 |
| 阿里云 | 4 | 16. Agent 场景设计题（独立重点模块）、03. Agent Harness 设计、06. Tool Calling 工具调用、01. Agent 基础与整体架构、12. Agent 可靠性、安全与异常处理 |
| 腾讯 | 3 | 06. Tool Calling 工具调用、07. MCP 与 Agent 通信协议、10. Prompt Engineering 与模型调用、16. Agent 场景设计题（独立重点模块）、项目介绍与整体架构 |
| 蚂蚁集团 | 3 | 06. Tool Calling 工具调用、13. Agent 评测与可观测性、05. Memory 记忆系统、08. RAG 与知识检索、14. Agent 后端工程化（Java / Python） |
| 携程 | 3 | 02. Agent 推理与任务规划、11. Agent 性能优化与成本控制、13. Agent 评测与可观测性、04. Context Engineering 上下文工程、08. RAG 与知识检索 |
| 月之暗面（Kimi） | 3 | 16. Agent 场景设计题（独立重点模块）、13. Agent 评测与可观测性、01. Agent 基础与整体架构、03. Agent Harness 设计、04. Context Engineering 上下文工程 |
| 京东 | 2 | 15. Agent 框架与主流产品设计、06. Tool Calling 工具调用、08. RAG 与知识检索、13. Agent 评测与可观测性 |
| 小米 | 2 | 06. Tool Calling 工具调用、08. RAG 与知识检索、03. Agent Harness 设计、05. Memory 记忆系统、09. Multi-Agent 与 SubAgent |
| 联想 | 2 | 13. Agent 评测与可观测性、02. Agent 推理与任务规划、04. Context Engineering 上下文工程、06. Tool Calling 工具调用、07. MCP 与 Agent 通信协议 |
| 通义千问（阿里） | 2 | 06. Tool Calling 工具调用、08. RAG 与知识检索、13. Agent 评测与可观测性、15. Agent 框架与主流产品设计、05. Memory 记忆系统 |
| MiniMax | 2 | 08. RAG 与知识检索、11. Agent 性能优化与成本控制、10. Prompt Engineering 与模型调用 |
| 智谱 | 2 | 15. Agent 框架与主流产品设计、06. Tool Calling 工具调用、项目介绍与整体架构、04. Context Engineering 上下文工程、03. Agent Harness 设计 |
| 阶跃星辰 | 2 | 03. Agent Harness 设计、10. Prompt Engineering 与模型调用、13. Agent 评测与可观测性、项目难点与工程实践 |
| 网易互娱 | 1 | 02. Agent 推理与任务规划、04. Context Engineering 上下文工程、05. Memory 记忆系统、08. RAG 与知识检索、09. Multi-Agent 与 SubAgent |
| 阿里巴巴 | 1 | 05. Memory 记忆系统、09. Multi-Agent 与 SubAgent、15. Agent 框架与主流产品设计、项目介绍与整体架构 |
| 高德（阿里） | 1 | 07. MCP 与 Agent 通信协议、15. Agent 框架与主流产品设计、16. Agent 场景设计题（独立重点模块） |
| 虾皮（Shopee） | 1 | 02. Agent 推理与任务规划、07. MCP 与 Agent 通信协议、12. Agent 可靠性、安全与异常处理、15. Agent 框架与主流产品设计、16. Agent 场景设计题（独立重点模块） |
| 拼多多 | 1 | 05. Memory 记忆系统、06. Tool Calling 工具调用、08. RAG 与知识检索、13. Agent 评测与可观测性、15. Agent 框架与主流产品设计 |
| 华为（2012实验室） | 1 | 09. Multi-Agent 与 SubAgent、项目介绍与整体架构、03. Agent Harness 设计、06. Tool Calling 工具调用、04. Context Engineering 上下文工程 |
| 滴滴 | 1 | 13. Agent 评测与可观测性、15. Agent 框架与主流产品设计、16. Agent 场景设计题（独立重点模块）、项目介绍与整体架构 |
| 华为 | 1 | 03. Agent Harness 设计、13. Agent 评测与可观测性 |
| 理想汽车 | 1 | 03. Agent Harness 设计、05. Memory 记忆系统、06. Tool Calling 工具调用、08. RAG 与知识检索、15. Agent 框架与主流产品设计 |
| 淘天（阿里） | 1 | 02. Agent 推理与任务规划、04. Context Engineering 上下文工程、06. Tool Calling 工具调用、08. RAG 与知识检索、09. Multi-Agent 与 SubAgent |
| 腾讯（IEG） | 1 | 02. Agent 推理与任务规划、05. Memory 记忆系统、06. Tool Calling 工具调用、07. MCP 与 Agent 通信协议、13. Agent 评测与可观测性 |
| 腾讯（WXG） | 1 | 08. RAG 与知识检索、12. Agent 可靠性、安全与异常处理、13. Agent 评测与可观测性、15. Agent 框架与主流产品设计、04. Context Engineering 上下文工程 |
| 字节跳动（抖音） | 1 | 02. Agent 推理与任务规划、03. Agent Harness 设计、05. Memory 记忆系统、06. Tool Calling 工具调用、08. RAG 与知识检索 |
| 字节跳动（剪映 CapCut） | 1 | 01. Agent 基础与整体架构、03. Agent Harness 设计、08. RAG 与知识检索、14. Agent 后端工程化（Java / Python）、13. Agent 评测与可观测性 |
| 字节跳动（剪映） | 1 | 09. Multi-Agent 与 SubAgent、10. Prompt Engineering 与模型调用、12. Agent 可靠性、安全与异常处理、13. Agent 评测与可观测性、项目介绍与整体架构 |
| 字节跳动（抖音开发） | 1 | 02. Agent 推理与任务规划、06. Tool Calling 工具调用、08. RAG 与知识检索、09. Multi-Agent 与 SubAgent、12. Agent 可靠性、安全与异常处理 |
| 阿里巴巴（淘天） | 1 | 05. Memory 记忆系统、07. MCP 与 Agent 通信协议、08. RAG 与知识检索、10. Prompt Engineering 与模型调用、12. Agent 可靠性、安全与异常处理 |
| 小米（miclaw） | 1 | 06. Tool Calling 工具调用、07. MCP 与 Agent 通信协议、13. Agent 评测与可观测性、16. Agent 场景设计题（独立重点模块） |
| 科大讯飞 | 1 | 03. Agent Harness 设计、05. Memory 记忆系统、06. Tool Calling 工具调用、08. RAG 与知识检索、12. Agent 可靠性、安全与异常处理 |
| 蚂蚁国际 | 1 | 06. Tool Calling 工具调用、07. MCP 与 Agent 通信协议、09. Multi-Agent 与 SubAgent、15. Agent 框架与主流产品设计、11. Agent 性能优化与成本控制 |
| 腾讯元宝 | 1 | 13. Agent 评测与可观测性、03. Agent Harness 设计、04. Context Engineering 上下文工程 |
| 得物 | 1 | 03. Agent Harness 设计、09. Multi-Agent 与 SubAgent、11. Agent 性能优化与成本控制 |
| 网易 | 1 | 06. Tool Calling 工具调用、11. Agent 性能优化与成本控制、16. Agent 场景设计题（独立重点模块）、14. Agent 后端工程化（Java / Python）、15. Agent 框架与主流产品设计 |
| 希音 | 1 | 09. Multi-Agent 与 SubAgent、15. Agent 框架与主流产品设计 |
| 长鑫存储 | 1 | 15. Agent 框架与主流产品设计 |

## 10. 与个人项目（Keeper）高度相关的问题（共 47 题）

- `G-BKD-02` **Agent 涉及扣库存、核销权益或改期撤回等写副作用时，如何解耦 LLM 推理与确定性业务？状态机、事件去重幂等与 Saga 补偿怎么设计？**（`真实面经归纳题`，状态：`演进方向`）
- `G-CTX-01` **Context Engineering 与 Prompt Engineering 的本质区别是什么？百万 Token 大窗口时代为何仍必须做上下文压缩与预算治理？**（`真实面经归纳题`，状态：`已实现`）
- `G-CTX-02` **上下文压缩时应该保留哪些信息、丢弃哪些内容？如何保证 tool_call 与 tool_result 成对不被切断且工具失败轨迹不丢？**（`真实面经归纳题`，状态：`已实现`）
- `G-CTX-03` **如何评估上下文压缩没有遗漏影响决策的关键信息？压缩动作与 Prompt / KV Cache 失效之间如何权衡？**（`真实面经归纳题`，状态：`已实现`）
- `G-ENG-01` **团队级 AI Coding 工程化如何落地？（Spec/SDD/TDD、防 AI 制造屎山代码与规则漂移、AI Code Review 可靠性）**（`真实面经归纳题`，状态：`综合`）
- `G-EVL-03` **业务 Agent 如何确保最终结论准确？面对“无历史数据冷启动、Critic 审校反馈、金额/日期标准化保真、语义错误感知与浅层归因”如何建闭环？**（`真实面经归纳题`，状态：`综合`）
- `G-FND-01` **Agent 的核心模块有哪些？Agent 与普通 Chatbot / LLM 应用、固定 Workflow 的本质区别是什么？**（`真实面经归纳题`，状态：`已实现`）
- `G-FND-02` **从用户输入到最终输出，大模型、Agent Runtime、规划/记忆/工具之间的数据流与职责边界如何划分？**（`真实面经归纳题`，状态：`已实现`）
- `G-HRN-01` **怎么理解 Agent Harness？它与模型能力、Agent Framework（如 LangGraph）的关系和区别是什么？**（`真实面经归纳题`，状态：`已实现`）
- `G-HRN-02` **长任务执行中途崩溃或用户关闭页面，如何通过 Checkpoint 实现断点续跑与恢复后的状态一致性保障？**（`真实面经归纳题`，状态：`已实现`）
- `G-HRN-04` **两个用户并发输入相同查询时如何保障 Agent 结果一致性？全链路可插拔 Hooks/Extension 架构与“分层自愈 + 全局超时”容错机制如何设计？**（`真实面经归纳题`，状态：`综合`）
- `G-MEM-01` **短期、中期/工作记忆与长期记忆如何划分？跨会话长期记忆的提取、准入筛选、表结构存储与检索重排如何设计？**（`真实面经归纳题`，状态：`已实现`）
- `G-MEM-02` **长期记忆发生冲突、过时（如“我离职了，旧的公司附近餐厅偏好失效”）或删除时，如何实现隐含语义召回、遗忘与多存储级联清理？**（`真实面经归纳题`，状态：`演进方向`）
- `G-MEM-03` **多租户/多仓库场景下 Memory 如何做作用域隔离与并发写入防覆盖？如何通过消融实验证明记忆模块真正有效？**（`真实面经归纳题`，状态：`已实现`）
- `G-PLN-01` **ReAct、Plan-and-Execute、Reflection 与确定性 Workflow 的原理、优缺点与业务选型边界是什么？**（`真实面经归纳题`，状态：`已实现`）
- `G-PLN-02` **复杂多步任务的拆解与前后依赖校验如何做？多意图识别、规则路由与 LLM 路由如何协同并兜底误判？**（`真实面经归纳题`，状态：`已实现`）
- `G-TOL-01` **Function Calling 的 JSON Schema 设计有哪些坑？如何提升参数生成准确率、区分错误码消费方并防止工具失败重试雪崩？**（`真实面经归纳题`，状态：`已实现`）
- `G-TOL-02` **Skill 机制到底是什么？Skill、Tool/Function Calling、MCP、RAG 的本质区别，以及渐进式披露（Progressive Disclosure）与动态触发如何落地？**（`真实面经归纳题`，状态：`已实现`）
- `K-01` **先简单介绍一下 Keeper 这个项目，它和你平时用的本地 Coding Agent（比如 Claude Code）有什么区别？**（`真实面经归纳题`，状态：`已实现`）
- `K-02` **你项目里提到了 Harness、Context Engineering 和 Agentic Search，用大白话讲讲它们在 Keeper 里分别指什么？**（`项目衍生题`，状态：`已实现`）
- `K-03` **会话持久化与长期记忆有什么区别？长期记忆怎么提取、存储，攒多了怎么按当前请求检索？为什么 Keeper 开源维护模式却默认关掉了它？**（`真实面经归纳题`，状态：`已实现`）
- `K-04` **用“话题订阅直通”跳过 Router 确实省钱，但如果用户在同一话题下突然聊歪、问了一个毫不相干的新问题怎么办？突发连发十几条消息又怎么防重复建单？**（`项目衍生题`，状态：`已实现`）
- `K-05` **多轮修代码时，用户中途改口推翻了早期的要求，或者模型快写完回复那一秒又并发补了一条限制，怎么保证不冲突、不漏掉？**（`真实面经归纳题`，状态：`已实现`）
- `K-06` **上下文压缩具体怎么做、自动触发时机是什么、怎么压才不丢关键信息？Prompt Cache 怎么把单任务成本降了 72.1%？**（`真实面经归纳题`，状态：`已实现`）
- `K-07` **代码修复时，怎么防止多个任务改串文件，又怎么防止模型自己跑测试“作弊凑绿灯”？测试没过怎么让它继续修？**（`项目衍生题`，状态：`已实现`）

## 11. 当前个人项目可能存在的面试风险点

- **Keeper（Python 多 Agent 项目）**：
  1. **开源底座复用与 Commit 数量追问**：公开仓库提交次数少，需主动清晰拆分底座复用与自研增量边界。
  2. **离线对照口径边界**：四架构对照 6/6 与 6 路并发 100% 拦截基于脚本假模型 + 真实 Git/单测，严禁混淆为线上真实大模型修复率。
  3. **沙箱与单机架构边界**：Git Worktree 仅隔离文件改动非内核沙箱；当前为单机 `asyncio + SQLite WAL`，需准备好向多用户分布式与 Java 后端演进的回答。
  4. **未实现边界**：明确说明不含 Skill 自动提炼自进化闭环，工具渐进披露因评测掉点默认关闭。
- **BlindTalk（Java 后端项目）**：
  1. 所有压测数据（QPS 117.6→848、行锁等待 -94.9%、0 死锁、恢复 28.36s→5.51s）均为本地 Docker 真实中间件受控压测，切勿口误说成生产线上流量。
  2. 独立专项面经见 `面经-BlindTalk.md` / `面经-BlindTalk.html`（仅场景设计 & 故障排查）。

## 12. 新增和修改的项目文件

- `interview-kb/schema.py`、`interview-kb/build.py`、`interview-kb/templates/mianjing.html.tmpl`
- `interview-kb/sources/xhs_notes.json`、`interview-kb/data/taxonomy.yaml`、`interview-kb/data/projects.yaml`、`interview-kb/data/chains.yaml`
- `interview-kb/data/questions/*.md`（共 75 题）与 `interview-kb/exports/*.md`
- `interview-kb/dist/` 分片数据包：`kb-meta.js`, `kb-interviews-01.js`, `kb-content-01.js`, `kb-content-02.js`, `kb-content-03.js`, `kb-content-04.js`, `kb-content-05.js`, `kb-content-06.js`, `kb-content-07.js`, `kb-content-08.js`
- 根目录升级产出：`面经-Keeper.html`、`面经-Keeper.md`、`tests/test_interview_kb.py`

## 13. 项目构建与运行验证结果

- 构建与校验命令：`uv run python interview-kb/build.py --validate`（Schema、溯源防伪、源码路径、追问链引用 0 错误）。
- 自动化测试：`uv run pytest tests/test_interview_kb.py -v`。
- 离线可用性：双击 `file:///c:/study/keeper/面经-Keeper.html` 零服务端运行，所有产出单文件 `< 1 MB`。

## 14. 暂时无法获取、无法确认或无法完成的内容

- 所有已收录真实面经均已绑定可核查的原始笔记详情页链接。
