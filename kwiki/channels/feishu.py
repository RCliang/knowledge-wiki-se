"""The Feishu channel: what the protocol the hub speaks and the Feishu bot has always done look
like to each other.

The cards, the message shapes and the long connection are the Feishu bot's own, in `kwiki.bot`
where they have always been; the bot is the compatibility path the older `feishu_bot` switch
serves. What is new here is the translation: an event the SDK hands over becomes an
`IncomingQuestion`, the protocol's pending, queued and busy messages become the bot's cards, and an
answer event becomes the card an answer leaves — now saying too what conflicts and what settled
decisions the answer stands among.
"""
from __future__ import annotations

import logging

from .. import bot as bots
from .base import AdapterStatus, DeliveryHandle, IncomingQuestion, PendingMessage
from .formatting import cleaned, conflict_lines, decision_lines

log = logging.getLogger(__name__)

BUSY = "现在的问题太多了，请稍后再问一次。"


def incoming_of(data, config: dict) -> IncomingQuestion | None:
    """A question as the protocol sees it, from an event the SDK handed over — or None when there is
    nothing in it to answer. The basis of isolation is the event's own tenant and app; when the
    platform does not name them, the app named in the configuration stands in, stably — an unknown
    tenant is never merged into an empty one. An event without its own id is deduplicated by the
    message it carried, as the plan allows the older interface."""
    asked = bots.asked_of(data)
    if asked is None:
        return None
    header = getattr(data, "header", None)
    tenant = ((getattr(header, "tenant_key", "") or "").strip()
              or str(config.get("tenant_key") or "feishu"))
    app = ((getattr(header, "app_id", "") or "").strip()
           or str(config.get("app_id") or "feishu-app"))
    event_id = ((getattr(header, "event_id", "") or "").strip() or asked.message)
    return IncomingQuestion("feishu", tenant, app, asked.chat, "dm", asked.asker, event_id,
                            asked.message, asked.question)


class FeishuAdapter:
    """Feishu over the channel protocol: one long connection, one app, private chats. The
    connection itself is `kwiki.bot`'s — read through that module at call time, so what the tests
    replace there steers this channel as well, and so the bot and the channel can never drift
    apart on how a connection is made."""

    name = "feishu"
    install_hint = "lark-oapi>=1.9,<2"

    def __init__(self):
        self._connection = None
        self._config: dict = {}
        self._public_url = ""
        self._generation = 0

    def is_available(self) -> bool:
        try:
            import lark_oapi  # noqa: F401
        except ImportError:
            return False
        return True

    def start(self, config: dict, on_question, generation: int) -> None:
        """Connects as the app the configuration names, and hands each arriving question over at
        once, on the connection's own thread: nothing of the platform is held up for us."""
        self.stop()
        self._config, self._generation = dict(config), generation
        self._public_url = cleaned(str(config.get("public_url") or ""))
        self._connection = bots.LongConnection(str(config.get("app_id") or ""),
                                               str(config.get("app_secret") or ""))
        self._connection.start(lambda data: self._take(data, on_question))

    def stop(self) -> None:
        if self._connection is not None:
            self._connection.stop()
            self._connection = None

    def reload(self, config: dict, on_question, generation: int) -> None:
        self.start(config, on_question, generation)

    def status(self) -> AdapterStatus:
        """How the connection is, read off the connection itself; only a connection Feishu has
        confirmed counts as connected."""
        if self._connection is None:
            return AdapterStatus(self.name, enabled=False, installed=self.is_available(),
                                 state="disabled" if self.is_available() else "missing_dependency")
        standing = self._connection.state()
        state = {"connected": "connected", "connecting": "connecting"}.get(standing["state"], "error")
        return AdapterStatus(self.name, enabled=True, installed=True, state=state,
                             detail=standing.get("detail") or "")

    def test_connection(self, config: dict) -> AdapterStatus:
        """Checks the configuration against Feishu itself: an access token asked for with these
        credentials says who we are and what we may do, without a connection started and without a
        message sent to anyone."""
        if not self.is_available():
            return AdapterStatus(self.name, enabled=bool(config.get("enabled")), installed=False,
                                 state="missing_dependency", detail="pip install lark-oapi")
        app_id, app_secret = str(config.get("app_id") or ""), str(config.get("app_secret") or "")
        if not (app_id and app_secret):
            return AdapterStatus(self.name, enabled=True, installed=True, state="error",
                                 detail="app_id 和 app_secret 要成对提供")
        import lark_oapi as lark
        from lark_oapi.api.auth.v3 import InternalAppAccessTokenRequestBuilder

        client = lark.Client.builder().app_id(app_id).app_secret(app_secret).build()
        request = InternalAppAccessTokenRequestBuilder().build()
        reply = client.auth.v3.app_access_token.internal(request)
        if reply.success():
            return AdapterStatus(self.name, enabled=True, installed=True, state="connected",
                                 detail="配置已验证：身份与权限可用")
        return AdapterStatus(self.name, enabled=True, installed=True, state="error",
                             detail=f"Feishu 拒绝了这组凭据：{reply.code} {reply.msg}")

    def _take(self, data, on_question) -> None:
        """What the connection hands over, on its own loop: read at once and passed on — never
        held up, never failed out loud. Nothing may fail here: Feishu waits three seconds for each
        message, then sends it again."""
        try:
            question = incoming_of(data, self._config)
            if question is not None:
                on_question(question)
        except Exception:
            log.exception("the Feishu channel could not take up a message")

    async def send_pending(self, question: IncomingQuestion, message: PendingMessage) -> DeliveryHandle:
        """Places the card the answer will be written on, keyed by the message it answers: Feishu
        takes a card with the same key once, so a platform's resend of the event costs no second
        card. `busy` says the question was not taken."""
        cards = {"looking": lambda: bots.looking(question.question),
                 "queued": lambda: bots.waiting(question.question, message.ahead),
                 "busy": lambda: bots.card(bots.title_of(question.question), "orange",
                                           [{"tag": "markdown", "content": BUSY}])}[message.state]()
        message_id = await self._connection.send(cards, question.user_id, key=question.message_id)
        return DeliveryHandle(question.channel, question.tenant_id, question.installation_id,
                              question.chat_id, message_id, self._generation, question.question)

    async def update_queued(self, handle: DeliveryHandle, message: PendingMessage) -> None:
        await self._connection.rewrite(handle.message_id, bots.waiting(handle.question, message.ahead))

    async def update_answer(self, handle: DeliveryHandle, answer: dict) -> None:
        """Replaces the waiting card with the finished answer: the answer with its citations
        numbered, its sources, its pages, and the conflicts and settled decisions it stands among."""
        usage = answer.get("usage") or {}
        cards = bots.answered(handle.question, answer.get("text") or "", answer.get("sources") or [],
                              answer.get("pages") or [], self._public_url, usage.get("seconds"),
                              answer.get("steps") or 0,
                              conflicts=conflict_lines(answer.get("conflicts") or []),
                              decisions=decision_lines(answer.get("decisions") or []),
                              pages_note="查看当前版本" if answer.get("pages") and self._public_url else "")
        await self._connection.rewrite(handle.message_id, cards)

    async def update_error(self, handle: DeliveryHandle, reason: str) -> None:
        await self._connection.rewrite(handle.message_id, bots.failed(handle.question, reason))
