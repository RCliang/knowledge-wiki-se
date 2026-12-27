# 集成指南：MCP、飞书、Slack 与事件通知

[English](INTEGRATIONS.en.md) · [中文](INTEGRATIONS.md) · [返回 README](../README.zh-CN.md)

| 入口 | 用途 | 需要 |
| --- | --- | --- |
| MCP（`/mcp`） | 让 AI 助手、智能体和工作流平台使用这份知识库 | `mcp_token` 或 `mcp_operate_token` |
| 飞书问答机器人 | 在飞书里私聊提问 | 飞书企业自建应用 |
| 飞书文档同步 | 把飞书知识库、文件夹里的文档纳入构建 | 飞书应用与同步来源 |
| Slack 渠道 | 在 Slack 里私聊或 @ 提及提问 | Slack 应用（Socket Mode）与 `slack-bolt` |
| 事件通知 | 新增冲突、裁决待复核、构建失败时通知维护者 | 在部署侧登记通知目标 |

所有入口共用同一个问答核心：未裁决时列出双方口径和出处，已裁决时先说明结论和依据；并发上限（`qa_concurrency`）与提问前的检索（`qa_retrieve`）也是同一套。开发新渠道见 [CHANNEL_ADAPTER_GUIDE.md](CHANNEL_ADAPTER_GUIDE.md)。

<a id="7-用-mcp-接入"></a>

## 7. 用 MCP 接入

自己的机器人、智能体平台或 AI 助手（Cursor、Claude 这类）可以通过 MCP 直接用这份知识库，不用再各自写一套对接。服务在 `/mcp` 上提供工具：不绑定任何一个 IM，也不向任何一方推送消息，构建好了由调用方自己来查。

**打开**：在 `config.yaml` 里配令牌（也可以用环境变量 `KW_MCP_TOKEN`、`KW_MCP_OPERATE_TOKEN`），至少配一个才会开放；在配置页里保存后马上生效，不用重启。令牌至少 8 个可打印字符、不含空格，两个令牌不能相同。页面上也可以生成新令牌，生成后只显示一次。

```yaml
mcp_token: "…"          # 只能提问、阅读、查看（给 AI 助手配这个）
mcp_operate_token: "…"  # 还能发起构建和同步，和上面不能相同
```

令牌用长随机串（`openssl rand -hex 32`），不要用口令。给 AI 助手配 `mcp_token`，免得它一次误调用就跑起重构建；只有确实要让它维护知识库的程序才配 `mcp_operate_token`。

**接入**：在客户端里添加一个 Streamable HTTP 类型的 MCP 服务，地址是 `http://<服务地址>:<端口>/mcp`，请求头带 `Authorization: Bearer <令牌>`。令牌只能放在请求头里；写在地址后面的方式不支持，它会留在访问日志里。接进来的程序要能访问到服务的地址。

| 工具 | 做什么 | 令牌 |
| :--- | :--- | :--- |
| `ask_question` | 向知识库提一个问题，立刻返回问询号（`question_id`）；追问时把此前几轮放进 `history` | 只读 |
| `get_answer` | 用问询号取回答；没答完时最多等 50 秒，也可以稍后再取 | 只读 |
| `search_wiki` | 按关键词找页面和命中的行；`rule_refs` 指出其中哪些命中的行是某条规则（冲突议题）所在的位置，`snapshot` 是这次读取依据的版本 | 只读 |
| `read_wiki_page` | 读一页的正文、出处、冲突和裁决状态；`issues` 是这一页上的规则议题，各带当前有效的裁决 | 只读 |
| `list_conflicts` | 去重议题、发布差异、裁决历史、原始冲突行和高优风险清单 | 只读 |
| `get_rule_context` | 查一条规则的团队口径：有效的裁决、是否适用于所问范围、待复核原因、原文定位和版本快照。不调用模型，不写入任何东西 | 只读 |
| `get_wiki_status` | 有没有构建、当前版本（`revision` 和最新裁决序号 `decision_seq`）、语料里还没进入知识库的变动、最近一次构建 | 只读 |
| `list_runs`、`get_run` | 构建历史，一次构建的进度、失败原因和报告 | 只读 |
| `start_build` | 发起构建；全量重建要同时传 `confirm_full=true` | 操作 |
| `sync_feishu` | 预览或同步飞书文档，同步后接着增量构建 | 操作 |

