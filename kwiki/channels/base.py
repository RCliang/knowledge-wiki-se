"""What a channel is, as the service sees it: the message a question arrived by, the handle an
answer is delivered through, and the protocol an adapter keeps to.

The protocol is deliberately small. An adapter owns one platform connection and the shape of that
platform's messages; everything else — who may ask, which message is which, how many questions run
at once, what a card looks like — is the hub's or the formatting's, shared by every channel.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal, Protocol, runtime_checkable

ReplyScope = Literal["p2p", "dm", "dm_and_mention"]
ChannelState = Literal["disabled", "connecting", "connected", "error", "missing_dependency"]


class DeliveryError(Exception):
    """A message the platform would not take. `retry_after` names a wait the platform itself asked
    for — a rate limit — and makes the error temporary; `permanent` marks one no retry can mend,
    such as a revoked token or a chat the bot may no longer write to. A temporary error without a
    wait is still retried, with the backoff of the sender's own."""

    def __init__(self, reason: str, *, retry_after: float | None = None, permanent: bool = False):
        super().__init__(reason)
        self.reason, self.retry_after, self.permanent = reason, retry_after, permanent


@dataclass(frozen=True)
class IncomingQuestion:
    """A question as it arrived, and where it arrived: everything the hub needs to place it, and
    nothing of the platform's own envelope. The basis of isolation is `(channel, tenant_id,
    installation_id)` — one app installation in one workspace of one platform. A platform that
    cannot name its tenant uses a verified, stable stand-in of its own; an unknown tenant is never
    merged into an empty one."""
    channel: str                # feishu / slack / an adapter of one's own
    tenant_id: str              # the workspace or tenant the installation lives in
    installation_id: str        # the app installation itself
    chat_id: str
    chat_type: str              # dm / channel
    user_id: str
    event_id: str               # the platform's own id of the event, for deduplication
    message_id: str
    question: str
    thread_id: str = ""         # the thread a channel reply stays in, when the platform has them

    @property
    def scope(self) -> tuple[str, str, str]:
        """The installation the question belongs to: the boundary nothing crosses."""
        return (self.channel, self.tenant_id, self.installation_id)

    @property
    def conversation(self) -> tuple[str, ...]:
        """The conversation the question is part of: a private chat is a person's, a channel
        message belongs to the thread it started or answered."""
        if self.chat_type == "dm":
            return (self.chat_id, self.user_id)
        return (self.chat_id, self.thread_id or self.message_id)


@dataclass(frozen=True)
class DeliveryHandle:
    """Where an answer goes, as the platform holds it: the handle the adapter's own send returned.
    Bound to one installation, one chat, one message and the connection generation that made it, so
    a delivery is never retried onto a new connection's message by mistake. `question` is what the
    card being rewritten is titled with."""
    channel: str
    tenant_id: str
    installation_id: str
    chat_id: str
    message_id: str
    generation: int
    question: str = ""

    @property
    def scope(self) -> tuple[str, str, str]:
        return (self.channel, self.tenant_id, self.installation_id)


@dataclass(frozen=True)
class PendingMessage:
    """A message to stand in the chat before the model has begun: what the reader is told while
    they wait, how far the answer has got since, or — `busy` — that the service has more questions
    than it can hold and this one was not taken."""
    question: str
    state: Literal["looking", "queued", "busy"] = "looking"
    ahead: int = 0


@dataclass(frozen=True)
class AdapterStatus:
    """How a channel stands, for whoever keeps the service. `installed` says whether the adapter's
    SDK can be imported; only a connection the platform has confirmed counts as connected."""
    name: str
    enabled: bool = False
    installed: bool = True
    state: ChannelState = "disabled"
    detail: str = ""


@runtime_checkable
class Adapter(Protocol):
    """The protocol every channel adapter keeps. The hub never touches a platform through an
    adapter's back door: it hands over `IncomingQuestion`s and `PendingMessage`s, and takes back
    handles and statuses."""

    name: str
    install_hint: str  # what to pip install for the platform's SDK, when it is not there

    def is_available(self) -> bool:
        """Whether the platform's SDK can be imported."""
        ...

    def start(self, config: dict, on_question: Callable[[IncomingQuestion], Awaitable[None]],
              generation: int) -> None:
        """Connects as the configuration says and hands each arriving question to `on_question`.
        Returns at once; the connection is made on the adapter's own time. Idempotent within one
        generation: starting what is already started does nothing."""
        ...

    def stop(self) -> None:
        """Puts the connection away and releases its resources. Safe to call on what is not
        running. In-flight callbacks may still arrive; the manager's generation tells them apart."""
        ...

    def reload(self, config: dict, on_question: Callable[[IncomingQuestion], Awaitable[None]],
               generation: int) -> None:
        """Applies a new configuration as a stop and a start, in order, on the adapter itself."""
        ...

    def status(self) -> AdapterStatus:
        """How the connection is, read off the connection itself."""
        ...

    def test_connection(self, config: dict) -> AdapterStatus:
        """Checks the configuration against the platform: identity, scopes, reachability — without
        starting the connection and without sending anything to anyone."""
        ...

    async def send_pending(self, question: IncomingQuestion, message: PendingMessage) -> DeliveryHandle:
        """Places the placeholder message in the chat and returns its handle. Idempotent per
        `question.message_id` where the platform offers a key; a send that failed raises."""
        ...

    async def update_queued(self, handle: DeliveryHandle, message: PendingMessage) -> None:
        """Tells the waiting message its place in line. Best effort: a failure here is a loss of
        polish, not of the answer."""
        ...

    async def update_answer(self, handle: DeliveryHandle, answer: dict) -> None:
        """Replaces the waiting message with the finished answer as the platform shows it."""
        ...

    async def update_error(self, handle: DeliveryHandle, reason: str) -> None:
        """Replaces the waiting message with a failure a reader may see. The reason is already
        one a reader may see; the platform's own escaping and limits are the adapter's to mind."""
        ...
