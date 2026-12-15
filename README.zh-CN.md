# Keeper

[English](README.md) · [首次使用](docs/onboarding/README.zh-CN.md) · [工单与配置指南](docs/onboarding/keeper.zh-CN.md) · [KeeperBench](benchmarks/keeperbench/README.md)

Keeper 是面向开源社区的事件驱动研发维护 Agent 系统。它常驻在线，监听飞书群聊，接收 Gitee 和 GitHub Webhook。维护者可以在群里报告一次测试失败，在同一话题补充复现步骤，再审查候选补丁和干净 Git 工作目录中的回归结果。

## 从事件到交付

```mermaid
flowchart TD
    IM["飞书消息"] --> Bus["事件总线 · 幂等去重"]
    Hooks["Gitee / GitHub Webhook"] --> Bus
    Bus --> Gate["准入过滤与策略门禁"]
    Gate -->|新请求| Router["协调层 Router · 创建或绑定工单"]
    Gate -->|已订阅话题的追问| Direct["订阅直通"]
    Router --> Pool["后台 Worker 执行池"]
    Direct --> Pool
    Pool -->|代码修复| Repair["工单独立 Git 工作树"]
    Repair --> Verify["在干净工作树重放补丁并回归验收"]
    Verify -->|通过| Review["默认等待人工审批"]
    Pool -->|Issue 草稿| Review
    Review --> Delivery["本地交付或创建远端 Issue / PR"]
    Gate -.-> Store[("SQLite WAL · 事件、工单与心跳")]
    Pool -.-> Store
    Store -.-> Watch["Watchdog 独立巡检"]
    Watch -.->|中断或恢复| Pool
```

| 核心能力 | 实现方式 |
| --- | --- |
| 主动感知 | 事件总线按幂等键去重，记录策略审计。显式命令优先于话题订阅。新 Issue、CI 失败、异常堆栈和关键词可触发主动识别。 |
| 协调与执行解耦 | Router 可合并同话题中权限相容的请求。已订阅的普通追问直达原 Worker，超范围事件可退回总线，重新鉴权并独立路由。 |
| 需求续接 | 有效决定账本保留原目标和当前限制，结单前检查未读追问。维护者、原请求人或系统可关联新话题，跨来源续接工单。 |
| 隔离修复 | 同一工单使用独立会话串行处理，不同工单默认最多 3 个并发。每张修复工单默认使用独立的 Git 工作树。 |
| 回归验收 | 从基准提交新建临时工作树，重放补丁并运行配置的命令。证据包含补丁 SHA-256、改动文件、实际运行的命令、退出码和日志摘要。 |
| 存算分离与异常监控 | SQLite WAL 持久化工单状态。Watchdog 处理心跳超时、连续同错和预算超限，也会拦截动作循环、越界改动和验收停滞等目标偏离，重启时可恢复在途工单。 |
| 人工审批交付 | 草稿按版本保存全文，纯确认不重复催审批。审批修复工单时再次校验补丁摘要。未配置 Forge 时保留本地补丁或草稿。 |

可从[服务装配入口](keeper/orchestrator/service.py)沿着[事件流水线](keeper/orchestrator/pipeline/)、[Router](keeper/orchestrator/router.py)、[执行池](keeper/orchestrator/worker/)和 [Watchdog](keeper/orchestrator/watchdog.py)阅读源码。

## 快速开始

### 1. 安装开发环境

准备 **Python 3.12**、Git 和 uv。在 Keeper 源码根目录运行以下命令。

```sh
uv sync --frozen --extra dev --dev
```

Bash 使用 `source .venv/bin/activate`，PowerShell 使用 `.\.venv\Scripts\Activate.ps1` 激活环境。已有 Python 3.12 虚拟环境时也可执行 `pip install -e ".[dev]"`。接入飞书时给 uv 命令追加 `--extra channel-feishu`，或用 pip 安装 `".[dev,channel-feishu]"`。

### 2. 免密钥验证本地策略

```sh
keeper emit --workspace .keeper/probe --mode observe --kind ci.failed --thread probe-ci --text "build failed" --json
keeper emit --workspace .keeper/probe --mode observe --role member --thread probe-fix --text "/fix wrong total" --json
keeper status --workspace .keeper/probe --json
```

默认策略下，第一条 CI 失败事件的 `processing_status` 为 `observed`，第二条普通成员发起的修复请求为 `denied`。`emit` 会记录事件和审计，获准后也可能创建本地工单。它不会调用模型、派发 Worker 或远端交付。启动服务后也不会自动执行这些探针工单。

### 3. 配置模型并启动服务

```sh
keeper onboard --skip-memory
```

