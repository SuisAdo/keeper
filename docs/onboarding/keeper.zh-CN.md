# Keeper 工单、修复与交付指南

完成[首次使用](README.zh-CN.md)后，选择一个有提交、能在本机运行测试的目标 Git 仓库。下文用“空购物车结算失败”演示从群聊到补丁审批的路径。只运行本地策略探针和离线基准时，可以跳过真实模型和消息源配置。

## 1. 配置编排服务

把下面的 `orchestrator` 对象合并到 `~/.keeper/config.json` 顶层，和 `agents`、`providers`、`channels`、`memory` 同级。若设了 `KEEPER_HOME`，使用该目录下的 `config.json`。替换示例 ID 和验收命令，保留已有配置。以下示例开启本地监听和人工审批，暂不连接远端仓库。

```json
{
  "orchestrator": {
    "state_db_filename": "keeper.db",
    "policy": {
      "mode": "observe",
      "maintainers": ["ou_your_open_id"],
      "bot_actor_ids": ["ou_bot_open_id"]
    },
    "worker": {
      "max_concurrent": 3,
      "use_worktree_isolation": true,
      "acceptance_commands": ["python -m unittest"],
      "max_repair_attempts": 2,
      "verifier_timeout_seconds": 300
    },
    "webhook": {
      "enabled": true,
      "host": "127.0.0.1",
      "port": 18790,
      "gitee_secret": "",
      "github_secret": ""
    },
    "forge": {
      "provider": null,
      "require_human_approval": true
    },
    "watchdog": {
      "enabled": true,
      "heartbeat_interval_s": 10,
      "stall_timeout_s": 180,
      "max_consecutive_tool_errors": 4,
      "max_ticket_cost_usd": 0.5,
      "max_ticket_tokens": 200000,
      "auto_recover_on_startup": true
    }
  }
}
```

- `router_model` 和 `worker.model` 未设置时沿用默认模型。协调层负责建单、查询、派发和回复，Worker 负责具体任务。
- `worker.acceptance_commands` 实际默认值是 `[]`。留空只验证补丁能否重放。先在干净检出中确认示例命令能找到测试，再替换为项目实际使用的命令。
- 验收器逐条按参数列表执行，遇到非零退出码即停止。多条命令分开写，避免依赖 shell 的 `&&` 或管道。`python` 和 `python3` 使用启动 Keeper 的 Python 解释器。依赖需预先准备好。
- 代码修复按工作树隔离。验收器在宿主机运行，测试可能执行补丁中的代码。请选用受控环境和最小权限账号。

全部字段与默认值见[配置模型](../../keeper/config/keeper.py)。修改配置后重启服务。

## 2. 先确认哪些事件会执行

事件总线先按幂等键去重。准入层过滤机器人回声，优先识别显式命令，再匹配活动订阅。策略层结合身份、命令与模式给出决定。新事件的策略审计先于路由回调写入。

| `policy.mode` | 推断出的主动信号 | 获准的显式请求和订阅追问 |
| --- | --- | --- |
| `off` | 丢弃 | 丢弃 |
| `observe`（默认） | 记录 `observed` 和 `would_accept` | 可以进入 Router 或直达 Worker |
| `auto` | 交给 Router，可触发修复 | 可以进入 Router 或直达 Worker |

主动信号包括新 Issue、CI 失败、异常堆栈或命中 `policy.proactive_keywords` 的文本。默认要求维护者权限的命令有 `/fix`、`/issue`、`/approve`、`/reject` 和 `/cancel`。`auto` 下推断出的故障可从普通成员的消息进入修复流程。开启前请限制消息来源和执行权限。

在独立目录检查策略，不会调用模型或执行远端操作。

```sh
keeper emit --workspace .keeper/probe --mode observe --kind ci.failed --thread probe-ci --text "build failed" --json
keeper emit --workspace .keeper/probe --mode observe --role member --thread probe-fix --text "/fix wrong total" --json
```

默认分别得到 `observed` 和 `denied`。`--mode` 仅覆盖本次命令。`off` 约束新事件，已有工单的启动恢复由 Watchdog 单独控制。

## 3. 接入事件源并启动

### 飞书