**怎么表现的**：

- 排队与网页、飞书机器人共用 `qa_concurrency`。
- `search_wiki`、`read_wiki_page`、`list_conflicts`、`get_rule_context`、`get_wiki_status` 读知识库时不调用模型，也不写入任何东西，只读令牌就够。
- 每次读取都带 `snapshot`：`knowledge_revision`（知识版本）、`decision_seq`（最新裁决序号）、`effective_decision_digest`（有效裁决的摘要）和 `verification_status`（全库证据核验状态）。两次读取的 `snapshot` 相同，依据就相同。只改裁决、不重建时 `revision` 不变而 `decision_seq` 递增，所以判断期间有没有变化要比较整个 `snapshot`，或者看 `get_wiki_status` 的 `decision_seq`。
- 一次问答通常要几十秒到几分钟，而 MCP 客户端等一次调用常在 60 秒左右就超时，所以提问分两步：`ask_question` 立刻返回，`get_answer` 最多等 50 秒，没好就返回当前状态（排队中第几个，或者正在查），再取一次。回答在服务的内存里保留一小时，服务重启就没了。
- `get_answer` 返回里的 `unanswered` 为 `true`，表示回答以「知识库中未收录」或 "Not in the wiki" 开头：知识库里没有这部分内容。
- `get_answer` 的回答里也带同一个 `snapshot`，以及回答所引用页面上的议题（`conflicts`、`decisions`）和它们的原文定位（`source_details`）。这是回答生成时的依据，之后再取还是原来的，可以和直接读取到的 `snapshot` 比较。

### 核对一条规则：三次调用，不调用模型

团队对一处口径冲突裁决之后，智能体不必问模型，三次调用就能拿到“团队口径是什么、对这次问题适不适用、依据在哪”：

| 顺序 | 调用 | 从结果里取什么 |
| :--- | :--- | :--- |
| 1 | `search_wiki(query="order.close_timeout_sec")` | 命中的页面；`rule_refs` 是规则所在的那几行和它们的议题 ID；`snapshot` |
| 2 | `read_wiki_page(path="entities/order-service.md")` | 核对议题 ID、议题原文、出现位置和来源。候选不止一条、分不清时请人来选 |
| 3 | `get_rule_context(issue_id=<上一步确认的 ID>, scope="普通订单")` | `snapshot` 是否与前两步一致、`applicable_decision`、`review_reasons`、证据定位 |

接法和下面的问答示例一样（官方 Python SDK 2.x）。令牌从环境变量读，不写进代码和日志：

```python
import asyncio
import os

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

URL = "http://127.0.0.1:8080/mcp"
TOKEN = os.environ["KW_MCP_TOKEN"]  # 只读令牌：从环境变量读，不写进代码和日志
SCOPE = "普通订单"                  # 这次问题涉及的适用范围


async def rule_of(client: Client, query: str, scope: str) -> None:
    async def call(name: str, **arguments) -> dict:
        result = await client.call_tool(name, arguments)
        if result.is_error:  # 服务拒绝了这次调用，原因在正文里
            raise RuntimeError(result.content[0].text)
        return result.structured_content

    # 1. 找到页面，以及命中的行里哪些是规则（冲突议题）所在的位置
    found = await call("search_wiki", query=query)
    if not found["rule_refs"]:
        print("没有命中规则行：换个关键词再搜，或用 list_conflicts 看全部议题。")
        return
    path = found["rule_refs"][0]["path"]
    # 2. 读这一页，确认是哪条议题；分不清时请人来选
    page = await call("read_wiki_page", path=path)
    ids = list(dict.fromkeys(i for ref in found["rule_refs"] if ref["path"] == path for i in ref["issue_ids"]))
    if len(ids) != 1:
        print(f"这一页上有 {len(ids)} 条候选议题，请人确认是哪一条：{ids}")
        return
    # 3. 查这条规则：不调用模型
    rule = await call("get_rule_context", issue_id=ids[0], scope=scope)
    if rule["snapshot"] != page["snapshot"]:
        print("读取期间知识库或裁决变了：从第 1 步重新读。")
        return
    decided = rule["applicable_decision"]
    if decided is None:  # 未裁决，或不适用于所问范围：两方口径并列，不替人下结论
        print(f"暂不能给出唯一结论（{', '.join(rule['review_reasons'])}）：")
        for source in rule["sources"]:
            print(f"  {source['title']}：{source.get('quote') or source.get('value')}")
        return
    print(f"按「{decided['scope'] or '未注明范围'}」的团队规则，{rule['topic'][1]} 为 {decided['conclusion']}（{decided['reason']}）。")


async def main() -> None:
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {TOKEN}"},
        timeout=httpx2.Timeout(30.0, read=300.0),
    ) as http_client:
        transport = streamable_http_client(URL, http_client=http_client)
        async with Client(transport) as client:
            await rule_of(client, "order.close_timeout_sec", SCOPE)


try:
    asyncio.run(main())
except Exception as exc:  # 令牌无效或缺失：服务回 401，SDK 把它包在异常组里
    print(f"连不上服务，检查地址和 KW_MCP_TOKEN：{exc!r}")
```