选择支持工具调用的模型。向导会关闭外部长期记忆，默认发起一次可能计费的真实对话。加 `--skip-test` 可跳过首次对话。配置文件默认为 `~/.keeper/config.json`，可用 `KEEPER_HOME` 更改主目录。

启用修复前，把下面的配置合并到现有 JSON 顶层，保留模型和渠道设置。替换维护者 ID，按目标项目调整验收命令。

```json
{
  "orchestrator": {
    "policy": { "mode": "observe", "maintainers": ["ou_your_open_id"] },
    "worker": { "acceptance_commands": ["python -m unittest"] },
    "forge": { "require_human_approval": true }
  }
}
```

**验收命令列表默认为空。** 此时补丁重放成功就可能进入待审批状态。请先确认命令能发现并执行目标测试。工作树隔离文件改动，验收命令仍在宿主机运行。

提交真实工单前，至少接入一种事件源。完整字段见[配置模型](keeper/config/keeper.py)。

- 按[飞书指南](docs/onboarding/feishu.zh-CN.md)启用机器人，通过长连接订阅 `im.message.receive_v1`。用 `channels.feishu.allow_from` 限制发送者，在上面的维护者列表中填写维护者的 `open_id`。
- 接入仓库事件时，在 `orchestrator.webhook` 中配置 `gitee_secret` 或 `github_secret`。对应入口为 `POST /webhooks/gitee` 和 `POST /webhooks/github`，默认监听 `127.0.0.1:18790`。密钥为空时拒收对应平台的请求。

进入**已有提交的目标 Git 仓库根目录**，启动服务并保持终端运行。

```sh
keeper start --workspace . --mode observe
```

默认 `observe` 只记录推断出的主动信号。获准的显式命令、直接提及和订阅追问仍可触发执行。`auto` 会把主动信号也送到 Router，`off` 会在策略层丢弃新事件。

### 4. 查看与管理工单

在飞书群里 @ 机器人，用 `/fix` 提交可复现的问题或用 `/issue` 请求起草 Issue。另开终端，激活环境并进入同一仓库，使用相同配置查看工单。

```sh
keeper status --workspace . --json
keeper tickets list --workspace .
keeper tickets show T-12345678 --workspace . --json
```

把 `T-12345678` 换成实际工单号。根据当前状态选择一项操作。

| 适用情况 | 命令 |
| --- | --- |
| 已审查 `candidate_ready` 补丁或草稿，确认交付 | `keeper tickets approve T-12345678 --workspace .` |
| 终止尚未关闭的工单 | `keeper tickets cancel T-12345678 --workspace .` |
| 继续处理 `blocked`、`verification_failed` 或 `interrupted_recoverable` 工单 | `keeper tickets resume T-12345678 --workspace . --guidance "检查空输入分支"` |

运行中的宿主会接手已恢复的工单。远端交付修复前，需先由仓库发布流程把核对过的改动推到源分支，默认名为 `keeper/<ticket_id>`。Keeper 只创建 PR，不推送分支或合并代码。

`keeper status` 读取配置和持久化统计。启用 Webhook 后，用 `GET /health` 查看运行状态。安装 Node.js 22 或更高版本后，可运行 `keeper tracing` 打开本地追踪面板。

服务默认工作区为 `~/.keeper/workspace`。指定 `--workspace .` 时，`keeper.db` 和 `orchestrator/` 写在当前目录。请勿提交数据库、附属文件和运行产物。

## 离线基准复现

回到 Keeper 源码根目录，在已激活的环境中执行完整基准，无需模型密钥。

```sh
python -m benchmarks.keeperbench.packs.orchestrator.experiments --output .keeper/evidence/keeperbench-orchestrator/report.json
python -m benchmarks.keeperbench.packs.orchestrator.e2e_comparison --output .keeper/evidence/keeperbench-orchestrator/e2e-comparison.json
```

第一条命令的 `all_passed` 覆盖原有四项实验和顶层的 `e2e_architecture_comparison`。其中原有的订阅实验使用 20 个话题，每个话题追问 5 次，逐条路由与订阅直通分别调用 Router **120 次和 20 次**。

第二条命令单独运行四臂对照，在 `arms` 下比较单会话、逐条路由、模拟旧版直通与完整 Keeper 处理同一组六个交错场景的结果。两条命令均支持 `--quick`。评测使用脚本化模型、本地 Forge 替身、真实 Git 工作树和本地单测，不能据此推断线上模型质量或生产 SLA。

[实验设计](benchmarks/keeperbench/README.md) · [故障排查](docs/onboarding/troubleshooting.md) · [参与贡献](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [Apache-2.0](LICENSE) · [第三方声明](NOTICES.md)
