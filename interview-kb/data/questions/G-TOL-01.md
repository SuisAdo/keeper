---
id: G-TOL-01
tier1: general
project_id: null
module: 06-tool-calling
subtopic: JSON Schema 设计避坑、参数纠错、错误码分层与防重试雪崩
qtype: 工程实践题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
- note_id: XHS-002
  company: 美团
  role: Agent开发
  round: 一面
  original_phrasing: "用户输入不完整的信息，系统如何校验、补全参数并继续执行？哪些参数必须用户确认？"
- note_id: XHS-006
  company: 字节跳动
  role: Agent开发
  round: 一面
  original_phrasing: "工具参数由模型结合上下文生成，如何提高参数和调用结果的可靠性？"
- note_id: XHS-009
  company: 美团
  role: Agent开发
  round: 一面
  original_phrasing: "你给 Agent 设计了哪些工具？"
- note_id: XHS-014
  company: 快手
  role: Agent岗
  round: 一面
  original_phrasing: "工具调用要不要固定 schema / JSON；"
- note_id: XHS-015
  company: 快手
  role: Agent研发
  round: 一面
  original_phrasing: "工具调用失败处理策略？"
- note_id: XHS-029
  company: 小米
  role: 全栈开发（Agent方向）
  round: 未知
  original_phrasing: "如果 Agent 输出 JSON 格式不稳定，怎么校验？Schema 怎么设计？"
- note_id: XHS-035
  company: 联想
  role: AI Agent开发
  round: 二面（技术主管面）
  original_phrasing: "工具调用失败怎么处理？遇到模型反复调用同一个工具、参数一直错的情况怎么定位、怎么改？追问：重试最多放几次？重试会不会引发雪崩？参数校验是模型侧做还是代码层提前拦截？"
- note_id: XHS-037
  company: 月之暗面（Kimi）
  role: Agent开发
  round: 一面
  original_phrasing: "模型为什么选了这个工具？Schema 谁定义的？错误码怎么返回、返回给谁？"
chains:
- chain-tool-mcp-skill
keeper_status: 已实现
keeper_refs:
- path: keeper/agent/tools/base.py
  note: 统一 Tool Schema 定义与参数校验基类
- path: keeper/agent/tools/registry.py
  note: 统一工具注册、执行拦截、异常回灌与并发控制
- path: keeper/agent/tools/execution.py
  note: ToolEffect 副作用分类与并发安全声明
tags:
- Function Calling
- JSON Schema
- 参数校验
- 错误码分层
- 防重试雪崩
title: "Function Calling 的 JSON Schema 设计有哪些坑？如何提升参数生成准确率、区分错误码消费方并防止工具失败重试雪崩？"
oral_script: |-
  工具调用是 Agent 最容易翻车的环节，面试官连环追问通常聚焦在四件事：**Schema 怎么写不坑模型、参数校验在哪一层做、错误码给谁看、以及失败重试怎么防雪崩**。

  第一，**JSON Schema 设计的五大常见坑与规范**：
  - 坑 1 是直接把后端几百个字段的 RPC DTO 裸透给模型——嵌套过深、出现 `anyOf/oneOf` 复杂联合类型、用模糊字段名（如 `type: int` 却不写枚举含义），模型必填错；
  - 坑 2 是描述不清导致工具之间职责重叠（比如同时给 `search_doc` 和 `query_wiki` 却没写清适用边界），模型选工具随机飘；
  - 坑 3 是让模型凭空生成“它本来就没有的系统内部 ID”（如 `tenant_id`、`user_id`、`csrf_token`），这类身份与安全字段绝不能放进 Schema 让模型填，必须由 **Runtime 从会话上下文自动注入**；
  - 提升准确率的核心手段：保持 Schema **扁平化**、多用 `enum` + 具体示例（如 `ISO-8601: 2026-05-01`）、把“何时用/何时不用”写进 `description`、开启原生 Structured Outputs（Strict Schema / 约束解码），并在关键写工具里加必填的 `confirm_reason` 字段强迫模型先自检。

  第二，**参数校验必须在代码层提前硬拦截，绝不能只指望模型自觉**。分为三层：先用 JSON Schema / Pydantic / Bean Validation 拦类型和缺失；再做业务规则校验（如金额上限、路径是否越界、日期区间合法）；若缺失的是**业务必填且不可推断的槽位**（如转账收款人、机票舱位）或涉及高危写操作，不要瞎猜默认值，直接走 `ask_user` 反问用户补齐并二次确认。

  第三，**错误码必须按消费方分层（回应 Kimi 高频追问）**：工具失败的错误码有**三个不同消费方**——
  - **给模型看（Actionable Error）**：剥离内部堆栈和敏感配置，转译成清晰可执行的纠错指令（如 `INVALID_PARAM: start_date 必须早于 end_date，当前传入 2026-05-10 > 2026-05-01，请修正后重试`）；
  - **给后端 Runtime 看（Control Code）**：标准枚举 `RETRYABLE_TRANSIENT / FIXABLE_BY_MODEL / NON_RETRYABLE_FATAL / PERMISSION_DENIED / NEED_USER_INPUT`，决定是否自动退避重试、回灌模型还是直接熔断；
  - **给终端用户与运维看**：用户看到友好降级文案，运维通过 `trace_id` 看到原始 HTTP 状态码与完整堆栈。

  第四，**防止工具失败重试雪崩**：把重试拆成“网络层瞬态重试”和“模型层语义纠错”两层独立计数——下游超时走**有上限（≤2次）+ 指数退避带抖动（Jitter）+ 断路器（Circuit Breaker）**；模型参数连错设**单工具连败上限（如连续 2~3 次同错直接熔断该工具或切换澄清）**，同时配合全局步数/Token 预算与外部写接口幂等键，彻底杜绝“下游一慢 → 千个 Agent 狂重试 → 打死整个微服务”的雪崩。