结果有两种。

**未裁决**：`current_decision` 和 `applicable_decision` 都是 `null`，`review_reasons` 里有 `unresolved`。智能体应把两方口径并列说出来，不替人挑一个。上面脚本此时打印：

```text
暂不能给出唯一结论（unresolved, evidence_pending）：
  PRD_订单重构_v2.md：- 用户下单后若 **30 分钟** 内未完成支付，系统应自动关闭订单并释放库存。
  订单服务架构设计_v2.md：- 延迟关单队列配置：`order.close_timeout_sec=900`（15 分钟自动关单）。
```

**已裁决**，且所问范围与裁决声明的一致：`scope_match` 为 `exact`，`applicable_decision` 与 `current_decision` 是同一条裁决。`get_rule_context` 的返回（略去 `text`、`change`、`seq`、`evidence_hash` 四个字段，其余照原样）：

```json
{
  "issue_id": "38dd3cc9ac4735de2126d32a",
  "topic": ["setting", "order.close_timeout_sec"],
  "active": true,
  "status": "resolved",
  "stale": false,
  "ambiguous": false,
  "evidence_status": "pending",
  "requested_scope": "普通订单",
  "scope_match": "exact",
  "review_reasons": ["evidence_pending"],
  "current_decision": {
    "seq": 1,
    "conclusion": "30 分钟",
    "reason": "采用产品需求",
    "scope": "普通订单",
    "actor": "reviewer",
    "at": "2026-12-27T12:25:17.417997+00:00"
  },
  "applicable_decision": {
    "seq": 1,
    "conclusion": "30 分钟",
    "reason": "采用产品需求",
    "scope": "普通订单",
    "actor": "reviewer",
    "at": "2026-12-27T12:25:17.417997+00:00"
  },
  "occurrences": [
    {"path": "entities/order-service.md", "line": 21},
    {"path": "escalations.md", "line": 10}
  ],
  "sources": [
    {
      "doc_slug": "prd-order-v2",
      "title": "PRD_订单重构_v2.md",
      "quote": "- 用户下单后若 **30 分钟** 内未完成支付，系统应自动关闭订单并释放库存。",
      "value": "30 分钟",
      "source_line": 9,
      "approximate": true
    },
    {
      "doc_slug": "design-order-v2",
      "title": "订单服务架构设计_v2.md",
      "quote": "- 延迟关单队列配置：`order.close_timeout_sec=900`（15 分钟自动关单）。",
      "value": "order.close_timeout_sec=900",
      "source_line": 15,
      "approximate": true
    }
  ],
  "snapshot": {
    "knowledge_revision": "files:10:1796993811068518058",
    "decision_seq": 1,
    "effective_decision_digest": "877c06656e15870c4c4e8b97",
    "verification_status": "pending"
  }
}
```

