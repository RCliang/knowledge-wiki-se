# Integration guide: MCP, Feishu, Slack, and event notifications

[中文](INTEGRATIONS.md) · [English](INTEGRATIONS.en.md) · [Back to README](../README.md)

| Entry | Purpose | Requires |
| --- | --- | --- |
| MCP (`/mcp`) | Let AI assistants, agents, and workflow platforms use this knowledge base | `mcp_token` or `mcp_operate_token` |
| Feishu Q&A bot | Ask questions in a Feishu direct message | Feishu custom app |
| Feishu document sync | Bring documents from Feishu wikis and folders into the build | Feishu app and sync sources |
| Slack channel | Ask in Slack by direct message or @ mention | Slack app (Socket Mode) and `slack-bolt` |
| Event notifications | Notify maintainers about new conflicts, decisions pending re-review, and failed builds | Notification targets registered on the deployment side |

All entries share the same Q&A core: before a decision, both sides' positions and their sources are listed; after a decision, the conclusion and its basis come first. The concurrency cap (`qa_concurrency`) and the retrieval before answering (`qa_retrieve`) are shared as well. To develop a new channel, see [CHANNEL_ADAPTER_GUIDE.en.md](CHANNEL_ADAPTER_GUIDE.en.md).

<a id="7-用-mcp-接入"></a>

## 7. Connect over MCP

Your own bot, agent platform, or AI assistant (Cursor, Claude, and the like) can use this knowledge base directly over MCP instead of each writing its own integration. The service serves its tools at `/mcp`: it is tied to no IM, pushes messages to no one, and once a build is done, querying is up to the caller.

**Enable**: set the tokens in `config.yaml` (the environment variables `KW_MCP_TOKEN` and `KW_MCP_OPERATE_TOKEN` also work); at least one must be configured before the endpoint opens. Saving on the settings page takes effect immediately, no restart needed. A token is at least 8 printable characters with no spaces, and the two tokens must not be identical. You can also generate a new token on the page; it is shown only once after generation.

```yaml
mcp_token: "…"          # ask, read and look only (give assistants this one)
mcp_operate_token: "…"  # can also start builds and syncs; must differ from the one above
```

Use a long random string for the tokens (`openssl rand -hex 32`), not a passphrase. Give AI assistants `mcp_token` so that one mistaken call cannot kick off a full rebuild; configure `mcp_operate_token` only for programs that genuinely need to maintain the knowledge base.

**Connect**: in the client, add an MCP server of type Streamable HTTP at `http://<server address>:<port>/mcp`, with the header `Authorization: Bearer <token>`. The token may only go into the request header; passing it in the URL is not supported, because it would end up in access logs. The program connecting in must be able to reach the service's address.

