# 为 kwiki 写一个聊天渠道适配器（Channel Adapter Guide）

> 面向想把钉钉、企微、Discord、Teams 或任何聊天平台接到 kwiki 的开发者。读完这一篇，你就能写出一个
> 能通过公共协议测试、不改动问答服务的适配器。English version: [CHANNEL_ADAPTER_GUIDE.en.md](CHANNEL_ADAPTER_GUIDE.en.md)。

## 你要做的事，和不用做的事

kwiki 的问答由 [`kwiki/answer_service.py`](../kwiki/answer_service.py) 统一提供：并发排队、固定知识视图、
检索、事件流。你**不需要**碰它，也不需要碰模型、构建或审计。你要做的只有一层翻译：

| 你要实现 | 来自 `kwiki/channels/base.py` 的协议 |
| --- | --- |
| 平台事件 → `IncomingQuestion` | 适配器自己解析，带上隔离键 |
| 协议的待处理/排队/繁忙消息 → 平台消息 | `send_pending` / `update_queued` |
| 回答事件 → 平台消息 | `update_answer` / `update_error` |
| 连接的生命周期 | `start` / `stop` / `reload` / `status` / `test_connection` |

排队、去重、会话上下文、限流、重试、权限复核都由 [`ConversationHub`](../kwiki/channels/hub.py) 负责；
启停与代次由 [`ChannelManager`](../kwiki/channels/manager.py) 负责。参考实现：
[飞书](../kwiki/channels/feishu.py)（长连接）与 [Slack](../kwiki/channels/slack.py)（Socket Mode）。

## 五个约定

### 1. 隔离键，从平台自己的标识来

`IncomingQuestion` 的 `(channel, tenant_id, installation_id)` 是一切隔离的基础——去重、会话、投递都以它为界。
规则：

- 用平台事件里**原生的**租户/工作区/应用 ID，不要自己编。
- 平台标识不可用时，用一个**稳定且已验证**的替代（比如自己配置里的 app_id），**绝不把未知租户合并成空字符串**。
- 事件去重用平台的事件 ID；旧接口没有事件 ID 时，才允许在安装范围内用消息 ID 去重（飞书就是这么做的）。

### 2. 收到事件，立刻交出去，绝不等待

平台的回调窗口都很短（飞书 3 秒、Slack 的 envelope 需要尽快 ack）。你的事件处理函数只做三件事：解析出
`IncomingQuestion`、过滤掉不是问题的消息、调用 `on_question(question)`——它是管理器给你的**同步**提交函数，
会安全地把问题调度到服务的事件循环上。**不要**在平台回调线程里 `await` 模型或网络。信封（envelope）的
确认是平台 SDK 的事，与消息、线程、业务事件的 ID 分开处理。

### 3. 一切投递都带幂等键，临时与永久错误要分清

`send_pending` 应尽量用平台的幂等键（如飞书的 uuid=消息 ID），平台重发同一事件时不会产生第二张卡片。
投递失败抛 `DeliveryError`：`retry_after=…` 表示平台明说了等待多久（限流），`permanent=True` 表示重试无望
（令牌被吊销、机器人被移出会话）。hub 会带着退避重试临时错误、直接终态永久错误，**并只在重试前复核权限**——
你不需要自己实现重试。

### 4. 连接是代次的，旧回调不许覆盖新状态

`start`/`reload` 收到的 `generation` 要存进你发出的每个 `DeliveryHandle`。凭据或接收范围变化后，旧代次
的在途任务会被 hub 取消——你的适配器只要保证：停止时清理计时器/线程/任务，迟到的旧回调不要把新状态写坏。

### 5. 配置从 `channels.settings` 的形状来

渠道配置放在 `config.yaml` 的 `channels.<name>` 下，凭据支持完整的 `${VAR}` 环境变量引用（由
[`kwiki/channels/settings.py`](../kwiki/channels/settings.py) 解析）。约定：未启用时允许缺 SDK 缺凭据；
启用时缺什么就在 `problem` 里点名。表单字段要与 `DECLARED`（[server.py](../kwiki/server.py)）里声明的一致。

## 最小示例

[`examples/echo_adapter.py`](../examples/echo_adapter.py) 是一个完整的、能跑通公共协议的最小适配器：一个
「回声」渠道，把问题原样发回去。它不接任何真实平台，但协议的每个方法都有真实实现——从它开始抄。

```bash
# 跑通它的协议测试
python -m pytest tests/test_example_adapter.py -q
```

## 怎么验证你没有破坏任何东西

```bash
python -m pytest -q              # 后端全量（含 channels/hub/manager/slack/feishu）
cd web && pnpm test && pnpm run build   # 前端
```

适配器自身的测试用假平台（参考 `tests/test_channels.py` 里的 `Plugged`、`SlackPlugged`）：替换
`_platform`/`_post`/`_update` 这几个与平台接触的点，其余走真实代码。**不要**在测试里连真实平台。

## 版本兼容

- 协议以 `kwiki/channels/base.py` 为准；`PendingMessage.state`、`DeliveryError` 的语义、
  `IncomingQuestion` 的字段都在里面有完整注释。
- 依赖组：SDK 用**延迟导入**（放在方法里），并在 `requirements.txt` 末尾的可选段留一行注释说明（如 `slack-bolt>=1.20,<2`）：默认不装，没装时由 `is_available()` 与 `install_hint` 告诉页面。
  `is_available()` 返回能否导入，`install_hint` 写明 pip 安装提示。
- 命名：适配器类名 `XxxAdapter`，模块名用平台小写名（`dingtalk.py` / `wecom.py` / …），在
  `kwiki/channels/__init__.py` 的 `ADAPTERS` 与 `adapter_for` 里登记。

## 贡献流程

1. 开一个 issue 说明平台与接入方式（Socket Mode / webhook / 轮询），等维护者确认设计。
2. 分支上实现适配器 + 测试（假平台）+ 本指南的对应小节（中英同步）。
3. PR 通过上面的全量校验后合并。`good first issue` 标签的问题见
   [贡献模板](../.github/ISSUE_TEMPLATE/adapter.md)——通常是从 `EchoAdapter` 换成真实平台的第一步。

有疑问先读 [`渠道与集成架构设计方案.md`](渠道与集成架构设计方案.md) 的第 4 节（消息、投递与生命周期），
它定义了这些约定背后的「为什么」。
