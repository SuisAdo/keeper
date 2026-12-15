# 把 Keeper 接入飞书

Keeper 通过飞书 SDK 的 WebSocket 长连接接收消息。飞书机器人无需占用仓库 Webhook 的 HTTP 入口。第一次接入时建议先用测试群、明确的发送者名单和 `observe` 模式。

## 1. 安装渠道依赖

在 Keeper 源码根目录用 Python 3.12 同步开发环境和飞书扩展。

```sh
uv sync --frozen --extra dev --extra channel-feishu --dev
```

使用 pip 时，在虚拟环境中执行 `pip install -e ".[dev,channel-feishu]"`。激活环境后执行 `keeper channels show feishu` 查看当前版本支持的配置字段。

## 2. 准备应用和事件

1. 在[飞书开放平台](https://open.feishu.cn/)创建企业自建应用，启用机器人能力，准备 App ID 和 App Secret。
2. 按场景授予机器人发送消息、读取单聊以及读取群内 @ 消息的权限。需要观察未 @ 的消息时，还要确认应用有权接收对应群消息。按需申请图片、文件等资源权限。
3. 选择长连接接收事件，订阅 `im.message.receive_v1`。如果配置事件时需要先建立连接，完成下一节并启动 Keeper 后再回来保存订阅。
4. 发布包含权限和订阅变更的版本，确认审批与可用范围，将机器人加入测试群。

## 3. 配置身份和权限

首次安装时运行 `keeper onboard --skip-memory`，在渠道步骤选择飞书，按提示输入 `app_id` 和 `app_secret`。若应用设置了 `encrypt_key` 或 `verification_token`，同步填写。请在本地输入凭据，避免将明文写入命令历史或发到群里。

在启动服务前，把下面的示例用户替换为该应用下的真实 `open_id`。多个发送者用逗号分隔。

```sh
keeper channels set feishu --allow-from ou_maintainer,ou_member --group-policy mention
keeper channels get feishu
keeper doctor --json
```

检查渠道为启用状态，凭据已设置，`features.missing_channel_extras` 中没有飞书。`channels get` 默认遮蔽密钥。

| 配置项 | 作用 |
| --- | --- |
| `channels.feishu.allow_from` | 发送者白名单。默认 `["*"]` 允许所有人，空列表拒绝所有人。建议在启动前限制到测试成员 |
| `channels.feishu.group_policy` | 默认 `mention` 只接收被 @ 的群消息。`open` 允许未 @ 的群消息进入准入判断 |
| `orchestrator.policy.maintainers` | 将允许发起修复、起草 Issue 和审批的维护者 ID 写入此列表 |
| `orchestrator.policy.bot_actor_ids` | 供准入层过滤机器人回声 |

白名单和维护者列表分别控制入站与操作权限。按[编排配置示例](keeper.zh-CN.md)设置维护者时，确保其 ID 也在发送者白名单中。

## 4. 验证群聊和工单

从目标 Git 仓库根目录启动服务。修改渠道或编排配置后重启进程。

```sh
keeper start --workspace . --mode observe --verbose
```

1. 用白名单中的账号单聊发送 `/status`，再在测试群中 @ 机器人并发送 `/status`。确认两个会话都收到带 `[Keeper]` 前缀的回复。
2. 在另一个终端执行 `keeper status --workspace . --json`，检查 `events_total` 和 `policy_audits_total` 是否增长。
3. 已准备好真实模型且接受调用费用时，维护者可在群里 @ 机器人发送 `/issue 空购物车结算失败，请整理复现步骤`。查看 `keeper tickets list --workspace .`，再用 `keeper tickets show T-12345678 --workspace . --json` 核对实际工单号、草稿和订阅。
4. 在同一话题 @ 机器人补充复现信息。活动订阅会把普通追问送到原工单，无需再次发送 `/issue`。若选择交付，请先阅读[审批与远端交付说明](keeper.zh-CN.md)。

群聊消息有 `root_id` 或 `thread_id` 时，Keeper 据此区分话题。两者都没有时会回退到会话标识。排查追问进错工单时，先对照 `subscriptions`。

## 5. 观察未 @ 的故障消息

确认群成员已知情、权限到位并限制发送者后，再切换群策略。

```sh
keeper channels set feishu --group-policy open
```

重启服务，在没有活动订阅的新话题里发送一条包含 `Traceback` 的消息。`observe` 模式会记录推断信号。若改用 `auto`，这些信号可以触发模型和修复任务。要恢复仅 @ 接入，执行 `keeper channels set feishu --group-policy mention` 并重启。

[返回首次使用](README.zh-CN.md) · [故障排查](troubleshooting.md)
