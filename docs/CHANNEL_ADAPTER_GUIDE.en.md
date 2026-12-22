# Writing a chat channel adapter for kwiki

> For developers who want to bring DingTalk, WeCom, Discord, Teams — or any chat platform — to
> kwiki. By the end of this page you can write an adapter that passes the shared protocol tests
> without touching the answering service. 中文版：[CHANNEL_ADAPTER_GUIDE.md](CHANNEL_ADAPTER_GUIDE.md)。

## What you build, and what you don't

Answering is one service — [`kwiki/answer_service.py`](../kwiki/answer_service.py): the queue and
its limit, the pinned view of the knowledge, the retrieval, the events. You do **not** touch it,
nor the models, the builds or the audit. You write one translation layer:

| You implement | The protocol in `kwiki/channels/base.py` |
| --- | --- |
| platform event → `IncomingQuestion` | parsed by the adapter, with the isolation keys |
| the protocol's pending/queued/busy → platform messages | `send_pending` / `update_queued` |
| the answer event → platform messages | `update_answer` / `update_error` |
| the connection's life | `start` / `stop` / `reload` / `status` / `test_connection` |

Queuing, deduplication, conversation context, rate-limiting, retries and permission re-checks are
the [`ConversationHub`](../kwiki/channels/hub.py)'s; start, stop and generations are the
[`ChannelManager`](../kwiki/channels/manager.py)'s. Reference implementations:
[Feishu](../kwiki/channels/feishu.py) (long connection) and [Slack](../kwiki/channels/slack.py)
(Socket Mode).

## Five rules

### 1. Isolation keys come from the platform's own ids

`IncomingQuestion`'s `(channel, tenant_id, installation_id)` is the basis of everything —
deduplication, conversations, delivery all stop at it. Rules:

- Use the platform's **native** tenant/workspace/app ids; do not invent your own.
- When the platform names none, use a **stable, verified** stand-in (your configured app id, say) —
  **never merge an unknown tenant into an empty string**.
- Deduplicate by the platform's event id; only when the older interface has none may you dedupe by
  the message id within one installation (Feishu does exactly this).

### 2. Hand an event over at once; never wait in the platform's callback

The callback windows are short (Feishu waits three seconds; a Slack envelope wants its ack soon).
Your event handler does three things only: parse the `IncomingQuestion`, drop what is not a
question, and call `on_question(question)` — the **synchronous** submitter the manager hands you,
which places the question on the service's own loop. Do **not** `await` the model or the network on
the platform's thread. Acknowledging the envelope is the platform SDK's business, separate from the
message's, the thread's and the event's own ids.

### 3. Every delivery is idempotent; temporary and permanent errors are told apart

Give `send_pending` the platform's idempotency key when there is one (Feishu: the message id as
uuid), so a platform's resend of an event costs no second card. A failed delivery raises
`DeliveryError`: `retry_after=…` says the platform itself named a wait (a rate limit),
`permanent=True` says no retry can mend it (a revoked token, the bot removed from the chat). The
hub retries temporary errors with backoff, ends permanent ones outright, and **re-checks permission
before each retry** — you implement none of that.

### 4. Connections are generational; a late callback never overwrites the new state

Store the `generation` that `start`/`reload` hands you into every `DeliveryHandle` you mint. When
credentials or receiving scopes change, the hub cancels the old generation's in-flight work — your
side of the bargain: clean up timers, threads and tasks on stop, and never let a late old callback
write over the new standing.

### 5. Configuration follows the `channels.settings` shape

A channel's settings live under `channels.<name>` in `config.yaml`; credentials may be complete
`${VAR}` references into the environment, resolved by
[`kwiki/channels/settings.py`](../kwiki/channels/settings.py). The conventions: not enabled — a
missing SDK and missing credentials are fine; enabled — name what is missing in `problem`. The form
fields match what `DECLARED` (in [server.py](../kwiki/server.py)) declares for the channel.

## The smallest example

[`examples/echo_adapter.py`](../examples/echo_adapter.py) is a complete, protocol-passing minimal
adapter: an "echo" channel that posts the question back. No real platform is attached, but every
method of the protocol is really implemented — start from it.

```bash
# run its protocol test
python -m pytest tests/test_example_adapter.py -q
```

## How you prove you broke nothing

```bash
python -m pytest -q              # the backend in full (channels, hub, manager, slack, feishu)
cd web && pnpm test && pnpm run build   # the frontend
```

Test your adapter against a fake platform (see `Plugged` and `SlackPlugged` in
`tests/test_channels.py`): replace the few platform-touching points — `_platform`, `_post`,
`_update` — and let everything else run as real code. **Never** connect to a real platform in
tests.

## Version compatibility

- The protocol is what `kwiki/channels/base.py` says; `PendingMessage.state`, the `DeliveryError`
  semantics and the `IncomingQuestion` fields are documented in place.
- Dependencies: import the SDK **lazily** (inside methods) and leave a commented line in the
  optional section at the end of `requirements.txt` (as `slack-bolt>=1.20,<2` has): it is not
  installed by default, and `is_available()` and `install_hint` tell the page what to pip install.
- Naming: the class is `XxxAdapter`, the module the platform's lower-case name
  (`dingtalk.py` / `wecom.py` / …), registered in `kwiki/channels/__init__.py` under `ADAPTERS` and
  `adapter_for`.

## Contributing

1. Open an issue naming the platform and its reach (Socket Mode / webhook / polling); wait for a
   maintainer's nod on the design.
2. On a branch: the adapter, its tests (a fake platform), and this guide's matching section, in
   both languages.
3. The PR merges when the full checks above pass. `good first issue` items follow
   [the template](../.github/ISSUE_TEMPLATE/adapter.md) — usually the step from `EchoAdapter` to a
   real platform.

When in doubt, read section 4 (messages, delivery and their lifetime) of the
[architecture plan](渠道与集成架构设计方案.md) — it is the "why" behind these rules.