---

### 一、考察点

1. **Schema 面向模型设计能力**：是否意识到 **Tool Schema 本质上是写给模型看的“接口文档 + 约束语法”**，而不是后端数据库表或微服务 DTO 的直接透传。
2. **校验与补全边界意识**：能否清楚区分“Runtime 自动注入字段”“模型自纠错字段”和“必须向用户反问确认字段”。
3. **分布式高可用与错误分层功底**：能否清晰拆解错误码的三大消费方（LLM / Runtime / 运维与用户），以及如何用“指数退避 + Jitter + 熔断器 + 连败计数上限”防止重试雪崩。

---

### 二、核心概念与设计动机

线上大量“模型变蠢、工具总调错”的案例，排查到最后 **70% 以上不是模型弱，而是 Tool Schema 设计糟糕或错误处理反人类**：

1. **直接透传内部 RPC/OpenAPI 文档**：一个内部订单接口有 35 个可选参数和 4 层嵌套对象，模型注意力被稀释，还经常把 `user_id` 编造错引发越权风险。
2. **报错信息不可消费**：工具直接把 Java 200 行 `NullPointerException` 堆栈或裸 `{"code": -1, "msg": "error"}` 吐给模型，模型完全不知道自己错在哪，于是拿一模一样的参数连调 5 次直到撞 `max_steps`。
3. **无节制重试引发级联雪崩**：下游搜索服务响应变慢超时，外层 HTTP Client 重试 3 次、Agent Loop 又让模型再试 3 次，放大倍数高达 `3 × 3 = 9` 倍流量，瞬间把下游打挂。

---

### 三、底层实现原理

生产级 Function Calling 的完整拦截、错误分层与防雪崩链路如下：

```mermaid
flowchart TD
    LLM["LLM 生成 ToolCall (name + JSON args)"] --> Parse{"1. 语法与严格 Schema 校验\n(代码层硬拦截, 0 副作用)"}
    Parse -- "JSON 畸形 / 缺必填 / 枚举非法" --> ModelFix{"同类参数连错 < 2次?"}
    ModelFix -- "是" --> ErrLLM1["返回 FIXABLE_BY_MODEL 精确纠错提示"] --> LLM
    ModelFix -- "否" --> AskUser["熔断该工具尝试 -> 转 ask_user 向用户澄清"]

    Parse -- "通过" --> Inject["2. Runtime 上下文自动注入\n(tenant_id / user_id / idempotency_key)"]
    Inject --> Perm{"3. 权限白名单 & 高危审批校验"}
    Perm -- "越权 / 拒绝" --> ErrPerm["返回 PERMISSION_DENIED (禁止重试)"] --> LLM
    Perm -- "需用户确认" --> HITL["挂起审批卡片等待确认"]

    Perm -- "放行" --> CB{"4. 下游断路器 Circuit Breaker"}
    CB -- "OPEN (已熔断)" --> FastFail["快速失败 NON_RETRYABLE (防雪崩)"] --> LLM
    CB -- "CLOSED / HALF-OPEN" --> Exec["5. 执行工具 (超时 + 瞬态退避 <=2次)"]

    Exec -- "成功" --> Trunc["脱敏 + 头尾截断 -> 回灌 LLM"]
    Exec -- "失败" --> Classify["6. 错误码三分流"]
    Classify --> ToRuntime["Runtime 控制码: 计入熔断器/重试配额"]
    Classify --> ToLLM["LLM 可消费摘要: 原因 + 可行替代动作"]
    Classify --> ToOps["Trace/Log: 原始堆栈 + HTTP 状态 + 耗时"]
```

