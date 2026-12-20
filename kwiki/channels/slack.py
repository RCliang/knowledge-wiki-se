"""The Slack channel: Socket Mode, the messages a bot is sent, and the Block Kit answers it leaves.

The service connects out to Slack itself, over Socket Mode — no address Slack could call. A
question arrives as a direct message, or as a mention in a channel the configuration has allowed
with a receiving scope that says so; the answer is posted in the thread the question was asked
in. The envelope a Socket Mode event arrives in is acknowledged by the platform handler itself,
separate from the event's own ids: the one deduplicates what Slack sends, the other only says
Slack that we took it.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re

from .base import DeliveryError, DeliveryHandle, IncomingQuestion, PendingMessage
from .formatting import cleaned

log = logging.getLogger(__name__)

MENTION = re.compile(r"<@[A-Za-z0-9]+>\s*")  # the bot's own name, as a channel message spells it


def incoming_of(body: dict, config: dict) -> IncomingQuestion | None:
    """A question as the protocol sees it, from an event the platform handed over in its envelope —
    or None when there is nothing in it to answer: another subtype, a message of the bot's own, or
    a mention in a channel the configuration has not allowed. The envelope's `team_id` and the
    event's own `channel` and `ts` are the isolation keys; a message without a thread of its own
    is the root of one."""
    event = body.get("event") or {}
    kind = body.get("type") or ""
    if event.get("subtype") or event.get("bot_id") or not event.get("user"):
        return None  # an edit, a bot's own message, or nothing anyone said
    channel, team = str(event.get("channel") or ""), str(body.get("team_id") or event.get("team") or "")
    api_app = str(body.get("api_app_id") or "")
    if kind == "app_mention":
        scope = "channel"
        question = MENTION.sub("", str(event.get("text") or "")).strip()
        allowed = config.get("reply_scope") == "dm_and_mention"
        workspaces = [str(item) for item in (config.get("allowed_workspaces") or [])]
        channels = [str(item) for item in (config.get("allowed_channels") or [])]
        if not (allowed and team in workspaces and channel in channels):
            return None  # not ours to answer where it was said
        thread = str(event.get("thread_ts") or event.get("ts") or "")  # a mention of no thread is its own root
    elif kind == "message" and event.get("channel_type") == "im":
        scope = "dm"
        question = str(event.get("text") or "").strip()
        thread = str(event.get("thread_ts") or "")  # a dm reply is a message; a dm thread, a thread
    else:
        return None
    if not question:
        return None
    return IncomingQuestion("slack", team, api_app or team, channel, scope, str(event.get("user")),
                            str(body.get("event_id") or event.get("ts") or ""), str(event.get("ts") or ""),
                            question, thread_id=thread)


def _plain(blocks: list) -> str:
    """What a notification shows when it cannot show the blocks."""
    for block in blocks:
        if block.get("type") == "section":
            return str(block.get("text", {}).get("text", ""))
    return ""


def _section(text: str) -> dict:
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


class SlackAdapter:
    """Slack over the channel protocol: one Socket Mode connection, private chats by default, and
    channel mentions only where the configuration allows them. The platform's own SDK is the
    adapter's to import, and only when it connects."""

    name = "slack"
    install_hint = "slack-bolt>=1.20,<2"

    def __init__(self):
        self._config: dict = {}
        self._generation = 0
        self._public_url = ""
        self._on_question = None
        self._app = None
        self._handler = None
        self._task = None
        self._stopping = False

    def is_available(self) -> bool:
        try:
            import slack_bolt  # noqa: F401
        except ImportError:
            return False
        return True

    def start(self, config: dict, on_question, generation: int) -> None:
        """Connects out to Slack as the configuration says, and hands each arriving event over at
        once. The connection lives on the service's own loop, as a task of its own."""
        self.stop()
        self._stopping = False
        self._config, self._generation = dict(config), generation
        self._public_url = cleaned(str(config.get("public_url") or ""))
        self._on_question = on_question
        self._app = self._platform(config)
        loop = asyncio.get_running_loop()
        self._task = loop.create_task(self._serve())

    def _platform(self, config: dict):
        """The bolt app with its handlers on it — the platform's own shape, imported only here."""
        from slack_bolt.async_app import AsyncApp

        app = AsyncApp(token=str(config.get("bot_token") or ""))
        app.event("message")(self._bolt_event)
        app.event("app_mention")(self._bolt_event)
        return app

    async def _serve(self) -> None:
        """Serves the Socket Mode connection until it is stopped — connecting, acknowledging each
        envelope itself, and dispatching each event to the handlers."""
        from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler

        self._handler = AsyncSocketModeHandler(self._app, str(self._config.get("app_token") or ""))
        try:
            await self._handler.handle_async()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self._stopping:
                log.error("the Slack socket ended: %s", exc)

    async def _bolt_event(self, body: dict) -> None:
        """One event bolt handed over, already acknowledged at the envelope: read and passed on at
        once — the model is not one of the things Slack waits for."""
        self.take(body)

    def take(self, body: dict) -> None:
        """One event as its envelope carries it, whatever thread or loop it arrived on: read at
        once, and passed on when it is a question for this service to answer."""
        try:
            question = incoming_of(body, self._config)
            if question is not None and self._on_question is not None:
                self._on_question(question)
        except Exception:
            log.exception("the Slack channel could not take up an event")

    def stop(self) -> None:
        """Puts the connection away: the task cancelled, the socket closed, the best way the SDK
        offers — an adapter that never started stops as nothing."""
        self._stopping = True
        handler, task = self._handler, self._task
        self._handler, self._task, self._app = None, None, None
        if task is not None:
            task.cancel()
        if handler is not None:
            for name in ("close", "disconnect"):
                close = getattr(handler, name, None)
                if close is None:
                    continue
                with contextlib.suppress(Exception):  # already gone, or the SDK's own way of ending
                    result = close()
                    if asyncio.iscoroutine(result):
                        asyncio.ensure_future(result)
                break

    def reload(self, config: dict, on_question, generation: int) -> None:
        self.start(config, on_question, generation)

    def status(self):
        """How the connection is, read off the socket itself; only a Slack-confirmed connection
        counts as connected."""
        from .base import AdapterStatus
        if self._handler is None:
            return AdapterStatus(self.name, enabled=False, installed=self.is_available(),
                                 state="disabled" if self.is_available() else "missing_dependency")
        connected = getattr(self._handler, "client", None) is not None and self._handler.client.is_connected()
        return AdapterStatus(self.name, enabled=True, installed=True,
                             state="connected" if connected else "connecting")

    def test_connection(self, config: dict):
        """Checks the tokens against Slack itself: auth.test says who the bot is and where it
        stands, without a connection started and without a message sent to anyone."""
        from .base import AdapterStatus
        if not self.is_available():
            return AdapterStatus(self.name, enabled=bool(config.get("enabled")), installed=False,
                                 state="missing_dependency", detail=f"pip install {self.install_hint}")
        bot_token, app_token = str(config.get("bot_token") or ""), str(config.get("app_token") or "")
        if not (bot_token and app_token):
            return AdapterStatus(self.name, enabled=True, installed=True, state="error",
                                 detail="bot_token 和 app_token 要成对提供")
        from slack_sdk.web.async_client import AsyncWebClient

        async def check() -> str:
            client = AsyncWebClient(token=bot_token)
            return str((await client.auth_test())["team_id"])

        try:
            team = asyncio.run(check())
        except Exception as exc:
            return AdapterStatus(self.name, enabled=True, installed=True, state="error",
                                 detail=f"Slack 拒绝了这组凭据：{exc}")
        wanted = [str(item) for item in (config.get("allowed_workspaces") or [])]
        if wanted and team not in wanted:
            return AdapterStatus(self.name, enabled=True, installed=True, state="error",
                                 detail=f"bot_token 属于工作区 {team}，不在允许列表内")
        return AdapterStatus(self.name, enabled=True, installed=True, state="connected",
                             detail=f"配置已验证：{team} 的 bot 可用")

    def _pending_blocks(self, message: PendingMessage) -> list:
        if message.state == "busy":
            return [_section("现在的问题太多了，请稍后再问一次。")]
        if message.state == "queued":
            said = f"排队中，前面还有 {message.ahead} 个问题。" if message.ahead else "正在等前面的问题答完…"
            return [_section(said)]
        return [_section("正在查…")]

    async def send_pending(self, question: IncomingQuestion, message: PendingMessage) -> DeliveryHandle:
        blocks = self._pending_blocks(message)
        ts = await self._post(question, blocks)
        return DeliveryHandle(question.channel, question.tenant_id, question.installation_id,
                              question.chat_id, ts, self._generation, question.question)

    async def update_queued(self, handle: DeliveryHandle, message: PendingMessage) -> None:
        blocks = self._pending_blocks(message)
        await self._update(handle, blocks)

    async def update_answer(self, handle: DeliveryHandle, answer: dict) -> None:
        await self._update(handle, self._answer_blocks(answer))

    async def update_error(self, handle: DeliveryHandle, reason: str) -> None:
        await self._update(handle, [_section(f"没有答上来：{reason}")])

    def _answer_blocks(self, answer: dict) -> list:
        """The finished answer as Block Kit: the answer as markdown, its citations as a context, its
        pages, and what conflicts and settled decisions it stands among."""
        text = str(answer.get("text") or "")
        blocks = [_section(text)] if text.strip() else []
        sources = answer.get("sources") or []
        if sources:
            listed = []
            for n, source in enumerate(sources, 1):
                name = str(source.get("title") or source.get("doc_slug"))
                listed.append(f"[{n}] <{source['url']}|{name}>" if source.get("url") else f"[{n}] {name}")
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "*出处*\n" + "\n".join(listed)}]})
        pages = answer.get("pages") or []
        if pages:
            from pathlib import Path
            from urllib.parse import quote
            base = self._public_url
            named = [f"<{base}/#/wiki/{quote(path)}|{Path(path).stem}>" if base else Path(path).stem
                     for path in pages]
            note = "（查看当前版本）" if base else ""
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn",
                                                            "text": f"*提到的页面*{note} " + " · ".join(named)}]})
        conflicts = answer.get("conflicts") or []
        if conflicts:
            said = [f"⚠️ {item.get('topic', '')}（{('、'.join(str(p) for p in item.get('paths') or []))}）"
                    for item in conflicts]
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "*未决冲突*\n" + "\n".join(said)}]})
        decisions = answer.get("decisions") or []
        if decisions:
            said = [f"✅ {item.get('topic', '')}：{(item.get('decision') or {}).get('conclusion', '')}"
                    for item in decisions]
            blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "*已裁决*\n" + "\n".join(said)}]})
        return blocks

    async def _post(self, question: IncomingQuestion, blocks: list) -> str:
        """Places the message in the chat — in the thread the question was asked in — and returns
        its ts, the platform's own id of it."""
        reply = await self._app.client.chat_postMessage(
            channel=question.chat_id, thread_ts=question.thread_id or None,
            blocks=blocks, text=_plain(blocks))
        if not reply.get("ok"):
            raise DeliveryError(f"Slack would not take the message: {reply.get('error')}")
        return str(reply["ts"])

    async def _update(self, handle: DeliveryHandle, blocks: list) -> None:
        """Replaces the waiting message with what the answer says now."""
        reply = await self._app.client.chat_update(
            channel=handle.chat_id, ts=handle.message_id, blocks=blocks, text=_plain(blocks))
        if not reply.get("ok"):
            raise DeliveryError(f"Slack would not take the new message: {reply.get('error')}",
                                permanent=reply.get("error") in ("message_not_found", "channel_not_found",
                                                                 "cant_update_message"))