据此可以说“按普通订单的团队规则，未支付 30 分钟后自动关单；下单后第 18 分钟尚未达到超时条件”。同时要说清两点：设计文档仍写着 900 秒；团队裁决不代表生产环境已同步，`verification_status` 或 `evidence_status` 不是 `standard` 时，生产环境是否同步没有证据。`approximate` 为 `true` 的来源，行号是审计按取值估算的，引用前对照原文复核。`occurrences` 里的 `line` 是 Wiki 行号，`source_line` 是原始资料的行号，不要混用。

**会遇到的四种情况**：

| 情况 | 看到什么 | 怎么处理 |
| :--- | :--- | :--- |
| 令牌无效或缺失 | HTTP 401；SDK 抛出异常（`ExceptionGroup`，里面是 `MCPError`） | 检查地址和 `KW_MCP_TOKEN`。令牌只能放在 `Authorization: Bearer` 请求头里 |
| 议题不存在 | `result.is_error` 为真，正文是 `Error executing tool get_rule_context: no issue of that id is on record` | 议题 ID 从 `rule_refs`、`issues` 或 `list_conflicts` 里取。不是 24 位小写十六进制的 ID 同样是 `is_error` |
| 范围不匹配 | `scope_match` 为 `mismatch`（没传 `scope` 时是 `unspecified`）；`current_decision` 仍是那条裁决，但 `applicable_decision` 为 `null`，`review_reasons` 里有 `scope_mismatch` | 不要把裁决说成对所问范围成立：说明裁决策明的范围，缺的范围请人确认 |
| 版本变化 | 第 3 步的 `snapshot` 与前两步不同：重建后 `knowledge_revision` 变，只改裁决时 `decision_seq` 变 | 从第 1 步重新读 |

**没有命中时**：`rule_refs` 为空只说明命中的行里没有规则，不代表知识库里没有这条规则。换个关键词再搜（配置项名、文档里的原词），或者用 `list_conflicts` 看全部议题。不要把第一条搜索片段当作规则。

**什么时候才用 `ask_question`**：要把多个页面的内容综合成一段回答，或者需要自然语言解释时，再用 `ask_question` → `get_answer`。这条路径会调用模型，通常要几十秒；回答里带同样的 `snapshot`，可以和直接读取到的比较。

用官方 Python SDK（2.x）写的问答示例，和官方文档里带请求头的写法一致：

```python
import asyncio

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main() -> None:
    async with httpx2.AsyncClient(
        headers={"Authorization": "Bearer <令牌>"},
        timeout=httpx2.Timeout(30.0, read=300.0),
    ) as http_client:
        transport = streamable_http_client("http://127.0.0.1:8080/mcp", http_client=http_client)
        async with Client(transport) as client:
            asked = (await client.call_tool("ask_question", {"question": "订单服务的超时策略是什么？"})).structured_content
            taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
            if taken["state"] != "done":  # 还在排队或正在查：稍后再取一次
                taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
            print(taken.get("answer") or taken)


asyncio.run(main())
```

`timeout` 那一行要留着：不写的话默认只等 5 秒，一次慢一点的调用就会超时。macOS 开着系统代理（Clash 这类）时，再给 `httpx2.AsyncClient` 加上 `trust_env=False`，否则发往本机服务的请求会交给代理。

**注意**：这个功能依赖 MCP 官方 Python SDK（`mcp`，已写在 `requirements.txt` 里）。

<a id="6-飞书问答机器人"></a>

## 6. 飞书问答机器人

团队成员在飞书里私聊机器人提问，回答的方式和网页里一样：未裁决时列出双方口径和出处，已裁决时先说明结论和依据，可以追问。服务用长连接主动连到飞书收消息，不需要公网地址，也不用配回调地址。

**在飞书开放平台上要做的事**（应用要已经是「企业自建应用」）：

