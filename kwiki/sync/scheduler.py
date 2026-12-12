"""Coalesce wakeups on one event loop and retry when another writer is busy."""
import asyncio
import contextlib
import logging
from datetime import datetime

from croniter import croniter

log = logging.getLogger(__name__)

# How long the loop waits before reading the configuration again when it could not be read.
UNREADABLE_RETRY_S = 30


class Scheduler:
    def __init__(self, settings, submit):
        self.settings = settings
        self.submit = submit
        self.wake = asyncio.Event()
        self.pending = set()
        self.deadline = None
        self.generation = 0

    def edited(self, token):
        self.pending.add(token)
        self.deadline = asyncio.get_running_loop().time() + self.settings().debounce_seconds
        self.wake.set()

    def reconfigure(self):
        self.generation += 1
        self.wake.set()

    async def run(self):
        generation = -1
        clock = asyncio.get_running_loop().time
        while True:
            try:
                settings = self.settings()
            except Exception as exc:
                # The configuration cannot be read, its file broken by hand most likely. What is
                # scheduled waits for it instead of stopping for good: it is read again in half a
                # minute, or at once when the configuration is saved.
                log.error("the configuration cannot be read, so scheduled work waits: %s", exc)
                self.wake.clear()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self.wake.wait(), UNREADABLE_RETRY_S)
                continue
            if generation != self.generation:
                generation = self.generation
                poll = clock() + settings.poll_interval_minutes * 60
                organize = croniter(settings.full_organize_cron, datetime.now()).get_next(float)
            wait = None
            if settings.enabled:
                delay = organize - datetime.now().timestamp()
                mode = "organize" if delay <= 0 else "sync"
                due = min(poll, self.deadline if self.deadline is not None else poll)
                wait = max(0, min(due-clock(), delay))
                if wait == 0:
                    old_deadline = self.deadline
                    try:
                        await self.submit(mode)
                    except Exception:
                        log.exception("scheduled %s deferred", mode)
                        wait = 30
                    else:
                        if mode == "organize":
                            organize = croniter(settings.full_organize_cron, datetime.now()).get_next(float)
                        else:
                            poll = clock() + settings.poll_interval_minutes * 60
                            if old_deadline == self.deadline:
                                self.pending.clear()
                                self.deadline = None
                        continue
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