按[飞书指南](feishu.zh-CN.md)安装 SDK、配置机器人和长连接。`channels.feishu.allow_from` 控制谁能发来消息，`orchestrator.policy.maintainers` 控制维护者角色。两处都用发送者的 `open_id`。默认群策略要求 @ 机器人，追问也一样。

### Gitee 和 GitHub

给要接入的平台设置独立的非空密钥，在仓库端配置相同密钥和 JSON POST。接收入站事件不需要填写 `forge.api_token`。GitHub 的 Issue 或评论作者关联为 `OWNER`、`MEMBER`、`COLLABORATOR` 时，适配器会赋予维护者角色。接入前请检查[角色解析顺序](../../keeper/orchestrator/pipeline/policy.py)和仓库成员范围。

| 平台 | 路径 | `orchestrator.webhook` 下的密钥 | 适配器支持的事件示例 |
| --- | --- | --- | --- |
| Gitee | `/webhooks/gitee` | `gitee_secret` | 新建 Issue 的 Issue Hook、评论 Note Hook、失败的 Pipeline Hook |
| GitHub | `/webhooks/github` | `github_secret` | `issues.opened`、`issue_comment.created`、结论为 `failure` 或 `timed_out` 的 `workflow_run.completed` |

外部平台访问本机时，可经 HTTPS 反向代理转发所需路径。上游到 Keeper 使用带固定 `Content-Length` 的 HTTP/1.1，保留原始请求体和平台头。将 `/health` 留在本地。密钥为空或校验失败返回 401，未适配的事件可返回 202 和 `{"status":"ignored"}`。对于有处理结果的 202 响应，检查 `processing_status` 和 `duplicate`。

### 启动与检查

进入目标仓库根目录并保持进程运行。同一状态库只能由一个宿主持有服务锁。

```sh
keeper start --workspace . --mode observe --webhook-port 18790 --verbose
```

另开 PowerShell 终端，激活相同环境并进入同一目录。

```powershell
Invoke-RestMethod http://127.0.0.1:18790/health
keeper status --workspace . --json
keeper tickets list --workspace . --status candidate_ready
```

`/health` 包含当前端口、活跃工单、Router 模型调用数和 Watchdog 统计。`keeper status` 从配置和数据库读取汇总，即使服务已停止也能查看。它显示的 `mode` 来自配置文件，无法反映另一个进程临时传入的 `--mode`。

## 4. 跟踪一次修复

1. 在群里 @ 机器人发送 `/fix 空购物车结算应返回 0，请补回归测试`。Router 可以创建或绑定 `code_fix` 工单并交给 Worker。只需起草问题时，在新话题用 `/issue` 创建 `issue_draft`。
2. 记下工单号，在同一话题补充复现输入。已订阅的普通追问沿用原工单会话，不再调用 Router 模型。显式管理命令依然经过策略鉴权。
3. 修复默认从仓库 `HEAD` 创建独立工作树。验收器在同一基准提交上创建另一棵干净工作树，重放补丁，按顺序运行验收命令，最后移除验收树。
4. 使用以下命令检查结果。把本文的 `T-12345678` 换成实际工单号。

```sh
keeper tickets list --workspace . --limit 10
keeper tickets show T-12345678 --workspace . --json
```

重点查看 `status`、`blocked_reason`、`subscriptions` 和 `heartbeat`。对修复候选，核对 `evidence.base_sha`、`changed_files`、`patch_path` 指向的内容、`patch_sha256`、`verifier_commands`、`exit_code` 与 `log_excerpt`。`result_summary` 只显示摘要，审批 Issue 前请查看最新版本的完整草稿。

### 追问、改口与跨来源续接

- 同话题、权限相容的首发请求可以合并协调。`router_coalesce_window_ms` 默认为 `0`，只合并已经排队的请求。
- 明确说明要撤销哪条旧限制以及替代要求。Worker 可调用 `manage_ticket_context` 更新有效决定账本，保留原目标与其他约束。结单前会检查未读追问。纯确认不覆盖既有成果，也不重复催审批。
- 同话题插入无关问题时，Worker 可调用 `return_event_to_router`，系统自动重新鉴权并路由。每条追问最多退回一次，独立问答可保留原工单订阅。
- 例如在 GitHub Issue 评论中写“续接 T-12345678，补充空购物车用例”。Router 可通过 `link_ticket_context` 的 `attach_thread` 关联新话题。只有维护者、系统或原请求人可以续接。`reference_only` 仅提供只读背景。