1. 「应用能力」里添加「机器人」。
2. 「权限管理」里开通：`im:message.p2p_msg:readonly`（读取用户发给机器人的单聊消息）和 `im:message:send_as_bot`（以应用的身份发消息）。
3. 「事件与回调」里把订阅方式选成「使用长连接接收事件」，并添加事件「接收消息 v2.0」（`im.message.receive_v1`）。保存时服务要已经连上，所以先做下面第 4 步。
4. 在 `config.yaml` 里打开，然后（重新）启动服务：

   ```yaml
   feishu_bot: true
   sync:
     feishu:
       app_id: "${FEISHU_APP_ID}"
       app_secret: "${FEISHU_APP_SECRET}"
   # 可选：网页的访问地址。配上之后，机器人卡片里会带上「提到的页面」的链接。
   public_url: https://kb.example.com
   ```

5. 发一个新版本，等审核通过。

**怎么用、怎么表现的**：

- 只回答私聊。群聊里的消息这次不回。
- 收到问题先发一张卡片「正在查…」；要排队时改成「排队中」；答完后同一张卡片变成回答加出处。中途出错会写原因。
- 每个私聊各带各的上下文，追问规则和网页一样（`qa_history_turns`、`qa_history_chars`）。上下文只记在服务的内存里，服务重启后清空。
- 飞书文档的出处直接打开原文；回答里提到的 Wiki 页面，在配了 `public_url` 时可以点开。
- 「语料与构建」页的标题旁边显示机器人的状态：已连接、连接中，或者没连上的原因。飞书拒绝时的原因会原样显示（多半是凭据不对，或者没开机器人能力、没订阅事件）。
- 在配置页改了凭据并保存，会重新连接；飞书拒绝之后再保存一次（哪怕配置没变）也会重连。
- 同时回答几个问题沿用 `qa_concurrency`，超出的排队，和网页共用同一个队列。

**注意**：按飞书 SDK 当前的做法，长连接是服务直接连到飞书的，不经过 `HTTPS_PROXY` 这类代理设置，所以服务器要能直接访问飞书。机器人功能依赖飞书官方 SDK（`lark-oapi`，已写在 `requirements.txt` 里）。机器人用的是 `sync.feishu` 的应用凭据，不需要打开 `sync.enabled`。配置了新的 `channels.feishu` 渠道段时，由渠道适配器接管同一个应用，这个兼容机器人自动停用：一个应用只保持一条连接。

## 飞书文档同步

```yaml
sync:
  enabled: true                      # 打开定时轮询与事件触发的同步
  poll_interval_minutes: 60          # 轮询间隔
  debounce_seconds: 600              # 收到文档编辑事件后，合并这段时间内的变更再同步
  full_organize_cron: "0 3 * * 0"    # 每周的全局整理（五段 cron）
  feishu:
    app_id: "${FEISHU_APP_ID}"
    app_secret: "${FEISHU_APP_SECRET}"
    verification_token: "${FEISHU_VERIFICATION_TOKEN}"
    sources:
      - {type: wiki_space, space_id: "7312345678901234567", recursive: true}
      - {type: drive_folder, folder_token: "fldcnExample"}
      - {type: doc_list, tokens: ["doxcnExample"]}
```

- 三种来源：`wiki_space`（知识库，可选 `root_node_token`）、`drive_folder`（文件夹）、`doc_list`（文档列表）；`recursive` 默认 `true`。
- 凭据支持 `${变量名}` 整段引用环境变量，在读取时解析，页面与日志不显示原值。
- **预览变更**（dry run）只列出新增、修改、删除，不写入；**同步**把文档纳入工作区，随后自动发起一次增量构建。网页「语料与构建」页、`POST /api/sync/feishu?dry_run=true|false` 与 MCP 的 `sync_feishu`（默认预览，需要操作令牌）做的是同一件事。
- 配置了 `verification_token` 后，飞书的 `drive.file.edit_v1`、`drive.file.deleted_v1` 事件推到 `/api/webhooks/feishu` 会按 `debounce_seconds` 合并后触发同步。
- 在配置页保存后调度器按新设置重排，不用重启。

## Slack 渠道

Slack 通过渠道适配器接入（Socket Mode，服务主动连出去，不需要公网地址）。默认关闭，SDK 也不在默认依赖里：

```bash
pip install "slack-bolt>=1.20,<2"
```

