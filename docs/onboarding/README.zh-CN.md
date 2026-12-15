# Keeper 首次使用

初次接触 Keeper，可以先用本地事件看懂准入决策，再接入模型和消息源。只想复现实验时，直接跳到[离线基准](../../benchmarks/keeperbench/README.md)，无需配置账号。

## 1. 从源码安装

在 Keeper 源码根目录使用 Python 3.12、Git 和 uv。

```sh
python --version
git --version
uv sync --frozen --extra dev --dev
```

| 终端 | 激活本次安装的环境 |
| --- | --- |
| PowerShell | `.\.venv\Scripts\Activate.ps1` |
| Bash / Zsh | `source .venv/bin/activate` |

也可以在已有的 Python 3.12 虚拟环境中运行 `pip install -e ".[dev]"`。准备接入飞书时，在同步依赖时加上[渠道扩展](feishu.zh-CN.md)。以下命令都使用激活后的环境。

```sh
keeper --version
keeper --help
keeper tickets --help
```

## 2. 用四条消息验证策略

在新工作区试验，避免与已订阅的真实话题混用。下面的预期结果基于默认角色配置。

```sh
keeper emit --workspace .keeper/probe --mode observe --kind ci.failed --thread probe-ci --text "build failed" --json
keeper emit --workspace .keeper/probe --mode observe --role member --thread probe-fix --text "/fix wrong total" --json
keeper emit --workspace .keeper/probe --mode observe --role maintainer --thread probe-calc --text "/fix wrong total" --json
keeper emit --workspace .keeper/probe --mode observe --thread probe-calc --text "empty input" --json
keeper tickets list --workspace .keeper/probe --json
```

| 输入 | `processing_status` | 如何核对 |
| --- | --- | --- |
| CI 失败 | `observed` | `would_accept` 为真，未建单 |
| 普通成员请求修复 | `denied` | `decision.reason` 为 `maintainer_required` |
| 维护者请求修复 | `routed` | 返回 `ticket_id`，列表里出现 `open` 状态的 `code_fix` 工单 |
| 同一话题追加复现条件 | `bypassed` | 复用上一条的工单号，绕过 Router |

`emit` 使用真实的事件总线、策略和本地数据库。它模拟角色，记录审计，不调用模型、不执行管理命令，也不会派发 Worker 或交付。服务不会自动接手探针创建的普通 `open` 工单。要关闭示例工单，可用 `keeper tickets cancel T-12345678 --workspace .keeper/probe`，替换示例编号。

## 3. 配置真实模型

```sh
keeper onboard --skip-memory
```

1. 选择模型服务商，按提示配置凭据，选择支持工具调用的模型。避免把密钥留在命令历史里。
2. 向导把 `memory.backend` 设为 `null`，然后尝试一次真实对话，可能产生费用。若加 `--skip-test` 跳过首次对话，向导仍可能联网检查模型列表。
3. 按环境选择运行位置。工单的回归命令由验收器在宿主机启动。
4. 配置可选消息渠道。只接入仓库 Webhook 时，可以跳过渠道步骤。

```sh
keeper doctor --json
keeper channels list
keeper status --json
```

`doctor` 默认做静态检查。需要单独验证模型能否回复时，可执行 `keeper doctor --probe`，这会尝试真实模型请求。检查结果中的模型、配置路径、记忆状态和缺失的渠道依赖。

## 4. 选择目标仓库

| 设置 | 默认位置或作用 |
| --- | --- |
| `KEEPER_HOME` | 未设置时为 `~/.keeper`，其下的 `config.json` 存放配置 |
| `agents.defaults.workspace` | 服务默认使用 `~/.keeper/workspace`，默认路径随 `KEEPER_HOME` 变化 |
| `--workspace .` | 让当前命令使用当前目录作为服务工作区和状态目录 |
| `--config` | 给 `start`、`status`、`emit` 或 `tickets` 子命令指定已有的配置文件 |

先按[工单指南](keeper.zh-CN.md)设置维护者、回归命令和消息源。切换到有提交的目标 Git 仓库根目录，确认基准提交，再启动常驻进程。

```sh
git rev-parse --verify HEAD
keeper start --workspace . --mode observe --verbose
```

另开终端，用相同的虚拟环境、配置和目标目录运行以下命令。

```sh
keeper status --workspace . --json
keeper tickets list --workspace .
```

通过[飞书](feishu.zh-CN.md)发送 `/status`，或从仓库投递一个已配置密钥的 Webhook。对照真实回复或 HTTP 响应与 `events_total`、`policy_audits_total` 的变化，确认入站路径。停止服务用 Ctrl+C。

[返回项目概览](../../README.zh-CN.md) · [外部记忆](memory.zh-CN.md) · [故障排查](troubleshooting.md)