| 状态 | 含义与下一步 |
| --- | --- |
| `candidate_ready` | 等待审查补丁或草稿。确认无误后再审批 |
| `verification_failed` | 验收失败且重试用尽，查看失败的命令与输出 |
| `blocked` | 先检查空补丁、重复错误或预算超限。若原因为 `watchdog_goal_drift:*`，检查动作循环、超出 `scope_paths` 的改动或连续验收停滞，再补充指引 |
| `interrupted_recoverable` | 可能是心跳超时、关停中断或进程重启，检查工作树和会话 |
| `completed`、`cancelled`、`approved_delivered` | 工单已关闭，话题订阅已解除 |

## 5. 审批、恢复或取消

以下操作按状态选择，不能在同一张工单上依次执行。

| 意图 | 命令 |
| --- | --- |
| 审批 `candidate_ready` 候选 | `keeper tickets approve T-12345678 --workspace .` |
| 让运行中的宿主继续处理失败、受阻或可恢复的工单 | `keeper tickets resume T-12345678 --workspace . --guidance "检查空数组分支"` |
| 取消未关闭的工单 | `keeper tickets cancel T-12345678 --workspace .` |

`resume` 将工单重新置为 `open` 并写入指引，宿主轮询后重新派发。`cancel` 默认保留修复工作树。确认不再需要改动且 Worker 已空闲时，可在取消命令中加 `--cleanup-worktree`。Watchdog 默认在启动时尝试恢复遗留的 `dispatched`、`running`、`verifying` 工单。

审批修复前会复核退出码与补丁摘要。`forge.provider` 默认为 `null`，此时审批交付本地补丁或草稿。需要远端交付时，在 `orchestrator.forge` 填入 `provider`（`gitee` 或 `github`）、`repo`（`owner/repo`）、`api_token` 和 `base_branch`（默认 `main`）。审批可能立即创建远端 Issue 或 PR。

**提交 PR 前须先准备源分支。** 由仓库发布流程将已审查补丁推到 `external_ref.head` 指定的分支，缺省为 `keeper/<ticket_id>`。适配器只发起 PR，不负责推送或合并。群聊也支持 `/approve <ticket_id>`、`/reject <ticket_id>` 和 `/cancel <ticket_id>`。

## 6. 查找本地状态

下列路径相对于目标工作区。请把这些运行产物排除在版本控制之外。

| 路径 | 用途 |
| --- | --- |
| `keeper.db`、`keeper.db-wal`、`keeper.db-shm`、`keeper.db.lock` | 默认 SQLite 状态库、WAL 附属文件和宿主锁 |
| `orchestrator/worktrees/<ticket_id>/repair/` | 可继续修改的工单修复树 |
| `orchestrator/worktrees/<ticket_id>/verify-*/` | 临时验收树 |
| `orchestrator/artifacts/<ticket_id>/candidate.patch` | 候选补丁 |
| `orchestrator/artifacts/<ticket_id>/v<版本号>.md` | 按版本保存的成果全文 |

要离线复现上述机制，在 Keeper 源码根目录运行完整的 [KeeperBench 编排实验](../../benchmarks/keeperbench/README.md)。

```sh
python -m benchmarks.keeperbench.packs.orchestrator.experiments --output .keeper/evidence/keeperbench-orchestrator/report.json
python -m benchmarks.keeperbench.packs.orchestrator.e2e_comparison --output .keeper/evidence/keeperbench-orchestrator/e2e-comparison.json
```

总报告的 `e2e_architecture_comparison` 也可用第二条命令单独生成。查看 `checks` 与 `arms`，对比单会话、无直通双层、模拟旧版直通和完整 Keeper 在六个交错场景中的成果、打扰次数和模型调用。加 `--quick` 可缩短突发与确认序列。模型和 Forge 使用本地脚本，Git 验收实际运行，结果仅适用于固定负载，不能作为生产 SLA 依据。
