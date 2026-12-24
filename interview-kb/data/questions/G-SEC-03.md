---
id: G-SEC-03
tier1: general
project_id: null
module: 12-reliability-security
subtopic: Human-in-the-Loop 关键节点与产物查看编辑确认发布状态机
qtype: 工程实践题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-002
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: 最终产出的报告只是文本，是否会执行真实测试？哪些环节需要人工确认？
  - note_id: XHS-013
    company: 快手
    role: AI应用开发
    round: 一面
    original_phrasing: 你这个 workflow 里哪些地方需要人工干预？
  - note_id: XHS-024
    company: 小红书
    role: 日常研发偏后端（Coding Agent + 后端）
    round: 一面
    original_phrasing: Agent 是完全自动执行的吗？人工在什么阶段介入？
  - note_id: XHS-037
    company: 月之暗面（Kimi）
    role: Agent开发
    round: 一面
    original_phrasing: 结果给用户看、编辑、确认、发布这三步你怎么设计？
chains: []
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - Human-in-the-Loop
  - 状态机
  - 审批流
  - 产物版本控制
  - 乐观锁
title: Agent 系统中 Human-in-the-Loop（人工介入）应设计在哪些关键节点？产物查看、编辑、确认与发布的状态机怎么实现？
oral_script: |
  在生产级 Agent 里，**完全放手全自动**会带来不可控的线上事故，而**每一步都弹窗问人**又会把用户烦死、丧失自动化价值。所以 Human-in-the-Loop（HITL）的核心不是“处处拦人”，而是按**风险可逆性与不确定性**精准设卡，聚焦四个关键介入节点：

  第一是**需求歧义与高成本执行前的方案确认（Plan Approval）**：当任务目标模糊、有多个合理方向，或即将启动耗时/高成本的多步执行（比如改 10 个核心文件、批量建 50 个测试用例）前，先输出简洁计划让用户拍板，避免跑偏白干；
  第二是**不可逆外部副作用门控（Action Gate）**：凡是涉及写生产库、删文件、发对外通知、提 PR / 合并代码、支付退款等动作，在 Pre-tool 阶段强制挂起等待人工审批；
  第三是**异常阻塞与低置信兜底（Exception Escalation）**：比如循环熔断、工具权限不足、关键数据矛盾或评估分低于置信阈值时，保留现场移交人工而不是硬猜乱做；
  第四是**最终产物的审阅、编辑、确认与发布（Artifact Review & Publish）**。

  针对面试官高频追问的**“产物给用户看 → 编辑 → 确认 → 发布”怎么设计状态机**，工程上绝不能把状态全挂在内存协程里干等（人可能 3 小时后才来点确认，服务早就重启了），而必须做成**持久化的“产物版本表 + 状态机 + 乐观锁”**：
  - 核心状态流转是：`GENERATING → DRAFT_READY（可查看预览/Diff）→ USER_EDITING（用户在线改内容或提修改意见让 Agent 局部重修）→ APPROVED（确认锁版）→ PUBLISHING（幂等执行外部发布）→ PUBLISHED`，中间随时支持 `REJECTED / EXPIRED / PUBLISH_FAILED（可重试）`。
  - 落地有四个关键细节：第一，**挂起零占资源**，到达 `DRAFT_READY` 后立刻持久化 Checkpoint 并释放 Worker 线程/协程；第二，**产物版本化与内容哈希校验**，用户编辑后生成 `v2` 并计算 `content_hash`，点“确认发布”时必须带版本号与 `content_hash` 做 CAS 校验，防止“我看的是 v1、后台并发改成了 v2 却误发了”；第三，**编辑回流上下文**，记录用户手工改动的 Diff 作为高质量反馈信号，既供后续轮次继承，也能沉淀为评测/微调数据；第四，**发布强幂等与超时回收**，对外发布接口带 `idempotency_key` 防用户连点两次重复提交，且审批单设 TTL 过期自动关闭并提醒。