**为什么模型会“选错工具”？三大根因与排查定位**：
1. **工具边界重叠**：两个工具描述相似（如 `get_order` 与 `search_order_list`），模型无法决策 → **解法**：合并正交能力，或在 `description` 中显式写 `Use when ...; Do NOT use when ...`；
2. **参数语义与上下文不对齐**：用户说“查上周订单”，Schema 要求 `start_ts` 为毫秒时间戳，模型容易算错时区 → **解法**：接口适配层接受直观的 `ISO-8601 日期`（甚至支持 `relative_range: last_7_days`），把脏活交给确定性代码做转换；
3. **工具数量过多导致注意力稀释**：单次注入 >30~50 个复杂 Schema → **解法**：按角色子域隔离工具集或启用渐进披露（见 `K-17`）。

---

### 四、具体业务实例推演

对比 **反面 Schema** 与 **生产级 Schema**（场景：企业财务/差旅退款工具）：

**反面设计（极易翻车）**：
```json
{
  "name": "order_op",
  "description": "操作订单",
  "parameters": {
    "type": "object",
    "properties": {
      "uid": { "type": "integer" },
      "opType": { "type": "integer", "description": "操作类型" },
      "oid": { "type": "string" },
      "amt": { "type": "number" },
      "ext": { "type": "object" }
    }
  }
}
```
*问题清单*：把查/改/退揉进一个 `order_op` 导致权限无法隔离；让模型自己填 `uid` 存在越权注入风险；`opType` 没有 `enum` 说明模型只能瞎猜 `1/2/3`；`amt` 没写清单位是元还是分（经典资损大坑！）。

**生产级设计（清晰、正交、零越权）**：
```json
{
  "name": "apply_flight_refund",
  "description": "为已确认的机票订单发起退款申请。仅在已调用 query_order 核实订单号且已告知用户手续费后调用；不可用于酒店退款。",
  "parameters": {
    "type": "object",
    "additionalProperties": false,
    "required": ["order_no", "refund_reason", "confirmed_fee_yuan"],
    "properties": {
      "order_no": {
        "type": "string",
        "pattern": "^FLT-[0-9]{8}$",
        "description": "机票订单号，必须来自 query_order 返回值，格式如 FLT-20260501"
      },
      "refund_reason": {
        "type": "string",
        "enum": ["USER_PLAN_CHANGE", "FLIGHT_DELAY", "DUPLICATE_ORDER"],
        "description": "退款原因枚举"
      },
      "confirmed_fee_yuan": {
        "type": "number",
        "minimum": 0,
        "description": "单位：人民币元（非分）。必须与 calc_refund_fee 返回值一致"
      }
    }
  }
}
```
*亮点*：`uid / tenant_id / idempotency_key` 由 Runtime 自动注入；单位写死“人民币元”；用正则、枚举与 `additionalProperties: false` 从源头掐死参数幻觉；且把只读查询与高危写操作拆分，权限管控清晰。

---

### 五、方案对比与设计取舍

| 维度 | 传统微服务 API 设计 | 面向 Agent 的 Tool Schema 设计 |
| :--- | :--- | :--- |
| **调用者特征** | 确定性前端/后端代码，严格按文档编译 | 概率模型，依赖自然语言语义与局部上下文推理 |
| **参数粒度** | 追求通用大接口、多层嵌套 DTO、魔法数字码 | **高内聚、扁平化、强语义 `enum`、明确单位与格式示例** |
| **身份/安全参数** | 常作为显式参数传递 | **严禁暴露给模型，必须由 Runtime 从鉴权态硬注入** |
| **错误返回格式** | 面向程序判定的数字码 + 内部异常堆栈 | **三层分流**：控制枚举给 Runtime、可纠错自然语言给 LLM、完整堆栈进 Trace |
| **重试策略** | 固定次数网络重试 | **区分瞬态故障（退避+熔断）与模型参数错误（连败计数上限+降级澄清）** |

---

### 六、工程实现

下面用 Java 实现 **Tool 调用拦截器（Schema 硬校验 + 错误三分类 + 连败熔断 + 防雪崩退避）**：

