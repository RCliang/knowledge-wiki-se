"""The hub between the channels and the answer service: one place where a chat's questions are
taken in order, answered once each, and answered as cards that say how it goes.

Every adapter hands its questions to the hub. The hub is what they then share: the check that a
question is for this service to answer, the memory that keeps an event from being answered twice,
the per-conversation turn-taking that reads a follow-up in the context of what came before it, and
the bounded patience of delivery — a card is sent, kept up to date, and finished, and nothing
queues without end. The answer itself comes from the answer service, on the same concurrency every
entrance shares; the hub adds no model and no queue of its own beyond its waiting room.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable

from .base import Adapter, DeliveryError, IncomingQuestion, PendingMessage
from ..query import clip_history

log = logging.getLogger(__name__)

KEPT_EVENTS = 500  # events remembered as dealt with, per installation, since a platform resends
IDLE = 12 * 3600  # seconds without a question before a conversation's earlier turns are let go of
BUSY = "现在的问题太多了，请稍后再问一次。"


@dataclass
class Tally:
    """What one channel did, as numbers: how many questions were allowed and answered, how long the
    answers took, what failed to be delivered. In memory — a restart begins the count again, and
    says when it began. Nothing of a question, an answer, a credential or a source is kept."""

    started_at: float = 0.0          # when this count began, as a wall-clock stamp
    taken: int = 0                   # questions allowed in and answered or failed — not duplicates
    answered: int = 0                # the ones that got an answer
    failed: int = 0                  # the ones that did not
    refused: int = 0                 # arrived and were not ours to answer
    busy: int = 0                    # arrived to a full waiting room and were not taken
    delivery_failures: int = 0       # answers that could not be delivered
    last_received: float | None = None
    last_delivered: float | None = None
    seconds: list = field(default_factory=list)  # how long the answers took, as plain numbers
    recent_error: str = ""

    def report(self) -> dict:
        """The numbers as the integrations page shows them: rates and spans, not raw moments."""
        seconds = sorted(self.seconds)
        done = self.answered + self.failed

        def span(part: float) -> float | None:
            return seconds[min(len(seconds) - 1, int(part * len(seconds)))] if seconds else None

        return {"started_at": self.started_at, "taken": self.taken, "answered": self.answered,
                "failed": self.failed, "refused": self.refused, "busy": self.busy,
                "delivery_failures": self.delivery_failures,
                "success_rate": round(self.answered / done, 4) if done else None,
                "seconds_median": span(0.5), "seconds_p95": span(0.95),
                "last_received_at": self.last_received, "last_delivered_at": self.last_delivered,
                "recent_error": self.recent_error}


class Unanswered(Exception):
    """A question that got no answer, and why, as a reader may be told."""


class Conversations:
    """What was asked and answered in each conversation, for a follow-up to be read in context.
    In memory: gone when the service restarts. A conversation is a person's private chat, or one
    thread of one channel — never two threads, and never a channel as a whole."""

    def __init__(self, idle: float = IDLE, clock=time.monotonic, clip=clip_history):
        self._turns: dict[tuple, list[dict]] = {}
        self._asked_at: dict[tuple, float] = {}
        self._whose: dict[tuple, tuple] = {}   # which installation each conversation belongs to
        self._idle, self._clock, self._clip = idle, clock, clip

    def history(self, conversation: tuple, turns: int, chars: int) -> list[dict]:
        self._forget()
        return self._clip(self._turns.get(conversation, []), turns, chars)

    def remember(self, conversation: tuple, scope: tuple, question: str, answer: str, keep: int) -> None:
        """One successful answer, remembered once: however often its delivery is retried, the
        conversation gains no second turn for it."""
        self._forget()
        turns = self._turns.get(conversation, []) + [{"question": question, "answer": answer}]
        self._turns[conversation] = turns[-keep:] if keep > 0 else []
        self._asked_at[conversation], self._whose[conversation] = self._clock(), scope

    def forget(self, scope: tuple) -> None:
        """Lets go of every conversation of one installation: its questions are no longer ours to
        answer, and their context is no longer ours to hold."""
        for conversation in [c for c, whose in self._whose.items() if whose == scope]:
            self._turns.pop(conversation, None)
            self._asked_at.pop(conversation, None)
            self._whose.pop(conversation, None)

    def forget_channel(self, channel: str) -> None:
        """Lets go of every conversation of one channel, whatever installation it arrived by."""
        for conversation in [c for c, whose in self._whose.items() if whose[0] == channel]:
            self._turns.pop(conversation, None)
            self._asked_at.pop(conversation, None)
            self._whose.pop(conversation, None)

    def _forget(self):
        """Lets go of the conversations that have been quiet for longer than `idle`."""
        idle = [c for c, asked_at in self._asked_at.items() if self._clock() - asked_at > self._idle]
        for conversation in idle:
            self._turns.pop(conversation, None)
            self._asked_at.pop(conversation, None)
            self._whose.pop(conversation, None)


class ConversationHub:
    """Answers what the adapters bring, each question with one card that is rewritten as its answer
    goes on. The facts it needs are handed in as callables — who may ask, how much of a
    conversation a follow-up is read with — so a saved configuration applies without a restart.

    In memory alone: a restart loses the deduplication, the conversations and what was waiting.
    One installation keeps its last `kept_events` dealt-with events and no fewer while any are in
    flight; a single answer is never promised to survive a restart. Installations are served
    independently; before several processes serve one installation, this hub is not the one to
    stand between them."""

    def __init__(self, answer: Callable[..., AsyncIterator[dict]], *,
                 authorize: Callable[[IncomingQuestion], bool] | None = None,
                 limits: Callable[[], tuple[int, int]] | None = None,
                 queue_limit: int = 16, per_conversation_limit: int = 3,
                 kept_events: int = KEPT_EVENTS, retries: int = 3, backoff: float = 1.0,
                 queued_interval: float = 1.0, idle: float = IDLE,
                 clock=time.monotonic, sleep=asyncio.sleep, when=time.time):
        self._answer = answer  # (question, history) -> the events of its answering, as the page sees them
        self._authorize = authorize or (lambda question: question.chat_type == "dm")
        self._limits = limits or (lambda: (5, 20_000))
        self.conversations = Conversations(idle, clock)
        self.queue_limit, self.per_conversation_limit = queue_limit, per_conversation_limit
        self.kept_events, self._retries, self._backoff = kept_events, retries, backoff
        self._queued_interval, self._clock, self._sleep, self._when = queued_interval, clock, sleep, when
        self._dealt: dict[tuple, OrderedDict] = {}        # an installation's dealt-with events
        self._inflight: dict[tuple, set] = {}             # its events being answered right now
        self._chains: dict[tuple, asyncio.Future] = {}    # a conversation's turn, one after another
        self._waiting: set[asyncio.Task] = set()          # taken, not yet answering
        self._backlog: dict[tuple, int] = {}              # taken per conversation, not yet finished
        self._tasks: dict[tuple, set] = {}                # the answering tasks of one installation
        self.metrics: dict[str, Tally] = {}               # what each channel did, as numbers

    def tally(self, channel: str) -> Tally:
        """The numbers of one channel, begun when it is first asked about."""
        if channel not in self.metrics:
            self.metrics[channel] = Tally(started_at=self._when())
        return self.metrics[channel]

    def in_flight(self, channel: str) -> int:
        """How many of one channel's questions are being answered right now."""
        return sum(1 for scope, tasks in self._tasks.items() if scope[0] == channel for task in tasks)

    async def take(self, adapter: Adapter, question: IncomingQuestion) -> None:
        """One event an adapter has handed over: taken in, and answered with one card. Returns when
        the question has reached a definite end — answered, failed, refused or given up."""
        scope, key = question.scope, question.event_id
        if key in self._dealt.get(scope, ()) or key in self._inflight.get(scope, ()):
            return  # already being answered, or already ended: a platform's resend costs nothing
        tally = self.tally(question.channel)
        tally.last_received = self._when()
        if not self._authorize(question):
            tally.refused += 1
            log.info("a question from %s on %s was not for this service to answer",
                     question.user_id, question.channel)
            return  # nothing is said, and nothing is answered
        inflight = self._inflight.setdefault(scope, set())
        inflight.add(key)
        task = asyncio.current_task()
        self._tasks.setdefault(scope, set()).add(task)
        try:
            if (len(self._waiting) >= self.queue_limit
                    or self._backlog.get(question.conversation, 0) >= self.per_conversation_limit):
                tally.busy += 1
                await self._say_busy(adapter, question)
                return
            tally.taken += 1
            self._waiting.add(task)
            try:
                await self._in_turn(adapter, question)
            finally:
                self._waiting.discard(task)
        finally:
            self._tasks.get(scope, set()).discard(task)
            if not self._tasks.get(scope):
                self._tasks.pop(scope, None)
            inflight.discard(key)
            if not inflight:
                self._inflight.pop(scope, None)
            dealt = self._dealt.setdefault(scope, OrderedDict())
            dealt[key] = None  # dealt with, however it ended; in-flight events are never pushed out
            while len(dealt) > self.kept_events and dealt:
                dealt.popitem(last=False)

    def cancel_scope(self, scope: tuple) -> None:
        """An installation's questions are no longer ours to answer — its credentials changed, or
        its permission was taken away: what has not been delivered stays undelivered, and its
        conversations are let go of."""
        for task in list(self._tasks.get(scope, ())):
            task.cancel()
        self.conversations.forget(scope)

    def cancel_channel(self, channel: str) -> None:
        """Every installation of one channel, at once: the channel's credentials changed, and no
        task of the old ones may deliver to the new connection's targets."""
        for scope in [scope for scope in list(self._tasks) if scope[0] == channel]:
            self.cancel_scope(scope)
        self.conversations.forget_channel(channel)

    async def _in_turn(self, adapter: Adapter, question: IncomingQuestion) -> None:
        """Waits for the conversation's earlier questions to end, then answers this one. Questions
        of one conversation go in order of arrival; questions of different conversations go
        together, on the answer service's own concurrency."""
        conversation = question.conversation
        mine = asyncio.get_running_loop().create_future()
        previous = self._chains.get(conversation)
        self._chains[conversation] = mine
        self._backlog[conversation] = self._backlog.get(conversation, 0) + 1
        try:
            if previous is not None:
                with contextlib.suppress(Exception):  # however the one before me ended, my turn is mine
                    await previous
            self._waiting.discard(asyncio.current_task())  # my turn has come: I am answering now
            await self._deal(adapter, question)
        finally:
            self._backlog[conversation] -= 1
            if self._backlog[conversation] <= 0:
                self._backlog.pop(conversation, None)
            if self._chains.get(conversation) is mine:
                self._chains.pop(conversation, None)
            if not mine.done():
                mine.set_result(None)

    def _told(self, question: IncomingQuestion, reason: str) -> None:
        """A question that ended without an answer, and why, as the integrations page shows it."""
        tally = self.tally(question.channel)
        tally.failed += 1
        tally.recent_error = reason

    async def _deal(self, adapter: Adapter, question: IncomingQuestion) -> None:
        handle = await self._send(adapter, question)
        if handle is None:  # no card was placed: the model is not started, and the failure is recorded
            self._told(question, "卡片未能发出，问题未被回答")
            return
        try:
            await self._fill(adapter, question, handle)
        except Unanswered as exc:
            self._told(question, str(exc))
            await self._finish(adapter, question, handle,
                               lambda: adapter.update_error(handle, str(exc)))
        except LookupError:
            self._told(question, "知识库还没有构建")
            await self._finish(adapter, question, handle,
                               lambda: adapter.update_error(handle, "知识库还没有构建，现在回答不了。"))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("the hub could not answer a question from %s", question.channel)
            self._told(question, "没有答上来")
            await self._finish(adapter, question, handle,
                               lambda: adapter.update_error(handle, "没有答上来：可以稍后再问一次。"))

    async def _send(self, adapter: Adapter, question: IncomingQuestion):
        """Places the card the answer will be written on. A card not confirmed as sent stops the
        question: the model is never started on the strength of a send that may not have landed.
        The adapter's own key makes a resend of the same placeholder cost nothing."""
        message = PendingMessage(question.question)
        for attempt in range(self._retries + 1):
            try:
                return await adapter.send_pending(question, message)
            except DeliveryError as exc:
                if exc.permanent or attempt >= self._retries:
                    log.error("no card was sent for a question on %s: %s", question.channel, exc.reason)
                    return None
                await self._hold_on(attempt, exc.retry_after)
            except Exception:
                log.exception("no card was sent for a question on %s", question.channel)
                return None
        return None

    async def _fill(self, adapter: Adapter, question: IncomingQuestion, handle) -> None:
        """Answers the question and keeps its card up to date with how it goes."""
        began = self._when()
        history = self.conversations.history(question.conversation, *self._limits())
        answer, steps, last_ahead, last_at = None, 0, None, None
        async for event in self._answer(question.question, history):
            kind = event["type"]
            if kind == "queued":
                ahead, now = event.get("ahead", 0), self._clock()
                if (ahead != last_ahead and (last_at is None or now - last_at >= self._queued_interval)):
                    last_ahead, last_at = ahead, now
                    await self._at_best(lambda: adapter.update_queued(
                        handle, PendingMessage(question.question, "queued", ahead)))
            elif kind == "step_start":
                steps += 1
            elif kind == "error":  # the answering itself broke off
                raise Unanswered(str(event.get("error") or "回答中途出错了"))
            elif kind == "answer":
                if event.get("status") == "failed":
                    raise Unanswered(str(event.get("error") or "模型没有给出回答"))
                answer = event
        if answer is None:
            raise Unanswered("这次没有得到回答")
        tally = self.tally(question.channel)
        tally.answered += 1
        tally.seconds.append(self._when() - began)
        # The answer is written into the conversation once, before any delivery retry can re-run it.
        self.conversations.remember(question.conversation, question.scope, question.question,
                                    answer.get("text") or "", self._limits()[0])
        await self._finish(adapter, question, handle,
                           lambda: adapter.update_answer(handle, {**answer, "steps": steps}))

    async def _finish(self, adapter: Adapter, question: IncomingQuestion, handle,
                      deliver: Callable[[], Awaitable]) -> None:
        """Delivers the end of a question, as many times as it takes within the bounds: what is
        delivered is the answer as it was already computed, never a second asking of the question.
        Before each retry the question is still ours to answer; when it no longer is, the answer
        stays undelivered."""
        for attempt in range(self._retries + 1):
            try:
                await deliver()
                self.tally(question.channel).last_delivered = self._when()
                return
            except DeliveryError as exc:
                still_ours = self._authorize(question)  # a retry goes only to a question still ours
                if exc.permanent or attempt >= self._retries or not still_ours:
                    tally = self.tally(question.channel)
                    tally.delivery_failures += 1
                    tally.recent_error = exc.reason
                    log.error("an answer on %s could not be delivered: %s", question.channel, exc.reason)
                    if still_ours:  # a failure the reader may still be told of
                        await self._at_best(lambda: adapter.update_error(handle, "回答有了，但没能发出来。"))
                    return
                await self._hold_on(attempt, exc.retry_after)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("an answer on %s could not be delivered", question.channel)
                return

    async def _say_busy(self, adapter: Adapter, question: IncomingQuestion) -> None:
        """Tells a reader their question was not taken: the waiting room is full. No card to keep,
        and nothing to answer."""
        try:
            await adapter.send_pending(question, PendingMessage(question.question, "busy"))
        except Exception as exc:
            log.error("the hub could not even say it was busy: %s", exc)

    async def _at_best(self, what: Callable[[], Awaitable]) -> None:
        """An update along the way is a loss of polish when it fails, not of the answer: no retry,
        no delay, nothing held up."""
        try:
            await what()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("a card along the way could not be updated: %s", exc)

    async def _hold_on(self, attempt: int, asked: float | None) -> None:
        """Waits before a retry, as the platform asked when it named a wait, and as the hub's own
        backoff does when it did not."""
        await self._sleep(asked if asked is not None else self._backoff * (2 ** attempt))