---

### 一、考察点

1. **自动化与可控性的平衡感**：知道哪些环节该放手自动跑（只读探索、沙箱草稿、自动单测），哪些环节必须卡人（不可逆副作用、高歧义规划、最终对外发布）。
2. **异步长挂起架构能力**：能否把“人类小时级响应”与“服务端无状态高可用”解耦（Checkpoint 持久化 + 状态机 + 事件唤醒，而不是 `input()` 阻塞线程）。
3. **分布式一致性细节**：审阅-编辑-确认-发布链路中的**并发防篡改（版本乐观锁 + 内容摘要锁版）**、**重复点击幂等**和**人机协作回写闭环**。

---

### 二、核心概念与动机

为什么“查看 → 编辑 → 确认 → 发布”看起来像普通 CRUD，却在 Agent 系统里极易翻车？
1. **时间尺度鸿沟**：Agent 跑一步只要 3 秒，人类审阅一份代码补丁或一份业务报告可能要 20 分钟甚至隔天——如果用内存长连接死等，一次发布部署或 OOM 就会让所有待审批任务全部蒸发；
2. **TOCTOU 并发篡改（Time-of-Check to Time-of-Use）**：用户看到草稿 v1 很满意准备点确认，此时 Agent 后台某个重试任务又覆写了草稿，或者另一个协作者修改了内容，导致最终发出去的东西并不是用户刚才审阅的版本；
3. **只审不改体验割裂**：如果用户对 Agent 产出的报告 90% 满意、只想微调两句话，系统却只能“全部打回让模型重写”，不仅浪费时间，模型重生成还可能把原本对的 90% 又改坏。必须同时支持**直接手动编辑**和**自然语言局部修订（Re-prompt）**。

---

### 三、底层实现原理

#### 产物查看、编辑、确认与发布状态机

```mermaid
stateDiagram-v2
    [*] --> GENERATING: "Agent 执行生成产物"
    GENERATING --> DRAFT_READY: "生成完成 + 落盘 v1 + 释放 Worker"
    GENERATING --> FAILED: "生成异常/熔断"

    DRAFT_READY --> USER_EDITING: "用户在线手动修改"
    DRAFT_READY --> GENERATING: "用户提修改意见 (Agent 局部重修 -> v2)"
    USER_EDITING --> DRAFT_READY: "保存新版本 v(n+1) + 重算 content_hash"

    DRAFT_READY --> APPROVED: "用户校验 version & content_hash 确认锁版"
    DRAFT_READY --> REJECTED: "用户取消/驳回"
    DRAFT_READY --> EXPIRED: "超过审批 TTL 自动失效"

    APPROVED --> PUBLISHING: "携带 idempotency_key 异步触发外部发布"
    PUBLISHING --> PUBLISHED: "外部系统确认成功 + 写审计日志"
    PUBLISHING --> PUBLISH_FAILED: "下游超时/报错 (保留锁版状态)"
    PUBLISH_FAILED --> PUBLISHING: "人工点击幂等重试"

    PUBLISHED --> [*]
    REJECTED --> [*]
    EXPIRED --> [*]
```

#### 四个核心工程机制
1. **Interrupt & Resume（中断持久化与事件唤醒）**：Agent 执行到 HITL 边界时，把完整执行上下文（状态机节点、消息历史、产物版本指针）写入数据库 Checkpoint，推送待办通知（Web 卡片 / 飞书交互卡片 / 邮件），立即释放计算资源；待用户点击按钮或提交表单后，由回调 API 校验权限并向调度队列投递恢复事件。
2. **预览增强（可验证的查看）**：不要只扔给用户一大坨纯文本！Coding 场景展示 **Unified Diff + 自动化测试结果摘要**；运营/文档场景展示**结构化预览 + 引用出处高亮**；高危工具调用展示**即将执行的确切参数、影响行数与预计成本**，降低人工审阅认知负担。
3. **双轨编辑与锁版防篡改**：
   - **手动直改**：前端编辑器直接提交修改，服务端写入不可变新版本记录 `artifact_versions(version = v+1, editor = user, content_hash = sha256)`，同时记录 `human_edit_diff`；
   - **锁版确认**：确认接口强制要求前端回传用户眼下看到的 `(version, content_hash)`，数据库执行原子 CAS：`UPDATE artifacts SET status='APPROVED' WHERE id=? AND version=? AND content_hash=? AND status='DRAFT_READY'`，杜绝审改错位。
