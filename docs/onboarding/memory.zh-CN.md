# Keeper 的外部记忆与本地状态

接入飞书、跟踪工单和运行编排基准都不需要额外安装长期记忆服务。第一次使用时，建议显式关闭外部记忆。

```sh
keeper onboard --skip-memory
```

向导会把下面的 `memory` 配置写到 `~/.keeper/config.json`。已有配置时，也可以只修改顶层 `memory.backend`，保留其他字段。

```json
{
  "memory": {
    "backend": null
  }
}
```

请使用 JSON 的 `null`，不要写成字符串 `"null"`。省略整个 `memory` 块会使用配置模型中的默认后端 `myna`。默认开发安装没有包含该后端的外部实现。

## 哪些状态仍会保留

| 数据 | 关闭外部记忆后的行为 |
| --- | --- |
| 长期记忆 | 关闭隐式召回、写入和依赖该后端的个性化能力 |
| 会话和本地技能 | 仍可使用。再次打开同一会话看到的历史记录不能证明发生了长期记忆召回 |
| 工单、订阅、策略审计与心跳 | 由编排服务的 SQLite 状态库管理，默认保存在服务工作区的 `keeper.db` |
| 修复工作树与候选补丁 | 保存在服务工作区的 `orchestrator/` 下，不会随 `memory.backend` 的变化被清理 |

## 检查实际配置

```sh
keeper status --json
keeper plugins
keeper doctor --json
```

先核对 `status` 中的 `config` 路径，尤其是设置过 `KEEPER_HOME` 的环境。显式关闭后，`status` 的 `memory` 和 `doctor` 的 `memory.state` 应为 `disabled`。`plugins` 显示插件发现情况及当前选择。

如果选中了不可用的后端，依赖该后端的运行路径可能初始化失败。只需本地能力时，将 `memory.backend` 改为 `null` 并重启相应进程。无需重置模型或渠道配置。

## 需要外部记忆时

接入前先核实插件来源、兼容性和数据保存位置。插件被发现后，还需要分别验证后端初始化、工作区绑定、写入、召回及真实对话中的使用效果。可参考[配置模型](../../keeper/config/keeper.py)和[插件装配逻辑](../../keeper/cli/_plugin_stack.py)。请用无敏感信息的测试内容验证。

[返回首次使用](README.zh-CN.md) · [故障排查](troubleshooting.md)
