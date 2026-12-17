"""The smallest channel adapter that passes the protocol: an "echo" platform.

A real adapter translates one platform; this one translates none — questions arrive from the
process itself, answers are posted to a list anyone may read. Everything the protocol asks of an
adapter is really implemented here: the isolation keys, the idempotent placeholder, the
generational handles, the temporary and permanent errors, the lazy import (there is nothing to
import). Start a real adapter from this file: copy it, replace `Plugged`-style delivery with the
platform's own client, and parse the platform's events into `IncomingQuestion`s where
`take` reads them here.
"""
from __future__ import annotations

import asyncio

from kwiki.channels.base import AdapterStatus, DeliveryError, DeliveryHandle, IncomingQuestion, PendingMessage

ECHO = "问题收到了：{question}（回声渠道没有模型，只是把问题送回去。）"


class EchoAdapter:
    """A channel of one process: questions are handed in by `take`, answers are appended to
    `posted`. No connection, no SDK — and no corner of the protocol left unimplemented."""

    name = "echo"
    install_hint = "nothing-to-install"

    def __init__(self):
        self.posted: list[tuple[str, str]] = []  # (message id, what the chat was shown)
        self._config: dict = {}
        self._generation = 0
        self._on_question = None
        self._taken: set[str] = set()

    def is_available(self) -> bool:
        return True  # no platform SDK: nothing to import, lazily or otherwise

    def start(self, config, on_question, generation: int) -> None:
        self.stop()
        self._config, self._generation, self._on_question = dict(config), generation, on_question

    def stop(self) -> None:
        self._on_question = None

    def reload(self, config, on_question, generation: int) -> None:
        self.start(config, on_question, generation)

    def status(self) -> AdapterStatus:
        if self._on_question is None:
            return AdapterStatus(self.name, enabled=False, installed=True, state="disabled")
        return AdapterStatus(self.name, enabled=True, installed=True, state="connected")

    def test_connection(self, config) -> AdapterStatus:
        return AdapterStatus(self.name, enabled=bool(config.get("enabled")), installed=True,
                             state="connected", detail="回声渠道总是可用")

    def take(self, body: dict) -> None:
        """One 'event' as a platform would hand it over: `{"team", "app", "channel", "user",
        "event_id", "text"}`. Read at once, passed on at once — the model is not one of the things
        a platform waits for. A duplicate event id costs nothing."""
        if self._on_question is None:
            return
        event_id = str(body.get("event_id") or body.get("message_id") or "")
        if not body.get("text") or not event_id:
            return
        if event_id in self._taken:  # the platform sent it again: already ours
            return
        self._taken.add(event_id)
        question = IncomingQuestion(
            "echo", str(body.get("team") or "echo-tenant"), str(body.get("app") or "echo-app"),
            str(body.get("channel") or "chat"), "dm", str(body.get("user") or "user"),
            event_id, str(body.get("message_id") or event_id), str(body["text"]))
        self._on_question(question)

    async def send_pending(self, question: IncomingQuestion, message: PendingMessage) -> DeliveryHandle:
        said = "正在查…" if message.state == "looking" else (
            f"排队中，前面还有 {message.ahead} 个。" if message.state == "queued" else "现在的问题太多了。")
        self.posted.append((question.message_id, said))
        return DeliveryHandle(question.channel, question.tenant_id, question.installation_id,
                              question.chat_id, question.message_id, self._generation,
                              question.question)

    async def update_queued(self, handle: DeliveryHandle, message: PendingMessage) -> None:
        self.posted.append((handle.message_id, f"排队中，前面还有 {message.ahead} 个。"))

    async def update_answer(self, handle: DeliveryHandle, answer: dict) -> None:
        self.posted.append((handle.message_id, ECHO.format(question=handle.question)))

    async def update_error(self, handle: DeliveryHandle, reason: str) -> None:
        self.posted.append((handle.message_id, f"没有答上来：{reason}"))


class Refusing(EchoAdapter):
    """An adapter whose platform would take no message — for trying the error paths."""

    async def send_pending(self, question, message):
        raise DeliveryError("the echo platform is down for repairs", permanent=True)