4. **发布幂等与审计闭环**：进入 `PUBLISHING` 后，使用 `idempotency_key = f"{artifact_id}:v{version}"` 调用外部发布接口（如提 PR、发邮件、写生产库），并记录完整审计链：`生成者(Agent/Model) → 编辑者(User/Diff) → 审批人(Approver/Time) → 发布回执(External ID)`。

---

### 四、实例推演

以 **“研发 Agent 自动生成代码修复补丁并提交 GitHub PR”** 为例：
1. **无需人工的阶段**：拉取 Issue、只读搜索代码、在隔离 Worktree 写修复、跑本地单元测试、在干净基线 Worktree 跑验收测试——全部自动化静默推进，绝不频繁打扰开发者。
2. **触发 HITL（`DRAFT_READY`）**：验收通过后，系统挂起任务并在飞书/Web 控制台推送卡片：展示修改文件列表、关键 Diff、测试通过率（14/14），提供四个操作按钮：`[在线微调代码]`、`[提意见让 AI 重改]`、`[确认并提 PR]`、`[放弃]`。
3. **编辑与锁版**：开发者在线把一处变量命名从 `tmp_val` 改成 `retry_delay_ms` 并保存，系统生成 `v2` 并在后台自动重跑一遍快速单测（防止人工手滑改出语法错）；随后开发者点击 `[确认并提 PR]`，请求携带 `version=2` 和 `content_hash=8f2a...`。
4. **幂等发布**：数据库 CAS 锁版成功转为 `PUBLISHING`，后端推送分支并调用 GitHub API 创建 PR，落库 `pr_url` 后置为 `PUBLISHED`；同时把开发者改名这段 Diff 作为匿名化偏好/质量样本回流到评测库。

---

### 五、方案对比

| 介入粒度策略 | 安全性 | 自动化效率 | 用户疲劳度 | 适用动作类型 |
| :--- | :--- | :--- | :--- | :--- |
| **全自动无审批（Full Auto）** | 低 | 极高 | 零 | 纯只读检索、本地沙箱草稿、自动单测验证 |
| **关键节点门控（Risk-Based HITL）** | **高** | **高** | **低** | **生产主流**：高歧义先审 Plan、写/外发动作按风险门控、最终交付审阅确认 |
| **步步审批（Step-by-Step Approval）** | 极高 | 极低 | **极高（易导致“盲点同意”疲劳）** | 仅限极高敏运维排障或安全审计模式 |
| **事后审计 + 一键回滚（Optimistic + Undo）** | 中 | 极高 | 极低 | 具备完美可逆性的低风险写操作（如建内部草稿页、打内部标签） |

> **关键洞察**：审批弹窗太多反而会**降低安全性**——用户陷入“审批疲劳（Approval Fatigue）”后，会不看内容机械连点“允许”，导致真正高危操作混过去。做好风险分层是 HITL 有效的前提。

---

### 六、工程实现

#### Java (Spring Boot + JPA/JDBC 思路)：基于版本与内容哈希乐观锁的产物审阅发布状态机