```java
public class GuardedToolDispatcher {
    public enum ErrorCategory {
        FIXABLE_BY_MODEL,   // 参数格式/业务约束错：喂回清晰纠错提示，单工具上限 2 次
        RETRYABLE_TRANSIENT,// 下游超时/503：Runtime 有限退避重试 + 触发熔断计数
        PERMISSION_DENIED,  // 越权/高危拦截：绝不重试，告知模型改方案或转人工
        NON_RETRYABLE_FATAL // 业务硬失败/断路器已打开：快速失败
    }

    public ToolObservation dispatch(RunContext ctx, ToolInvocation call) {
        // 1. 代码层前置硬校验（JSON Schema + 业务规则，零外部副作用）
        List<String> schemaErrors = schemaValidator.validate(call.toolName(), call.args());
        if (!schemaErrors.isEmpty()) {
            int consec = ctx.incrementConsecutiveParamError(call.toolName());
            if (consec >= 2) {
                return ToolObservation.fail(call.callId(), ErrorCategory.NON_RETRYABLE_FATAL,
                    "工具 " + call.toolName() + " 连续 2 次参数校验失败，已停止自动重试，请直接向用户确认缺失信息。");
            }
            return ToolObservation.fail(call.callId(), ErrorCategory.FIXABLE_BY_MODEL,
                "参数校验失败（未执行外部调用），请按以下要求修正：" + String.join("; ", schemaErrors));
        }

        // 2. 检查微服务级断路器（防止全局高并发重试雪崩）
        CircuitBreaker cb = circuitBreakerRegistry.get(call.toolName());
        if (!cb.tryAcquirePermission()) {
            return ToolObservation.fail(call.callId(), ErrorCategory.NON_RETRYABLE_FATAL,
                "下游服务 " + call.toolName() + " 当前处于过载熔断状态，请勿重复调用，直接向用户说明稍后再试。");
        }

        // 3. 注入不可篡改的鉴权上下文与幂等键，执行（含上限 <=2 次的带抖动瞬态重试）
        EnrichedCall enriched = call.withSystemContext(ctx.tenantId(), ctx.userId(), buildIdempotencyKey(ctx, call));
        try {
            String raw = retryWithJitter(enriched, /*maxRetries=*/ 2);
            cb.onSuccess();
            ctx.resetConsecutiveParamError(call.toolName());
            return ToolObservation.success(call.callId(), outputTruncator.headTail(raw));
        } catch (TransientTimeoutException ex) {
            cb.onFailure();
            traceLogger.error("trace={} tool={} raw={}", ctx.traceId(), call.toolName(), ex.getMessage(), ex);
            return ToolObservation.fail(call.callId(), ErrorCategory.RETRYABLE_TRANSIENT,
                "下游接口超时（已自动重试 2 次仍失败），请切换备用数据源或向用户说明暂不可用，切勿立即死循环重试。");
        }
    }
}
```

---

### 七、容易混淆的知识点与避坑

1. **避坑一：同时开启“模型侧自主重试” + “HTTP 客户端重试” + “MQ 消费重试”，层层相乘引发雪崩**
   - **正确做法**：明确**重试归属唯一层**——网络瞬态超时由 Runtime 底层做上限 1~2 次带 Jitter 退避，失败后给模型返回“已重试仍不可用，勿再重复调用”的明确信号；同时给每条任务配全局工具调用预算（Budget Cap）。
2. **避坑二：对非幂等写接口（下单、扣款、发消息）超时后直接自动重试**
   - **后果**：请求其实已经在下游执行成功，只是回包超时，自动重试导致双倍扣款或重复下单。
   - **正确做法**：**无幂等键的写工具严禁自动重试**；有幂等键的写工具必须带同一 `idempotency_key` 重试或先反查状态。
3. **避坑三：为了追求“完全自动化”，缺关键业务参数时让模型自己脑补默认值**
   - **后果**：用户说“帮我订张明天去北京的机票”，模型自己默认选了头等舱或最早 6 点航班。
   - **正确做法**：区分**可安全默认参数**（如 `page_size=20`）与**强业务意图参数**（金额、时间、收件人、舱位、删除目标），后者缺失必须强制反问用户确认。

---

### 八、连续追问与延伸

1. **追问 1**：工具越来越多（50 个 → 500 个）时，Schema 把上下文撑爆、模型选不准还打穿 Prompt Cache 怎么办？（→ 详见 `K-17`）
2. **追问 2**：工具返回数据量特别大（比如一次单测或查询吐出 5 万字日志），怎么分层截断不丢关键信息？（→ 详见 `K-18`）
3. **追问 3**：Skill 和 Function Calling、MCP、RAG 到底是什么关系？渐进式披露怎么落地？（→ 详见 `G-TOL-02`、`G-MCP-01`）
