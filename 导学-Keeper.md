# 导学-Keeper（Agent 实习生入门与源码阅读地图）

> **这份文档给谁看**：给刚接触 AI Agent 开发、准备读懂 **Keeper** 源码并备战 **Agent 实习生面试** 的你。阅读前**不需要**你已经精通 Agent 底层架构——文档先用大白话把涉及的 Agent 基础概念讲清楚，再带你按从易到难的顺序定位真实源码文件。想把每个设计的来龙去脉讲给面试官听，配合 [全解-Keeper](全解-Keeper.md) 与 [面经-Keeper](面经-Keeper.md) 一起看即可。

---

## 1. 一分钟看懂 Keeper 到底在做什么

平时用的本地编程 Agent（比如终端里的 Coding Agent），大多是“你问一句、它答一句、干完就停”。而 **Keeper** 是一个**常驻在线的开源仓库维护 Agent**：它一直连着飞书群和 GitHub / Gitee，群里有人报 Bug、或者仓库收到新 Issue / CI 报错时，它能自己接单、单独开一个干净代码目录去排查改代码、再另开一个全新目录重跑单元测试验证，验证通过后等你点头审批，再去提交草稿或 PR。

```mermaid
flowchart LR
    A["1. 收到外部消息\n飞书群 / GitHub / Gitee"] --> B["2. 接入与权限门禁\n锁外去重 · 防自回声 · 查角色权限"]
    B -->|"老话题追问"| D["4. 直接交给原 Worker\n绕过 Router 省路由调用"]
    B -->|"新问题 / 突发连发"| C["3. 只读 Router 分单\n建单和跨平台关联，无写代码权限"]
    C --> D
    D --> E["5. Worker 隔离修代码\n专属对话 + 专属 Git Worktree"]
    E --> F["6. Verifier 独立重测\n另开干净目录重放补丁跑单测"]
    F -->|"没过：发回报错继续改"| E
    F -->|"通过"| G["7. 人工审批再交付\n默认不自动合并主分支"]
```

---

## 2. 看源码前先懂这 10 个 Agent 基础概念（零基础科普）

面试官和开源项目里常说的词，其实拆开都很简单。先看懂每个词在日常里对应什么，再去代码里找它长什么样：

