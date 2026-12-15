# 参与 Keeper 开发

欢迎改进 Keeper 的事件处理、工单执行、渠道接入、评测和文档。先在仓库 Issue 中说明可复现的问题、预期行为和验收方法。涉及敏感信息时请走[私下报告流程](SECURITY.md)。

## 定位改动

| 要改进的行为 | 从这里读起 | 建议验证 |
| --- | --- | --- |
| CLI 参数与配置 | [命令注册](keeper/cli/commands.py)、[工单命令](keeper/cli/orchestrator_commands.py)、[配置](keeper/config/keeper.py) | [CLI 测试](tests/test_cli_orchestrator_commands.py)、[配置测试](tests/test_config_keeper_loader.py) |
| 事件去重、权限和订阅 | [流水线](keeper/orchestrator/pipeline/)、[存储](keeper/orchestrator/store.py) | [策略测试](tests/test_orchestrator_pipeline.py)、[存储测试](tests/test_orchestrator_store.py) |
| 协调与隔离验收 | [Router](keeper/orchestrator/router.py)、[Worker](keeper/orchestrator/worker/) | [调度测试](tests/test_orchestrator_router_worker.py)、[工作树测试](tests/test_orchestrator_worktree_verifier.py) |
| 交付和恢复 | [Forge](keeper/orchestrator/forge/)、[Watchdog](keeper/orchestrator/watchdog.py) | [仓库适配测试](tests/test_orchestrator_forge.py)、[恢复测试](tests/test_orchestrator_watchdog.py) |
| 离线编排评测 | [KeeperBench](benchmarks/keeperbench/README.md) | [报告与实验测试](tests/test_keeperbench_orchestrator.py) |

## 准备与验证

使用 Python 3.12、Git 和 uv。在源码根目录执行以下命令。

```sh
uv sync --frozen --extra dev --dev
uv run --frozen --extra dev keeper --help
uv run --frozen --extra dev keeper tickets --help
```

先运行与改动相关的测试。下面的例子覆盖命令、事件策略和基准报告。

```sh
uv run --frozen --extra dev pytest -q tests/test_cli_orchestrator_commands.py tests/test_orchestrator_pipeline.py tests/test_keeperbench_orchestrator.py
uv run --frozen --extra dev python -m benchmarks.keeperbench.packs.orchestrator.experiments --quick --output .keeper/evidence/keeperbench-orchestrator/quick.json
```

使用 Make 时，`make check` 依次执行 Ruff 检查、命令与导入冒烟、精简编排基准。`make test-python` 安装全部可选依赖并按 [pytest 配置](pyproject.toml)执行默认测试集。`make ci` 还会构建分发包。完整目标见 [Makefile](Makefile)。

编排基准的两个 Make 目标默认写入同一个报告路径。如需保留完整报告，用上方显式指定的 `quick.json`。涉及真实模型、外部渠道或费用的验证请单独安排，并在 PR 中说明实际运行范围。

## 提交前检查

- 从 Issue 指定的目标分支创建功能分支，PR 提交回同一目标分支。一次改动围绕一个问题，行为变化附上回归测试。
- 修改命令、配置或状态路径时，同步更新[英文 README](README.md)、[中文 README](README.zh-CN.md) 和[上手指南](docs/onboarding/README.zh-CN.md)。在独立工作区验证示例。
- 保持 `keeper/` 独立于 `benchmarks/`。离线评测使用固定输入，写明对照组、判定条件和不覆盖的场景。
- 不提交凭据、真实消息、追踪、工单数据库、工作树、评测产物或超过 1 MiB 的文件。引入第三方代码时核对[归属声明](NOTICES.md)与许可证文本。

## 提交与 Pull Request

提交信息和 PR 标题遵循 Conventional Commits，使用英文 ASCII。提交主题最多 72 个字符，PR 标题的主题最多 90 个字符，主题末尾不加句号、问号或感叹号。检查规则见 [commit_lint.py](scripts/commit_lint.py)。

```text
docs: explain ticket approval and delivery
fix(orchestrator): retain evidence after a failed delivery
test(channels): cover follow-ups in a subscribed thread
```

PR 正文使用英文 ASCII，说明关联 Issue、目标分支、改动原因、验证命令与结果、已知限制和回滚方式。未运行的真实渠道或付费验证请明确标出。