```yaml
channels:
  slack:
    enabled: true
    bot_token: "${SLACK_BOT_TOKEN}"       # xoxb-…
    app_token: "${SLACK_APP_TOKEN}"       # xapp-…（App-Level Token，用于 Socket Mode）
    reply_scope: "dm"                     # dm | dm_and_mention
    allowed_workspaces: ["T1", "T2"]      # 启用时必填
    allowed_channels: ["C01"]             # dm_and_mention 时必填
```

- 私聊（`message.im`）总会回答；`dm_and_mention` 还会回答频道里的 @ 提及，但只限允许的工作区与频道。
- 创建应用时需要的 Scope：`app_mentions:read`、`im:history`、`im:read`、`im:write`、`chat:write`；事件：`app_mention`、`message.im`；开启 Socket Mode。「渠道与集成」页里有一份可直接粘贴的 App Manifest 模板和分步指引。
- 页面上可以「测试连接」（`auth.test` 与工作区核对）和「重连」；没装 SDK 时页面会提示安装命令。
- 回答以线程消息发出，排队与回答过程中原地更新。

## 事件通知

发布之后新增的冲突、需要复核的裁决、以及没有发布成功的构建失败，可以通过订阅通知维护者。通知内容来自已有记录，**不经过模型**。

| 事件 | 何时触发 |
| --- | --- |
| `conflict.added` | 这次发布里首次出现的议题（基线不算） |
| `decision.stale` | 之前已裁决、这次发布后需要复核的议题 |
| `build.failed` | 一次运行以失败结束且没有发布 |

目标在**部署侧**登记，凭据只以环境变量名出现：

```yaml
notifications:
  enabled: true
  targets:
    - id: kb-owner
      type: feishu                          # 飞书私聊卡片
      recipient_env: KW_FEISHU_OWNER_OPEN_ID
      events: [conflict.added, decision.stale, build.failed]
      detail: summary                       # summary | detailed（详细最多 3 条）
    - id: ops
      type: webhook                         # 签名的 HTTPS Webhook
      url_env: KW_OPS_WEBHOOK_URL
      secret_env: KW_OPS_WEBHOOK_SECRET
      events: [build.failed]
```

- 页面上只能做选择：开关、每个目标订阅哪些事件、摘要还是详细，以及发送一条测试通知。登记目标与凭据要改部署配置。
- Webhook 用 HMAC-SHA256 签名：请求头 `X-Kwiki-Timestamp` 与 `X-Kwiki-Signature: sha256=<hex>`，签名内容是 `时间戳 + "." + 原始请求体`，密钥为 `secret_env` 指向的值。只允许 HTTPS，不接受内网与回环地址，不跟随重定向。
- 投递记录在 `workspace/notify/deliveries.sqlite3`，按 30 秒、120 秒、600 秒退避重试，第 4 次失败或遇到永久性错误后放弃并在页面写明原因。发送前会再核对一次：待复核事项已经被处理就不再提醒。
- 内置示例不向外投递，也不能发测试通知。

## 其他渠道与工作流平台

- 钉钉、企微、Discord、Teams 等**尚未内置**。仓库里的 [`examples/echo_adapter.py`](../examples/echo_adapter.py) 是一个不依赖任何 SDK 的最小适配器，照着 [CHANNEL_ADAPTER_GUIDE.md](CHANNEL_ADAPTER_GUIDE.md) 的五条约定（隔离键、及时交棒、幂等投递、代际句柄、配置形状）可以实现新的渠道。
- Dify、n8n 等工作流平台可以直接使用上面的 MCP 端点，或 `/api/query` REST 接口（它在代码里没有令牌校验，同样要放在反向代理之后）。

## 对外暴露之前

- `KW_ADMIN_TOKEN` 保护维护者操作（模型设置、配置、Prompt、渠道、通知），`KW_AUDIT_TOKENS` 保护裁决写入；两种令牌不能混用。
- 同步、构建、文档上传、回滚与问答接口在代码里**没有**令牌校验。对外暴露管理端口前，请先配置访问控制与请求限额，把服务放在带鉴权的 HTTPS 反向代理之后。
