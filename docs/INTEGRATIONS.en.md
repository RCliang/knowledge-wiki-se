# Integration guide: MCP, Feishu, Slack, and event notifications

[中文](INTEGRATIONS.md) · [English](INTEGRATIONS.en.md) · [Back to README](../README.en.md)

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
| `search_wiki` | Find pages and the matching lines by keyword | read-only |
| `read_wiki_page` | Read a page's body, sources, conflicts, and decision status | read-only |
| `list_conflicts` | Deduplicated conflict issues, release changes, decision history, original conflict lines, and the high-priority escalations | read-only |
| `get_wiki_status` | Whether a build exists, the current version, changes in the corpus that have not yet entered the knowledge base, and the most recent build | read-only |
| `list_runs`, `get_run` | Build history; one build's progress, failure reason, and report | read-only |
| `start_build` | Start a build; a full rebuild additionally requires passing `confirm_full=true` | operate |
| `sync_feishu` | Preview or sync Feishu documents, then continue with an incremental build after syncing | operate |

**How it behaves**:

- Queueing shares `qa_concurrency` with the web page and the Feishu bot.
- One Q&A round usually takes tens of seconds to a few minutes, while MCP clients often time out a single call after about 60 seconds. Asking therefore runs in two steps: `ask_question` returns immediately, and `get_answer` waits up to 50 seconds; if the answer is not ready it returns the current state (its position in the queue, or that retrieval is in progress) and you fetch again. Answers stay in the service's memory for one hour and are gone after a restart.
- When `unanswered` is `true` in the `get_answer` response, the answer starts with 「知识库中未收录」 ("Not in the wiki"): the knowledge base does not cover that content.

Example calls written with the official Python SDK (2.x), matching the header-based style of the official documentation:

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
