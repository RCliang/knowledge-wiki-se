"""The one who sends what the queue holds: the due tellings, one at a time, to targets that
still stand as they did when the telling was made.

The worker owns no platform — a sender is handed in, one callable that takes a target and a
message and raises when the platform would not take it. What the worker owns is the patience:
which errors are worth waiting out and how long, which end the trying at once, what happens to a
telling whose target was withdrawn or whose message went stale while it waited. A telling is
never re-made on the way out: what is retried is the message as it was computed, sent again.
"""
from __future__ import annotations

import asyncio
import logging
import time

from ..channels.base import DeliveryError
from .delivery import Queue, message_of
from .settings import Target
from .summaries import Message

log = logging.getLogger(__name__)

BACKOFF = (30.0, 120.0, 600.0)  # seconds: the first retry in half a minute, the second in two, the third in ten
POLL = 5.0                       # seconds between looks at the queue when nothing is due


class Worker:
    """Serves one queue. One pass takes the due tellings in their order and sends each; the loop
    sleeps until the next of them comes. Nothing holds a lock of the knowledge: a telling goes
    out in its own time, and its going never reaches back into what published it."""

    def __init__(self, queue: Queue, *, send, standings, refresh=None, when=time.time,
                 sleep=asyncio.sleep):
        self.queue = queue
        self._send = send                  # async (target, message) -> None; raises DeliveryError
        self._standings = standings        # () -> (targets as they stand now, their config version)
        self._refresh = refresh            # (message) -> message | None, before its first send
        self._when, self._sleep = when, sleep
        self._stopping = False

    async def run(self) -> None:
        """Serves until stopped: a pass over the due, then a wait for whatever comes next."""
        while not self._stopping:
            await self.pulse()
            if self._stopping:
                break
            await self._sleep(POLL)

    def stop(self) -> None:
        self._stopping = True

    async def pulse(self) -> int:
        """One pass over the tellings whose try has come. Each is sent to its target as it
        stands now — a target withdrawn, replaced or moved under a new configuration is not sent
        to — and a message that went stale while it waited is told as it now stands, or not at
        all when nothing of it is left to say."""
        sent = 0
        for record in self.queue.due():
            targets, version = self._standings()
            target = next((standing for standing in targets if standing.id == record.target), None)
            if target is None or target.problem or not target.enabled or version != record.config_version:
                # what it was made for is gone: withdrawn, stopped serving, or the targets
                # themselves have moved on to another shape
                self.queue.cancel(record.event_id, "目标已撤销、停用或配置已变更")
                continue
            message = message_of(record)
            if record.attempts == 0 and self._refresh is not None:
                fresh = self._refresh(message)
                if fresh is None:
                    self.queue.cancel(record.event_id, "排队期间议题已重新处理，无需再告知")
                    continue
                message = fresh
            try:
                await self._send(target, message)
                self.queue.settled(record.event_id)
                sent += 1
            except DeliveryError as exc:
                self._held_back(record, exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # a bug is not a reason to try again
                log.exception("a telling could not be sent")
                self.queue.given_up(record.event_id, str(exc))
        return sent

    def _held_back(self, record, exc: DeliveryError) -> None:
        """A try that did not take: a temporary one waits out its backoff — or the longer wait
        the platform itself asked for — and a permanent one, or the fourth failure, ends the
        trying with its reason for the page to say."""
        if exc.permanent or record.attempts >= len(BACKOFF):
            self.queue.given_up(record.event_id, exc.reason)
            return
        wait = max(BACKOFF[min(record.attempts, len(BACKOFF) - 1)], exc.retry_after or 0.0)
        self.queue.retry(record.event_id, exc.reason, self._when() + wait)


__all__ = ["BACKOFF", "POLL", "Worker"]
