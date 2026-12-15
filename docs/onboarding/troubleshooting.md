# Keeper 故障排查

从目标仓库根目录执行下面的命令。若启动服务时指定了 `--config`，给 `status` 和 `tickets` 子命令传入相同文件。`doctor` 用于检查默认配置环境。

```sh
keeper --version
keeper doctor --json
keeper status --workspace . --json
keeper tickets list --workspace . --limit 10
```

## CLI 和配置

| 现象 | 排查方法 |
| --- | --- |
| 找不到 `keeper` | 在[首次使用](README.zh-CN.md)中确认 Python 3.12 环境已激活。新终端也需要激活 |
| 只显示帮助 | 不带子命令会显示帮助。常驻服务用 `keeper start --workspace .`，交互对话用 `keeper run` |
| 向导检测到已有配置 | 先核对 `keeper status --json` 的 `config`。交互向导可保留已有字段。非交互模式的 `--yes` 或 `--reset` 会放行覆盖操作 |
| 修改配置后没有生效 | 检查 `KEEPER_HOME` 和显式 `--config`。JSON 不能带注释或尾逗号。看到忽略无效 JSON 的警告时先修复文件，再重启服务 |
| 找不到外部记忆插件 | `keeper plugins` 检查后端选择。无需外部记忆时，给顶层 `memory.backend` 设置 JSON 值 `null`，详见[记忆说明](memory.zh-CN.md) |
| 服务商预检成功，模型没有回复 | 核对默认模型、凭据、地址及额度。`keeper doctor --probe` 会尝试真实请求，可能计费。成功回复后仍需验证模型支持工具调用 |

## 服务与事件

### 有状态统计，服务却没有响应

`keeper status` 能读取停止服务后留下的工单，也能在首次启动前显示零计数。查看启动终端打印的 `mode`、`database` 和 `webhook_port`。启用了 Webhook 且端口为默认值时，在 PowerShell 中检查实时状态。

```powershell
Invoke-RestMethod http://127.0.0.1:18790/health
```

`stats` 中可查看活跃工单、Watchdog 和 Router 调用数。端口被占用时可用 `keeper start --workspace . --webhook-port 0` 分配可用端口，再按启动输出调整访问地址。同一状态库的服务锁冲突时，先确认是否已有宿主运行。

### 收不到飞书消息

1. 运行 `keeper channels get feishu` 检查启用状态，查看 `keeper doctor --json` 的 `features.missing_channel_extras`。缺失 SDK 时按[飞书说明](feishu.zh-CN.md)安装。
2. 检查机器人能力、长连接、`im.message.receive_v1` 订阅、消息权限、已发布版本和群成员身份。
3. 核对发送者 `open_id` 在 `allow_from` 中。默认 `group_policy` 为 `mention`，群内首次请求和追问都要 @ 机器人。
4. 在 `observe` 模式发送 `/status`，检查回复和事件计数。能查询状态但 `/fix` 被拒绝时，核对 `orchestrator.policy.maintainers`。

### Webhook 已发送却没有工单

| 响应 | 检查项 |
| --- | --- |
| 400 或 413 | 上游使用固定长度 HTTP/1.1，保留 JSON 对象和原始请求体。默认 `max_body_bytes` 为 2 MiB |
| 401 | 对应平台的密钥不能为空。核对平台配置及代理转发的认证头 |
| 404 | 使用 `POST /webhooks/gitee` 或 `POST /webhooks/github` |
| 202 且 `status` 为 `ignored` | 对照[支持的事件](keeper.zh-CN.md)检查事件类型、动作与载荷 |
| 202 且 `duplicate` 为真 | 重复投递已去重，不会再次派发 |
| 202 且 `processing_status` 为 `observed`、`dropped` 或 `denied` | 分别检查观察模式、准入信号和角色权限。`bypassed` 表示复用现有工单 |

`routed` 表示已进入协调路径。远端是否交付还要检查工单状态和 `external_ref`。

## 工单与验收

### 探针显示 routed，工单一直是 open

`keeper emit` 不启动 Worker。即使启动了宿主，它也不会自动拾取这类探针工单。真实执行需要向正在运行的服务发送渠道消息或 Webhook。`tickets resume` 只接受 `blocked`、`verification_failed` 和 `interrupted_recoverable`。

### 看不到工单，或操作了错误仓库

比较各终端 `keeper status --workspace . --json` 的 `config`、`workspace` 与 `database`。`.keeper/probe`、默认服务工作区和当前目录是不同的位置。使用 `--workspace .` 时，各终端都要先进入同一个仓库。

### 补丁没有通过验收

```sh
keeper tickets show T-12345678 --workspace . --json
```

把示例 ID 换成实际工单号，检查 `blocked_reason`、`heartbeat` 和 `evidence`。

- `empty_patch` 表示没有可重放的改动。确认基准提交和修复目标。
- `verifier_commands` 为空时，检查是否配置了 `orchestrator.worker.acceptance_commands`，以及是否在重放时就已失败。
- 命令退出码 127 可表示找不到可执行文件，124 可表示超时。核对启动服务的 Python 环境、依赖和 `verifier_timeout_seconds`。干净工作树不会带入主工作区未提交的文件。
- Watchdog 标记超时、连续错误或预算超限时，先查明原因，再对可恢复工单运行 `keeper tickets resume T-12345678 --workspace . --guidance "检查测试依赖"`。

### 审批失败

确认状态为 `candidate_ready`。代码修复要求验收退出码为 0，补丁可读且摘要一致。远端交付还要核对目标仓库、令牌权限和源分支。仓库发布流程需先推送与已审查补丁一致的分支，默认名称为 `keeper/<ticket_id>`。

## 追踪与基准

- `keeper tracing` 需要 PATH 中有 Node.js 22 或更高版本。默认端口为 4318。可用 `keeper tracing --foreground --port 4319` 查看服务端输出，按 Ctrl+C 停止前台进程。
- 查看器只读取已采集的追踪。默认目录为 `~/.keeper/traces`，可由 `KEEPER_TRACING_DIR` 覆盖。检查是否设置了 `KEEPER_TRACING=0`。
- 找不到评测模块时，回到 Keeper 源码根目录。确认 `git --version` 正常，再按[离线基准指南](../../benchmarks/keeperbench/README.md)运行 `--quick`。失败时逐项查看 `experiments` 中的 `passed` 和可能的 `error_type`。

提交普通问题前请脱敏。潜在安全问题请按[安全报告流程](../../SECURITY.md)私下反馈。
