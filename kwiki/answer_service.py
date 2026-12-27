"""The one place a question is answered, whichever entrance it came by.

The page, the MCP tools and the chat channels all hand their questions to this service, so they
share one queue with one limit, one view of the published knowledge and one shape of answer. What
the entrances keep to themselves is how the events of an answer are shown: a page streams them, a
bot writes them onto a card.
"""
from __future__ import annotations

import asyncio
import contextlib
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, AsyncGenerator, Callable, Literal

from . import audit, browse, prompts, publication, query
from .builds import Builds
from .config import Config
from .errors import naming
from .pipeline import default_client_factory
from .query import clip_history
from .search import Retrieval

History = list[dict]
Reference = Callable[..., Any]  # a callable of the server's own, one per kind of fact it holds


class Gate:
    """Lets a limited number of questions run at once and keeps the others waiting, in order of
    arrival. Each caller names the limit, so a changed setting applies without a restart."""

    def __init__(self):
        self.limit, self.active = 1, 0
        self.waiters: list[asyncio.Future] = []

    def enter(self, limit: int) -> asyncio.Future | None:
        """Take a slot, or get a ticket to wait for one."""
        self.limit = max(1, limit)
        if not self.waiters and self.active < self.limit:
            self.active += 1
            return None
        ticket = asyncio.get_running_loop().create_future()
        self.waiters.append(ticket)
        return ticket

    def ahead(self, ticket: asyncio.Future) -> int:
        return self.waiters.index(ticket)

    async def wait(self, ticket: asyncio.Future) -> None:
        """Return holding a slot, or raise without holding one."""
        try:
            await ticket
        except asyncio.CancelledError:
            # Cancelling the waiter cancels the ticket it waits on, unless the slot had already come to it.
            if ticket.done() and not ticket.cancelled():
                self.release()  # the slot came as the question was given up: pass it on
            else:
                self.drop(ticket)
            raise

    def release(self) -> None:
        self.active -= 1
        while self.waiters and self.active < self.limit:
            ticket = self.waiters.pop(0)
            if not ticket.done():  # one that was given up while waiting needs no slot
                self.active += 1
                ticket.set_result(None)

    def drop(self, ticket: asyncio.Future | None) -> None:
        """A ticket that will not be waited for after all."""
        if ticket is not None and ticket in self.waiters:
            self.waiters.remove(ticket)


def failure(exc: Exception) -> dict:
    """An error event: the message as the entrances always read it, and the failure's name beside it
    when the service named it, for a page that says it in the reader's language."""
    event = {"type": "error", "error": str(exc)}
    code, params = naming(exc)
    if code:
        event.update(code=code, params=params)
    return event