| 基础概念 | 大白话是什么意思（新手先懂） | 在 Keeper 里拿来干嘛 | 对应源码位置 | 面试高频度 |
| :--- | :--- | :--- | :--- | :---: |
| **Agent Loop（主循环）** | 让大模型不断重复“思考 → 调工具 → 看工具结果 → 再思考”，直到得出最终答案的 `while` 循环 | 驱动每一个后台任务（Worker）一步步读代码、改代码、跑测试 | `keeper/agent/loop/main.py` | 极高 |
| **Harness（安全护栏/外壳）** | 大模型容易犯错、忘事或胡乱执行；包在模型外面的所有确定性代码（查权限、限步数、独立验测试、卡死熔断）就叫 Harness | 管住大模型不越权、不撒谎、不死循环、崩溃后能恢复 | `keeper/orchestrator/` 整套编排与监控代码 | 极高 |
| **Multi-Agent（多 Agent 分工）** | 不让一个会话同时处理所有任务，而是拆成不同职责的 Agent 协同（调度与执行分离） | 只读的 **Router** 负责建单分任务（无写代码权限），隔离的 **Worker** 按工单独立执行 | `keeper/orchestrator/router.py`、`keeper/orchestrator/pipeline/bus.py` | 极高 |
| **Context Window（上下文窗口）** | 大模型单次请求能输入与输出的最大 Token 上限，超出前必须按预算整理和裁剪旧消息 | 两阶段组装先稳前缀剥动态，再按剩余预算装配历史；超阈值（默认 60%/75%）归档压缩、成对裁剪工具调用链并头尾截断长输出 | `keeper/context_engine/assembler.py`、`keeper/context_engine/history_trimmer.py`、`keeper/sandbox/interfaces.py` | 极高 |
| **Prompt Cache（提示词缓存）** | 如果每轮发给大模型的开头一模一样，模型服务端可以复用上次算好的中间结果，省钱又提速 | 基于稳定前缀按模型能力适配 Anthropic 显式 4 断点与 DeepSeek/OpenAI 自动前缀缓存，较前缀扰动对照降本 72.1% | `keeper/call_efficiency/cache.py`、`keeper/token_wise/cache_optimizer.py` | 极高 |
| **Memory（分层记忆）** | 给 Agent 分清“眼前刚聊的”“当前任务定死的硬要求”“跨天记住的习惯”和“操作手册” | 维护场景下重点靠**工单级约束状态**记死变更撤销与增量注入，默认关掉跨聊天长期记忆防串味与投毒 | `keeper/orchestrator/worker/context.py`、`keeper/memory_engine/consolidate/consolidator.py` | 极高 |
| **Tool Calling & MCP / Skill** | **Tool Calling** 是模型按 JSON 格式调用外部工具；**MCP** 是外部工具的统一接入协议标准；**Skill** 是按需加载的领域操作规范 | 按副作用实现安全读并行、写串行；统一接入外部 MCP 工具；Skill 两步按需加载，冷门工具渐进披露经评测默认关闭 | `keeper/agent/tools/execution.py`、`keeper/agent/tools/mcp.py`、`keeper/agent/tools/skill.py` | 高 |
| **Git Worktree（多工作目录）** | 不用重复 clone 仓库，用 Git 原生命令给同一份代码库多开几个互不打架的本地文件夹 | 双 Git Worktree 隔离修改与干净基线验收，失败日志回灌原 Worker 迭代修复 | `keeper/orchestrator/worker/worktree_isolation.py` | 极高 |
| **异步事件循环 & SQLite WAL** | **异步事件循环（`asyncio`）**让等待模型回复期间不阻塞新消息；**SQLite WAL** 是轻量本地库模式，读和写互不挡路 | 单工单串行队列 + 前后台并发隔离；工单状态与心跳实时落盘，崩溃重启幂等恢复，Watchdog 熔断跑偏 | `keeper/spine/scheduler.py`、`keeper/orchestrator/store.py`、`keeper/orchestrator/watchdog.py` | 高 |
| **Eval Harness & 全链路 Tracing** | **Eval Harness** 是用固定场景客观检验改动变好还是变差的离线评测门控；**Tracing** 是按会话串联耗时与用量的追踪看板 | 质量门控拦截省 92.9% 工具定义但掉通过率的负优化；37 事件 6 场景四架构对照；脱敏 Tracing + 可视化看板排障 | `benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`keeper/tracing/` | 高 |

---

## 3. 对标最终简历 6 大条目：建议按这个顺序学

不要一上来就钻进几万行代码里迷路，按下面 **1 → 6**（与最终版简历 6 条主要工作一一对应）的顺序，每次只吃透一个问题：

| 学习顺序 | 对应简历模块 | 一句话说明它解决了什么实际问题 | 先看哪几个文件 |
| :---: | :--- | :--- | :--- |
| **1** | **多 Agent 动态编排** | 单会话混着干多个活会串台、不安全；逐条过路由太贵——所以拆成只读 Router + 隔离 Worker，前置去重鉴权、老话题直通、同权限合批、超范围单次退回 | `keeper/orchestrator/service.py`、`keeper/orchestrator/pipeline/bus.py`、`keeper/orchestrator/router.py` |
| **2** | **上下文工程与约束治理** | 长任务会超窗报错、忘掉早期限制、改口新旧冲突——两阶段组装先稳前缀剥动态，再按剩余预算装配历史与归档裁剪，长输出头尾截断，工单级约束状态管撤销与增量注入 | `keeper/context_engine/assembler.py`、`keeper/context_engine/history_trimmer.py`、`keeper/orchestrator/worker/context.py` |
| **3** | **缓存优化** | 多轮重复发送长工具列表与前缀太烧钱——基于稳定前缀按模型能力适配显式断点与自动前缀缓存，较前缀扰动对照单任务降本 72.1% | `keeper/call_efficiency/cache.py`、`keeper/call_efficiency/runtime.py`、`keeper/token_wise/cache_optimizer.py` |
| **4** | **自主修复与反馈闭环** | 多任务同目录改代码会串写，自测易作弊——双 Git Worktree 隔离修改与干净基线验收，失败日志回灌原 Worker 迭代修复 | `keeper/orchestrator/worker/worktree_isolation.py`、`keeper/orchestrator/worker/pool.py` |
| **5** | **异步调度与异常治理** | 后台修码容易卡死前台问答、工具全串行慢、无人值守怕崩溃与死循环——异步事件循环做串行队列与前后台隔离、读写切批、SQLite WAL 崩溃恢复、Watchdog 熔断 | `keeper/spine/scheduler.py`、`keeper/agent/tools/execution.py`、`keeper/orchestrator/watchdog.py`、`keeper/orchestrator/store.py` |
| **6** | **Eval Harness 与全链路 Tracing** | 改优化不能凭感觉，也不能省 Token 却掉通过率——质量门控拦负优化、37 事件 6 场景四架构对照、脱敏 Tracing 与可视化看板回溯上下文/耗时/缓存用量 | `benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/claims.py`、`keeper/tracing/` |

---

## 4. 新手学完自检清单（打勾过关）

读完对应模块后，合上电脑试着把下面 9 件事用自己的话讲出来，能讲顺就说明真懂了：

- [ ] **全流程画得出来**：能徒手画出“飞书/Webhook 进来 → 前置去重鉴权 → 直通或合批给只读 Router → Worker 隔离干活 → Verifier 干净基线重测 → 人工审批交付”的完整路线。
- [ ] **说得清为什么拆两层**：能用大白话讲清为什么不把所有任务塞进一个会话（会串台、入口有写权限容易被提示词注入、修代码卡死普通问答）。
- [ ] **讲得透去重、合批、直通和退回**：能说明为什么去重放话题锁外、为什么不同权限绝不混批、老话题如何直通省路由、超范围插话如何单次退回重鉴权。
- [ ] **讲得清两阶段上下文与静/动分层**：能说清为什么静态规则放前缀保缓存、动态工单约束放尾部防遗忘与冲突，以及单条长输出头尾截断、超阈值归档压缩、成对裁剪工具调用链三个时机。
- [ ] **讲得清多厂商 Prompt Cache 适配**：能区分服务端 KV Cache 与应用层适配职责，讲清 Anthropic 显式 4 断点累计覆盖范围与 DeepSeek 自动前缀缓存（504 次配对较前缀扰动降本 72.1%）。
- [ ] **讲得清双 Worktree 与反馈修复**：能说清为什么另开干净 Git Worktree 重放补丁跑回归验收，没过时怎么把裁剪后的报错回灌原 Worker 迭代修复。
- [ ] **讲得清工具读写切批与 Watchdog 熔断**：能说清“安全读并行、写串行”的保序切批规则，以及 Watchdog 盯的硬故障和跑偏熔断（调用循环、越界修改、验收停滞）。
- [ ] **讲得清 SQLite WAL 与崩溃恢复**：能说清单仓轻量定位为什么选 SQLite WAL，以及进程崩了重启怎么幂等接管中断任务。
- [ ] **讲得清评测门控、Tracing 与实验边界**：能讲出质量门控怎么拦住省 92.9% 工具定义但掉通过率的负优化、Tracing 看板怎么回溯排障，并主动说清离线脚本对照与真实线上模型的边界。

---

## 5. 手把手源码阅读路线图

| 主题 | 你将看到什么实际代码 | 建议先打开的文件 | 预计时间 | 读完应该能答出的问题 |
| :--- | :--- | :--- | :---: | :--- |
| **1. 程序总入口** | 服务启动时拉起了哪些后台任务、飞书和 Webhook 怎么接进来 | `keeper/orchestrator/service.py` | 20 分钟 | 启动 `keeper start` 后，背后同时跑着哪几个异步任务？ |
| **2. 准入策略门禁与事件总线** | 锁外幂等去重、防自回声、RBAC 鉴权、同权限合批、订阅直通与退回重路由 | `keeper/orchestrator/pipeline/admission.py`、`keeper/orchestrator/pipeline/policy.py`、`keeper/orchestrator/pipeline/bus.py` | 40 分钟 | 平台重推同一条 Webhook 为什么不会卡住？14 条连发消息怎么合成 1 次路由？ |
| **3. 只读路由层 Router** | 只读工具集、全局活跃工单摘要、跨渠道授权续接 | `keeper/orchestrator/router.py` | 35 分钟 | Router 为什么绝对改不了代码？GitHub 维护者留言怎么安全接上飞书里建的工单？ |
| **4. 隔离执行层 Worker 与工单级约束状态** | 约束变更撤销、每轮增量注入、末轮防丢双防线、版本化长成果与验证重试 | `keeper/orchestrator/worker/context.py`、`keeper/orchestrator/worker/pool.py`、`keeper/agent/loop/main.py` | 50 分钟 | 用户中途改口把 Python 3.12 改成 3.11，模型怎么知道听新的不听旧的？ |
| **5. 双 Worktree 修改与干净基线验收** | 修复工作树、补丁快照与 SHA-256 指纹、干净基线临时验收树与失败回灌 | `keeper/orchestrator/worker/worktree_isolation.py` | 25 分钟 | 多任务同时改代码为什么不串写？模型新建的文件怎么防漏进补丁？ |
| **6. 异步并发、Watchdog 与 SQLite WAL** | 单工单串行队列、前后台独立并发池、Watchdog 熔断规则、SQLite WAL 崩溃恢复 | `keeper/spine/scheduler.py`、`keeper/orchestrator/watchdog.py`、`keeper/orchestrator/store.py` | 35 分钟 | Watchdog 怎么分清“正常多读几个文件”和“调用死循环”？崩溃重启怎么防重复派单？ |
| **7. 两阶段上下文、多厂商缓存与工具并行** | 两阶段组装、预算归档与成对裁剪、头尾截断、显式/自动缓存适配、读写切批 | `keeper/context_engine/assembler.py`、`keeper/context_engine/history_trimmer.py`、`keeper/call_efficiency/cache.py`、`keeper/agent/tools/execution.py` | 40 分钟 | 为什么静态规则放前缀、动态约束放尾部？显式 4 断点与自动前缀缓存怎么统一适配？ |
| **8. Eval Harness 与全链路 Tracing 看板** | 四组架构 37 事件公平对照、质量门控拦截负优化、脱敏 Tracing 与本地可视化看板 | `benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/claims.py`、`keeper/tracing/trace.py`、`keeper/tracing/viewer/server.js` | 40 分钟 | 怎么保证四组架构对照公平？为什么拦截省 92.9% 工具定义但掉点的策略？看板怎么回溯缓存与耗时？ |

---

## 6. 对标最终简历的 6 个核心原理白话拆解

### 原理 1（对应简历第 1 条）：只读 Router + 隔离 Worker + 订阅直通与单次退回
- **遇到什么问题**：把所有群消息塞进一个聊天框，任务 A 的报错会污染任务 B，而且直接看外部消息的入口如果能改代码，一句恶意评论就能把它带偏；但如果拆成两层后每条追问都让 Router 重判一次，又慢又费钱。
- **Keeper 怎么做**：前置锁外去重与 RBAC 鉴权；Router 只负责建单、查单和跨渠道授权续接，压根不给它改文件和跑命令的工具；每个任务分一个独立隔离会话的 Worker。第一次分完单就在数据库记下活跃话题订阅，后面同话题追问直接跳过 Router 找原 Worker，突发连发按同权限合批；如果有人在原话题突然聊了个超范围新问题，Worker 调工具退回总线重走鉴权重路由（最多退 1 次防止来回踢皮球）。
- **源码落点**：`keeper/orchestrator/pipeline/bus.py`、`keeper/orchestrator/router.py`、`keeper/orchestrator/worker/context.py`。

### 原理 2（对应简历第 2 条）：两阶段组装 + 归档/成对裁剪/头尾截断 + 工单级约束状态
- **遇到什么问题**：多轮修代码很容易发生四件事——单条测试日志几万字撑爆窗口、裁剪历史时劈开工具调用和返回报 400、聊到后期忘掉早期限制、用户中途改口导致新旧要求打架。
- **Keeper 怎么做**：遵循**“同一工单内静/动分层”**——两阶段组装先并发构建稳定前缀并把动态时间/渠道剥离到当轮用户消息（落盘前移除），再扣除预留输出、工具定义和系统前缀算出精确历史余额；单条工具长输出在入场前直接纯代码 50% 头尾截断，总历史达到预算阈值（默认配置 60% / 通用预算模型 75%）触发无损归档与工作摘要，并用确定性裁剪器整组成对删工具调用组防报 400；动态需求与改口独立存进 SQLite **工单级约束状态**，支持显式变更撤销与每轮尾部增量注入（不击穿前面前缀缓存），配套末轮双防线防漏追问。
- **源码落点**：`keeper/context_engine/assembler.py`、`keeper/context_engine/history_trimmer.py`、`keeper/sandbox/interfaces.py`、`keeper/orchestrator/worker/context.py`、`keeper/agent/loop/main.py`。

### 原理 3（对应简历第 3 条）：基于稳定前缀的多厂商 Prompt Cache 优化
- **遇到什么问题**：多轮工具循环每轮都要重发几千上万 Token 的工具说明书、系统设定与前几轮历史，全价重算成本极高；且不同模型厂商对缓存的协议要求不同（有的要显式打断点，有的自动前缀匹配，混传字段会报错）。
- **Keeper 怎么做**：先靠原理 2 保住跨轮不变的稳定前缀与尾部只追加；再在统一模型调用层按模型能力表自动适配——对 Anthropic 系自动放置最多 4 个显式滚动断点（工具末尾、系统末尾、倒数第 2 条、最后 1 条，各自累计覆盖从头到该处的前缀），对 DeepSeek / OpenAI 系自动剥离断点字段直接吃满服务端自动前缀缓存，不支持则透传。
- **源码落点**：`keeper/call_efficiency/cache.py`、`keeper/call_efficiency/runtime.py`、`keeper/token_wise/cache_optimizer.py`。

### 原理 4（对应简历第 4 条）：双 Git Worktree 隔离修改与干净基线反馈修复
- **遇到什么问题**：多个修码任务共用一个文件夹会互相覆盖；而且让修改代码的 Agent 自己跑测试并汇报“通过了”，它可能顺手改松断言、靠目录遗留脏文件侥幸跑绿，或者空改口头报通过。
- **Keeper 怎么做**：主仓库只读不动；每张修码单开一棵专属修复 Git Worktree 改代码；改完提取含新建文件的完整补丁并算 SHA-256 指纹（空补丁直接拦住）；再基于同一基准提交另开一棵**全新干净的临时验收 Worktree** 重放补丁跑配置好的回归测试。测试挂了就把裁剪后的报错回灌原 Worker 驱动迭代修复；测试全绿默认停在待审批，审批前复算指纹防篡改，只建 PR 不自动合并。
- **源码落点**：`keeper/orchestrator/worker/worktree_isolation.py`、`keeper/orchestrator/worker/pool.py`。

### 原理 5（对应简历第 5 条）：异步并发调度 + 工具读写切批 + SQLite WAL 与 Watchdog
- **遇到什么问题**：后台修代码跑几分钟容易卡死前台普通问答；一轮多个工具全串行慢、全并发会写乱文件；无人值守怕调用死循环、越界改文件或进程崩了丢进度。
- **Keeper 怎么做**：通过异步事件循环给每张工单配独立串行队列，并拆分前台问答池与后台修码池（默认上限 3，互不借槽）；工具按副作用分级切批，连续安全读并行、写/命令串行保序（8 路读 `185.3→51.5ms`）；状态与心跳短事务落盘 SQLite WAL，重启自动幂等接管中断任务；独立 Watchdog 监控硬故障与调用循环、越界修改、验收停滞三类跑偏并即时熔断。
- **源码落点**：`keeper/spine/scheduler.py`、`keeper/agent/tools/execution.py`、`keeper/orchestrator/store.py`、`keeper/orchestrator/watchdog.py`。

### 原理 6（对应简历第 6 条）：Eval Harness 质量门控 + 四架构对照 + 全链路 Tracing 看板
- **遇到什么问题**：改 Agent 容易只看省 Token 却偷偷把成功率拉垮；且模型答错或变慢时，靠裸文本日志极难分清是上下文拼错了、缓存失效了、还是哪个工具卡住了。
- **Keeper 怎么做**：搭建可复现离线 Eval Harness 与质量门控（失败试验计入分母、通过率不降才允许宣称省钱有效，借此拦截省 92.9% 工具定义 Token 但掉通过率的渐进式工具披露）；在 37 条交错事件、6 类复合场景下对四组架构做同负载公平对照；同时落地进程内全链路脱敏 Tracing 与本地可视化看板（`keeper tracing`），支持按会话回溯每轮上下文组装、工具耗时与缓存读写用量，额外开销 P95 仅 2.25ms。
- **源码落点**：`benchmarks/keeperbench/packs/orchestrator/e2e_comparison.py`、`benchmarks/keeperbench/claims.py`、`keeper/tracing/trace.py`、`keeper/tracing/viewer/server.js`。

---

## 7. 5 个“为什么这么选、不选别的”关键决定

| 遇到了什么选择题 | 另一个常见做法 | Keeper 的选择 | 为什么这么选（大白话） |
| :--- | :--- | :--- | :--- |
| **数据存哪里** | 直接上 Redis + PostgreSQL | **单机 SQLite WAL** | Keeper 定位是单个开源仓库轻量自托管，同时修代码最多也就 3 个，慢的是调大模型和跑测试，不是存数据。SQLite 零安装、一个本地事务就能保证工单和消息状态不乱。 |
| **老话题追问怎么分流** | 每条消息都重新问一遍 Router | **订阅直通 + 允许退回 1 次** | 老话题每轮都问 Router 又贵又慢；直接找原 Worker 省下 71.4% 路由调用，万一聊歪了让 Worker 退回一次重新查权限分单，限 1 次防来回踢皮球。 |
| **去重放锁里面还是外面** | 先加话题锁，再在锁里查重 | **先在锁外靠数据库唯一键去重** | 如果第一条消息正在锁里慢吞吞路由，平台超时重推同一条消息，放锁里会把重试请求一直卡到超时；放锁外靠数据库唯一约束毫秒级挡掉重复。 |
| **代码改完怎么验** | 信 Worker 自己跑测试的结果 | **另开干净 Worktree 重放补丁再测** | 多花一点创建临时目录和跑单测的时间，但能 100% 拦住空补丁、依赖脏文件和乱改环境导致的假通过。 |
| **怎么防 Agent 死循环跑偏** | 每走一步都调另一个大模型当裁判 | **先用 0 成本确定性规则盯，留异步钩子** | 每步再调一次大模型裁判，成本和延迟直接翻倍，裁判自己也会误判；先用重复动作计数、目录越界、连续重测无变化这三条硬规则 0 成本拦住高频坑。 |

---

## 8. 自己动手复现实验与证据边界（坦诚说明）

### 仓库里已经跑通、一键可复现的离线验证（无需模型 API Key）
- **全仓自动化测试**：本地 `pytest` 共 **532 项测试全部通过**，`ruff check .` 0 告警。
- **四项编排专项实验**（`python -m benchmarks.keeperbench.packs.orchestrator.experiments --output .keeper/evidence/keeperbench-orchestrator/report.json`）：
  - 准入与权限：2,000 条消息（含 200 条重复），重复丢弃、过滤机器人自回声、越权拦截均为 **100%**；观察模式 0 误触发且 800/800 留审计记录；
  - 订阅直通对比：20 个话题 × 6 轮，Router 调用从 **120 次降到 20 次（-83.3%）**，模拟分发耗时降 **68.2%**；
  - 多目录隔离与独立重测：6 个并发修码任务（真实 Git + `unittest`，3 个正常修、2 个故意改错、1 个空改动），3 个就绪、**2 错 1 空全部拦住（100%）**，主目录干净，0 串写、0 临时目录残留；
  - 监控熔断与崩溃恢复：3 类故障注入 100% 拦截，模拟崩溃重启后 **5/5** 个进行中工单全部找回不丢不重。
- **四臂 6 场景同场对比**（`python -m benchmarks.keeperbench.packs.orchestrator.e2e_comparison --output .keeper/evidence/keeperbench-orchestrator/e2e-comparison.json`）：
  - 同一份 Git 代码 + 同一组 37 条交错消息：单会话 Agent **1/6**、无护栏直通（模拟旧版直通） **1/6**、每条都过 Router **5/6**、完整 Keeper **6/6**；
  - 对比每条都过 Router：Router 调用 **35 → 10（-71.4%）**、每成功任务发给人的打扰消息 **10.60 → 4.67（-56.0%）**、模拟总 Token **122,622 → 94,016（-23.3%）**，14 条连发合并为 1 次路由，1,224 字长草稿完整交付，5 次“收到/好的”纯确认 0 刷屏。
- **底座性能与省钱微基准**：
  - 8 个并发只读工具中位耗时 **185.3ms → 51.5ms（-72.2%）**；
  - 36 组配对、504 次真实 DeepSeek API 调用下，稳定前缀较前缀扰动对照让单次验收成功任务估算成本下降 **72.1%**（同时代码层统一适配 Anthropic 显式 4 断点与自动前缀缓存）；
  - 1,000 组配对测得全链路脱敏 Tracing 的 P95 额外耗时仅 **2.25ms**（每回合存约 25 KiB），可通过 `keeper tracing` 打开本地可视化看板回溯上下文、工具耗时与缓存用量。

### 尚未实测、面试要坦诚说明的边界（`待测`）
- **真实大模型跑真实开源 Issue 的端到端对比（`待测`）**：上面的四臂 6 场景和 6 路并发实验，用的是**脚本化假模型 + 真实 Git 和单测**（实验报告里也明确标注不能直接外推成线上结论）。它证明的是“编排、上下文、隔离、恢复这套工程代码本身没漏洞”，不能吹成“线上真实大模型的修 Bug 成功率”。
- **真实飞书群 + 真实 GitHub 仓库联调留档（`待测`）**：建议面试前自己在测试仓库和测试群里亲手跑通 1 次完整流程（提 Bug → 改口 → 独立测试通过 → 审批建真实 PR），截一张 Tracing 时间线图备用，面试聊起来更有底气。