```java
public class ArtifactHitlService {
    private final ArtifactRepository repo;
    private final ExternalPublisher publisher;

    // 1. 用户在线编辑保存：不可变追加新版本，不直接覆盖旧快照
    @Transactional
    public ArtifactVersion saveUserEdit(String artifactId, int expectedVersion, String newContent, String userId) {
        Artifact current = repo.findByIdForUpdate(artifactId);
        if (current.getStatus() != Status.DRAFT_READY && current.getStatus() != Status.USER_EDITING) {
            throw new IllegalStateException("当前状态不允许编辑: " + current.getStatus());
        }
        if (current.getVersion() != expectedVersion) {
            throw new OptimisticLockException("产物已被更新，请刷新最新版本后再编辑");
        }
        String newHash = DigestUtils.sha256Hex(newContent);
        int nextVersion = current.getVersion() + 1;
        ArtifactVersion ver = ArtifactVersion.of(artifactId, nextVersion, newContent, newHash, "HUMAN", userId);
        repo.insertVersion(ver);
        repo.updateHead(artifactId, nextVersion, newHash, Status.DRAFT_READY);
        return ver;
    }

    // 2. 确认锁版 + 幂等发布：强制校验 version 与 contentHash，防止 TOCTOU 错发
    public PublishReceipt approveAndPublish(
            String artifactId, int expectedVersion, String expectedHash, String approverId) {
        // 原子 CAS 抢占发布权（防止用户双击或双端同时点击）
        int updated = repo.casTransition(
                artifactId, expectedVersion, expectedHash,
                Status.DRAFT_READY, Status.PUBLISHING, approverId
        );
        if (updated == 0) {
            throw new ConcurrentModificationException("确认失败：内容已变更或已在发布中");
        }

        String idempotencyKey = artifactId + ":v" + expectedVersion;
        try {
            ArtifactVersion snapshot = repo.findVersion(artifactId, expectedVersion);
            PublishReceipt receipt = publisher.publishIdempotent(idempotencyKey, snapshot);
            repo.markPublished(artifactId, expectedVersion, receipt.externalId(), approverId);
            return receipt;
        } catch (Exception ex) {
            // 发布失败保留在 PUBLISH_FAILED，允许使用同一 idempotencyKey 安全重试
            repo.markPublishFailed(artifactId, expectedVersion, ex.getMessage());
            throw ex;
        }
    }
}
```

---

### 七、易混淆点

1. **误区：HITL 就是后端代码里阻塞等前端 WebSocket 回一个 `yes/no`。**
   - **纠正**：真实生产里人工审批可能是跨终端、跨小时甚至跨天的异步流程。必须把挂起态持久化到数据库，彻底释放执行线程，等回调到来再异步唤醒。
2. **误区：用户手动编辑完产物直接发出去就行，不需要管原 Agent 上下文。**
   - **纠正**：如果该任务后面还有多轮续接（例如用户基于已发布报告继续追问或二期迭代），必须把用户最终确认的版本和修改摘要同步回写到会话状态账本中，否则 Agent 下一轮还会按自己原本的旧草稿继续推理，把用户辛辛苦苦改对的地方又覆盖回去。

---

### 八、高频连续追问

1. **追问**：*“用户手动改完 AI 生成的代码或配置直接点发布，万一用户自己改出了语法错误或破坏了原有断言怎么办？”*
   - **思路**：在“编辑保存 → 允许确认发布”之间加一道**轻量快速复验门控（Fast Re-check）**：对结构化配置跑 Schema/语法校验，对代码自动触发定向 Lint 与受影响单测；校验通过才点亮发布按钮（或对非致命告警允许管理员二次勾选“忽略告警强制发布”并写进审计日志）。
2. **追问**：*“在多人协作场景（如研发群）里，A 发起的任务，B 点了确认发布，权限和审批人怎么管？”*
   - **思路**：在审批单创建时就绑定**合法审批角色/名单（Approver Policy）**，审批回调接口强制以服务端鉴权后的 `current_user_id` 校验是否具备对应资源的发布权限，绝不只认前端传来的点击事件；高敏感发布还可支持双人复核（发起人与审批人分离，Separation of Duties）。