class AnswerService:
    """Answers as the page, the MCP tools and the chat channels are answered: the question's events
    one after another on the caller's loop, `queued` first when it has to wait its turn.

    The facts it needs are handed in as callables, so a saved configuration is read as it stands
    for each question and no entrance is ever answered by stale settings. `decisions` takes the
    request too, for the demo's per-session view; `view_lock` is the builds' own, held only as long
    as it takes to fix what this answer will be said from.
    """

    def __init__(self, *, config: Callable[[], Config], client_factory=default_client_factory,
                 builds: Builds, decisions: Callable[..., list] = lambda cfg, request=None: [],
                 published_room: Callable[[Config], Path] = lambda cfg: cfg.docs_dir.parent,
                 references: Callable[..., list] = audit.references, retrieval: Retrieval | None = None):
        self._config, self._client_factory = config, client_factory
        self._builds, self._decisions = builds, decisions
        self._published_room, self._references = published_room, references
        self.retrieval = retrieval if retrieval is not None else Retrieval()  # one index of the
        # published wiki for every question this service answers
        self.gate = Gate()  # the questions answered at once, and those waiting their turn

    async def ask(self, question: str, history: History, request=None) -> AsyncGenerator[dict, None]:
        """Answers one question: the events of its answering, in order, on this loop."""
        cfg = self._config()
        if not cfg.wiki_dir.is_dir():
            raise LookupError("wiki has not been built")
        # The reader is told at once when the question has to wait, so it can say so.
        ticket = self.gate.enter(cfg.qa_concurrency)
        holding = ticket is None  # a slot taken at once is held from here on
        try:
            if ticket is not None:
                yield {"type": "queued", "ahead": self.gate.ahead(ticket)}
                await self.gate.wait(ticket)
                holding = True
            queue = asyncio.Queue()
            with tempfile.TemporaryDirectory() as tmp:
                snapshot = replace(cfg, workspace=Path(tmp))

                def pin():
                    with self._builds.view_lock:
                        pinned_cfg = replace(publication.published_config(cfg), workspace=Path(tmp))
                        pinned_prompts = prompts.resolve_prompts(pinned_cfg, names={"qa_system", "qa_history"})
                        pinned = audit.pin_view(cfg, snapshot.wiki_dir, self._decisions(cfg, request))
                        room = self._published_room(cfg)
                        rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
                        return self._references(room), rid, pinned, pinned_cfg, pinned_prompts
                try:
                    refs, rid, pinned, snapshot, pinned_prompts = await asyncio.to_thread(pin)
                except ValueError as exc:
                    yield failure(exc)
                    return
                # The question's words are looked up in the wiki before the model is asked, off this
                # loop. The index is kept from question to question, and built again only when what
                # is published has changed.
                leads = await asyncio.to_thread(self.retrieval.hits, pinned.version, pinned.pages, question) \
                    if cfg.qa_retrieve else None

                def pages_of(text):
                    """The wiki pages an answer names, by path: what a link from outside, the bot's
                    card, can open where the wiki is read."""
                    named = {Path(name).stem: name for name in pinned.pages}
                    found = (target if target in pinned.pages else named.get(Path(target).stem)
                             for target in browse.links(text))
                    return list(dict.fromkeys(path for path in found if path))

                async def run():
                    def emit(event):
                        if event["type"] == "answer":
                            event["sources"] = browse.sources(event["text"], refs, rid)
                            event["outlinks"] = browse.links(event["text"])
                            event["pages"] = pages = pages_of(event["text"])
                            # What this answer was said from, so a reader can tell knowledge of one
                            # version from knowledge of another: the knowledge as it stood, which run
                            # its corpus came from, the decisions in force, and what still waits to
                            # be checked. The conflicts and decisions named are the ones on the pages
                            # the answer itself names; a decision gone stale is among the conflicts,
                            # its old ruling marked as history. `snapshot` is the same reading a rule
                            # is asked by, so the Web and an agent can compare what they were told.
                            event["knowledge_revision"] = pinned.knowledge_revision
                            event["build_run_id"] = rid
                            event["decision_version"] = pinned.decision_version
                            event["verification_status"] = pinned.verification_status
                            event["snapshot"] = pinned.snapshot
                            # Said by the service, as every entrance says it: whether the model
                            # answered that the wiki holds nothing on the question.
                            event["unanswered"] = query.unanswered(event["text"])
                            on = set(pages)
                            event["conflicts"] = [c for c in pinned.conflicts if on.intersection(c["paths"])]
                            event["decisions"] = [d for d in pinned.decisions if on.intersection(d["paths"])]
                        queue.put_nowait(event)
                    try:
                        await query.ask(question, snapshot, client_factory=self._client_factory, prompts_dir=pinned_prompts, on_event=emit,
                                        history=history, stream=cfg.qa_stream, leads=leads)
                    except Exception as exc:
                        emit(failure(exc))
                    finally:
                        queue.put_nowait(None)
                task = asyncio.create_task(run())
                try:
                    while (event := await queue.get()) is not None:
                        yield event
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
        finally:
            if holding:
                self.gate.release()
            else:
                self.gate.drop(ticket)