| Tool | What it does | Token |
| :--- | :--- | :--- |
| `ask_question` | Ask the knowledge base one question; returns the question id (`question_id`) immediately; for follow-ups, put the earlier turns into `history` | read-only |
| `get_answer` | Fetch the answer for a question id; if it is not ready, waits up to 50 seconds, or you can fetch again later | read-only |
| `search_wiki` | Find pages and the matching lines by keyword; `rule_refs` names the lines found where a rule (a conflict issue) stands, and `snapshot` is the version this reading was made from | read-only |
| `read_wiki_page` | Read a page's body, sources, conflicts, and decision status; `issues` are the rule issues on this page, each with the decision in force on it | read-only |
| `list_conflicts` | Deduplicated conflict issues, release changes, decision history, original conflict lines, and the high-priority escalations | read-only |
| `get_rule_context` | Look up a rule as the team settled it: the decision in force, whether it covers the scope asked about, what waits to be reviewed, where the evidence is, and the version snapshot. Calls no model and writes nothing | read-only |
| `get_wiki_status` | Whether a build exists, the current version (`revision` and the newest decision's number, `decision_seq`), changes in the corpus that have not yet entered the knowledge base, and the most recent build | read-only |
| `list_runs`, `get_run` | Build history; one build's progress, failure reason, and report | read-only |
| `start_build` | Start a build; a full rebuild additionally requires passing `confirm_full=true` | operate |
| `sync_feishu` | Preview or sync Feishu documents, then continue with an incremental build after syncing | operate |

**How it behaves**:

- Queueing shares `qa_concurrency` with the web page and the Feishu bot.
- `search_wiki`, `read_wiki_page`, `list_conflicts`, `get_rule_context`, and `get_wiki_status` call no model and write nothing when they read the knowledge base; the reading token is enough for them.
- Every reading carries a `snapshot`: `knowledge_revision` (the version of the knowledge), `decision_seq` (the newest decision's number), `effective_decision_digest` (a digest of the decisions in force), and `verification_status` (how the evidence stands over the whole library). Two readings with the same `snapshot` were made from the same knowledge and the same decisions. When a decision alone changes, `revision` stays and `decision_seq` moves on; so to tell whether anything changed in between, compare the whole `snapshot`, or read `decision_seq` from `get_wiki_status`.
- One Q&A round usually takes tens of seconds to a few minutes, while MCP clients often time out a single call after about 60 seconds. Asking therefore runs in two steps: `ask_question` returns immediately, and `get_answer` waits up to 50 seconds; if the answer is not ready it returns the current state (its position in the queue, or that retrieval is in progress) and you fetch again. Answers stay in the service's memory for one hour and are gone after a restart.
- When `unanswered` is `true` in the `get_answer` response, the answer starts with 「知识库中未收录」 ("Not in the wiki"): the knowledge base does not cover that content.
- An answer from `get_answer` carries the same `snapshot`, beside the issues on the pages the answer names (`conflicts`, `decisions`) and where their evidence is written (`source_details`). That is what the answer was generated from; fetching it again gives the same, and it can be compared with a `snapshot` read directly.

### Checking a rule: three calls, no model

Once the team has ruled on a conflict, an agent need not ask the model. Three calls give it what the team's rule is, whether it covers the question at hand, and where the evidence is:

| Step | Call | What to take from the result |
| :--- | :--- | :--- |
| 1 | `search_wiki(query="order.close_timeout_sec")` | The pages found; `rule_refs`, the lines where a rule stands and their issue ids; `snapshot` |
| 2 | `read_wiki_page(path="entities/order-service.md")` | Check the issue id, the issue's text, where it stands, and its sources. When more than one candidate could be meant and they cannot be told apart, a person chooses |
| 3 | `get_rule_context(issue_id=<the id confirmed above>, scope="普通订单")` | Whether `snapshot` matches the first two steps; `applicable_decision`; `review_reasons`; where the evidence is |

Connect the same way as in the Q&A example below (official Python SDK 2.x). The token comes from the environment, never from the code:

```python
import asyncio
import os

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

URL = "http://127.0.0.1:8080/mcp"
TOKEN = os.environ["KW_MCP_TOKEN"]  # the reading token, read from the environment
SCOPE = "普通订单"                  # the scope this question is about, as the ruling named it


async def rule_of(client: Client, query: str, scope: str) -> None:
    async def call(name: str, **arguments) -> dict:
        result = await client.call_tool(name, arguments)
        if result.is_error:  # the service refused the call; the reason is the text
            raise RuntimeError(result.content[0].text)
        return result.structured_content

    # 1. Find the page, and which of the lines found are where a rule stands.
    found = await call("search_wiki", query=query)
    if not found["rule_refs"]:
        print("No rule among the lines found: search with other words, or list every issue with list_conflicts.")
        return
    path = found["rule_refs"][0]["path"]
    # 2. Read the page and confirm which issue is meant; when it is not clear, a person chooses.
    page = await call("read_wiki_page", path=path)
    ids = list(dict.fromkeys(i for ref in found["rule_refs"] if ref["path"] == path for i in ref["issue_ids"]))
    if len(ids) != 1:
        print(f"{len(ids)} candidate issues on this page; a person has to choose: {ids}")
        return
    # 3. Ask about the rule. No model is called.
    rule = await call("get_rule_context", issue_id=ids[0], scope=scope)
    if rule["snapshot"] != page["snapshot"]:
        print("The knowledge base or a decision changed while reading: start again from step 1.")
        return
    decided = rule["applicable_decision"]
    if decided is None:  # undecided, or not for this scope: both sides, and no conclusion of our own
        print(f"No single conclusion yet ({', '.join(rule['review_reasons'])}):")
        for source in rule["sources"]:
            print(f"  {source['title']}: {source.get('quote') or source.get('value')}")
        return
    print(f"By the team's rule for {decided['scope'] or 'the scope it named'}, {rule['topic'][1]} is "
          f"{decided['conclusion']} ({decided['reason']}).")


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
except Exception as exc:  # a missing or unknown token: 401, wrapped by the SDK
    print(f"Could not connect; check the address and KW_MCP_TOKEN: {exc!r}")
```

There are two outcomes.

**Undecided**: `current_decision` and `applicable_decision` are both `null`, and `review_reasons` holds `unresolved`. The agent gives both sides and picks neither. The script above then prints:

```text
No single conclusion yet (unresolved, evidence_pending):
  PRD_订单重构_v2.md: - 用户下单后若 **30 分钟** 内未完成支付，系统应自动关闭订单并释放库存。
  订单服务架构设计_v2.md: - 延迟关单队列配置：`order.close_timeout_sec=900`（15 分钟自动关单）。
```

**Decided**, and the scope asked about is the one the ruling named: `scope_match` is `exact`, and `applicable_decision` is the same decision as `current_decision`. What `get_rule_context` returns (`text`, `change`, `seq`, and `evidence_hash` left out; the rest as it came):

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

From this the agent may say: "By the team's rule for ordinary orders, an unpaid order closes 30 minutes after it was placed; at minute 18 the timeout has not been reached." Two things are to be said with it: the design document still says 900 seconds, and a team ruling is not evidence that production was updated — when `verification_status` or `evidence_status` is not `standard`, whether production matches is unknown. A source with `approximate: true` has a line number the audit estimated from the value; check it against the document before quoting it. The `line` in `occurrences` is a line of the wiki; `source_line` is a line of the original document. Do not mix them up.

**Four things that come up**:

| What | What you see | What to do |
| :--- | :--- | :--- |
| Missing or unknown token | HTTP 401; the SDK raises (`ExceptionGroup`, holding an `MCPError`) | Check the address and `KW_MCP_TOKEN`. The token goes only into the `Authorization: Bearer` request header |
| No such issue | `result.is_error` is true, and the text is `Error executing tool get_rule_context: no issue of that id is on record` | Take issue ids from `rule_refs`, `issues`, or `list_conflicts`. An id that is not 24 lowercase hexadecimal characters is an `is_error` too |
| Scope mismatch | `scope_match` is `mismatch` (`unspecified` when no `scope` was passed); `current_decision` is still the decision, but `applicable_decision` is `null` and `review_reasons` holds `scope_mismatch` | Do not present the decision as holding for the scope asked about: say which scope the ruling named, and have a person confirm the one that is missing |
| The version changed | The `snapshot` of step 3 differs from the first two steps: `knowledge_revision` moved after a rebuild, `decision_seq` moved after a decision alone | Read again from step 1 |

**When nothing is found**: an empty `rule_refs` means only that no rule stands on the lines found, not that the knowledge base has no such rule. Search with other words (the name of the setting, a word from the document), or look at every issue with `list_conflicts`. Never take the first search snippet as the rule.

**When to use `ask_question`**: only to draw several pages together into one answer, or when a natural-language explanation is needed — `ask_question` → `get_answer`. That path calls the model and usually takes tens of seconds; the answer carries the same `snapshot`, so it can be compared with what was read directly.

Example calls for Q&A written with the official Python SDK (2.x), matching the header-based style of the official documentation:

```python
import asyncio

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main() -> None:
    async with httpx2.AsyncClient(
        headers={"Authorization": "Bearer <token>"},
        timeout=httpx2.Timeout(30.0, read=300.0),
    ) as http_client:
        transport = streamable_http_client("http://127.0.0.1:8080/mcp", http_client=http_client)
        async with Client(transport) as client:
            asked = (await client.call_tool("ask_question", {"question": "What is the order service's timeout policy?"})).structured_content
            taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
            if taken["state"] != "done":  # still queued or being answered: fetch again later
                taken = (await client.call_tool("get_answer", {"question_id": asked["question_id"]})).structured_content
            print(taken.get("answer") or taken)


asyncio.run(main())
```

Keep the `timeout` line: without it the default is to wait only 5 seconds, and one slightly slow call will time out. On macOS with a system proxy enabled (Clash and the like), also add `trust_env=False` to `httpx2.AsyncClient`; otherwise requests to the local service are handed to the proxy.

**Note**: this feature depends on the official MCP Python SDK (`mcp`, already listed in `requirements.txt`).

<a id="6-飞书问答机器人"></a>

## 6. Feishu Q&A bot

Team members direct-message the bot in Feishu to ask questions, and answers behave like on the web page: before a decision, both sides' positions and their sources are listed; after a decision, the conclusion and its basis come first; follow-up questions are supported. The service connects out to Feishu over a long connection to receive messages, so it needs no public address and no callback URL.

**What to do on the Feishu Open Platform** (the app must already be a custom app):

1. Add the bot: Capabilities → Bot (应用能力 → 机器人).
2. Under Permissions (权限管理), enable `im:message.p2p_msg:readonly` (read the direct messages users send to the bot) and `im:message:send_as_bot` (send messages as the app).
3. Under Events & callbacks (事件与回调), set the subscription method to "Use long connection to receive events" (使用长连接接收事件), and add the "Receive messages v2.0" event (`im.message.receive_v1`). The service must already be connected when you save, so do step 4 below first.
4. Turn it on in `config.yaml`, then (re)start the service:

   ```yaml
   feishu_bot: true
   sync:
     feishu:
       app_id: "${FEISHU_APP_ID}"
       app_secret: "${FEISHU_APP_SECRET}"
   # Optional: the public address of the web pages. With it, the bot's cards link to the pages they mention.
   public_url: https://kb.example.com
   ```

5. Release a new app version and wait for the review to pass.

**How to use it, and how it behaves**:

- It answers direct messages only; group chat messages are left unanswered for now.
- When a question arrives, the bot first sends a "Looking it up…" card; if it has to queue, the card changes to "In queue"; once the answer is ready, the same card becomes the answer plus its sources. If something fails midway, the reason is written there.
- Each direct message keeps its own context, and the follow-up rules are the same as the web page's (`qa_history_turns`, `qa_history_chars`). Context is kept only in the service's memory and is cleared when the service restarts.
- Citations from Feishu documents open the original document directly; wiki pages mentioned in an answer are clickable when `public_url` is configured.
- The "Documents & builds" page shows the bot's status next to the page title: connected, connecting, or the reason it is not connected. The reason Feishu gives on rejection is shown as is (usually wrong credentials, or the bot capability or event subscription is missing).
- Changing the credentials on the settings page and saving reconnects; after a Feishu rejection, saving again (even with unchanged settings) also reconnects.
- Answering several questions at once follows `qa_concurrency`; the excess queue up and share the same queue as the web page.

**Note**: with the current Feishu SDK, the long connection goes from the service straight to Feishu and does not pass through proxy settings such as `HTTPS_PROXY`, so the server must be able to reach Feishu directly. The bot depends on the official Feishu SDK (`lark-oapi`, already listed in `requirements.txt`). The bot uses the app credentials from `sync.feishu`; `sync.enabled` does not need to be on. When a new `channels.feishu` channel section is configured, the channel adapter takes over the same app and this compatibility bot disables itself automatically: one app keeps a single connection.

## Feishu document sync

```yaml
sync:
  enabled: true                      # turn on scheduled polling and event-triggered sync
  poll_interval_minutes: 60          # polling interval
  debounce_seconds: 600              # after a document-edit event, merge the changes in this window before syncing
  full_organize_cron: "0 3 * * 0"    # weekly global organize (five-field cron)
  feishu:
    app_id: "${FEISHU_APP_ID}"
    app_secret: "${FEISHU_APP_SECRET}"
    verification_token: "${FEISHU_VERIFICATION_TOKEN}"
    sources:
      - {type: wiki_space, space_id: "7312345678901234567", recursive: true}
      - {type: drive_folder, folder_token: "fldcnExample"}
      - {type: doc_list, tokens: ["doxcnExample"]}
```

- Three source types: `wiki_space` (a Feishu wiki, optional `root_node_token`), `drive_folder` (a folder), and `doc_list` (a list of documents); `recursive` defaults to `true`.
- Credentials support `${VAR_NAME}` references that substitute a whole environment variable, resolved at read time; pages and logs never show the original values.
- **Preview changes** (dry run) only lists additions, modifications, and deletions and writes nothing; **Sync** brings the documents into the workspace and then automatically starts an incremental build. The web "Documents & builds" page, `POST /api/sync/feishu?dry_run=true|false`, and the MCP `sync_feishu` tool (preview by default, requires the operate token) all do the same thing.
- Once `verification_token` is configured, Feishu's `drive.file.edit_v1` and `drive.file.deleted_v1` events pushed to `/api/webhooks/feishu` trigger a sync after being merged over `debounce_seconds`.
- After you save on the settings page, the scheduler is rearranged to the new settings without a restart.

## Slack channel

Slack connects through the channel adapter (Socket Mode: the service connects out, so no public address is needed). It is off by default, and the SDK is not among the default dependencies:

```bash
pip install "slack-bolt>=1.20,<2"
```

```yaml
channels:
  slack:
    enabled: true
    bot_token: "${SLACK_BOT_TOKEN}"       # xoxb-…
    app_token: "${SLACK_APP_TOKEN}"       # xapp-… (App-Level Token, for Socket Mode)
    reply_scope: "dm"                     # dm | dm_and_mention
    allowed_workspaces: ["T1", "T2"]      # required when enabled
    allowed_channels: ["C01"]             # required with dm_and_mention
```

- Direct messages (`message.im`) are always answered; `dm_and_mention` also answers @ mentions in channels, but only in the allowed workspaces and channels.
- Scopes needed when creating the app: `app_mentions:read`, `im:history`, `im:read`, `im:write`, `chat:write`; events: `app_mention`, `message.im`; enable Socket Mode. The "Channels and integrations" page has a ready-to-paste App Manifest template and step-by-step instructions.
- The page offers "Test connection" (checks the workspace via `auth.test`) and "Reconnect"; when the SDK is not installed, the page shows the install command.
- Answers are sent as thread replies and updated in place while queueing and while the answer is being produced.

## Event notifications

Conflicts newly added after a publication, decisions that need re-review, and failed builds that did not make it into a publication can be sent to maintainers by subscription. Notification content comes from existing records and **never passes through the model**.

| Event | When it fires |
| --- | --- |
| `conflict.added` | An issue appearing for the first time in this publication (the baseline does not count) |
| `decision.stale` | An issue decided earlier that needs re-review after this publication |
| `build.failed` | A run that ended in failure with no publication |

Targets are registered on the **deployment side**, and credentials appear only as environment variable names:

```yaml
notifications:
  enabled: true
  targets:
    - id: kb-owner
      type: feishu                          # Feishu direct-message card
      recipient_env: KW_FEISHU_OWNER_OPEN_ID
      events: [conflict.added, decision.stale, build.failed]
      detail: summary                       # summary | detailed (at most 3 issues)
    - id: ops
      type: webhook                         # signed HTTPS webhook
      url_env: KW_OPS_WEBHOOK_URL
      secret_env: KW_OPS_WEBHOOK_SECRET
      events: [build.failed]
```

- The page only offers choices: the on/off switch, which events each target subscribes to, summary or detailed, and sending one test notification. Registering targets and credentials requires editing the deployment configuration.
- Webhooks are signed with HMAC-SHA256: headers `X-Kwiki-Timestamp` and `X-Kwiki-Signature: sha256=<hex>`; the signed content is `timestamp + "." + raw request body`, and the key is the value `secret_env` points to. Only HTTPS is allowed, intranet and loopback addresses are rejected, and redirects are not followed.
- Deliveries are recorded in `workspace/notify/deliveries.sqlite3` and retried with backoff at 30 seconds, 120 seconds, and 600 seconds; after the 4th failure or on a permanent error it gives up and states the reason on the page. Before sending it checks once more: if an item pending re-review has already been handled, no reminder is sent.
- The built-in sample does not deliver anything outward and cannot send test notifications.

## Other channels and workflow platforms

- DingTalk, WeCom, Discord, Teams, and others are **not built in yet**. [`examples/echo_adapter.py`](../examples/echo_adapter.py) in the repository is a minimal adapter that depends on no SDK; following the five conventions of [CHANNEL_ADAPTER_GUIDE.en.md](CHANNEL_ADAPTER_GUIDE.en.md) (isolation keys, handing off promptly, idempotent delivery, generational handles, configuration shape) you can implement new channels.
- Workflow platforms such as Dify and n8n can use the MCP endpoint above directly, or the `/api/query` REST endpoint (it has no token check in the code, so it likewise belongs behind a reverse proxy).

## Before exposing the service

- `KW_ADMIN_TOKEN` protects maintainer operations (model settings, configuration, prompts, channels, notifications), and `KW_AUDIT_TOKENS` protects decision writes; the two kinds of token must not be mixed.
- The sync, build, document upload, rollback, and Q&A endpoints have **no** token check in the code. Before exposing the admin port to the outside, configure access control and request limits first, and put the service behind an authenticating HTTPS reverse proxy.
