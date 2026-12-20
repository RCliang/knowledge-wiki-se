"""One telling, per target, of what changed: the subscription filtered first, the counts merged
after — and nothing at all when nothing the target takes happened.

A publication becomes at most one message per target: its own events, its own detail, and the
supplementary counts that say what else moved. A failure is told per attempt, to whoever takes
failures. The identifiers are derived from what the message is about — the knowledge, the
revision or the run and its attempt, the target — so the same telling keeps the same id across
retries and restarts, and two tellings never share one.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..audit import digest
from .events import Facts
from .settings import Target, serving

DETAIL_ROOM = 3  # issues a card in detail has room for, the decisions to look at again first


@dataclass(frozen=True)
class Message:
    """What one target is told about one publication or failure: the counts of the events it
    subscribed to, the issues a card in detail may show, and where the rest of it is. Platform
    words are the senders' business; this is the telling itself."""
    event_id: str                 # stable across retries and restarts: what it is about, digested
    kind: str                     # publish / failure
    target_id: str
    revision: str = ""            # the knowledge that stands; "" for a failure
    run_id: str = ""              # the run that published or failed; "" for a rollback
    attempt: int = 0              # which attempt of the run failed
    rollback: bool = False        # a rollback, named as one
    at: str = ""                  # when it happened, ISO — set by the caller
    events: tuple = ()            # ({"type": ..., "count": n},) — only what this target takes
    stale: tuple = ()             # the decisions to look at again, up to the room a card has
    added: tuple = ()             # the new conflicts the room had left for
    returned: int = 0             # supplementary: re-appeared
    removed: int = 0              # supplementary: confirmed gone (已确认消除)
    missing: int = 0              # supplementary: evidence thin on the ground
    changed_documents: int = 0    # supplementary: documents the run took in
    error: str = ""               # a failure's reason, as the run said it
    test: bool = False            # a fictional telling for trying a target with


def _publish_id(kb: str, revision: str, target_id: str) -> str:
    return "pub:" + digest([kb, revision, target_id])


def _failure_id(kb: str, run_id: str, attempt: int, target_id: str) -> str:
    return "fail:" + digest([kb, run_id, attempt, target_id])


def publish_summaries(facts: Facts, targets: list[Target], *, kb: str = "kb",
                      at: str = "") -> list[Message]:
    """One message per target for one publication: filtered by what the target takes, counted
    after, at most one each. The first establishment of a library tells nobody anything. A
    rollback is named as one: its decisions gone stale are told, its conflicts are not counted
    as newly found. A target in detail sees at most `DETAIL_ROOM` issues, the decisions to look
    at again first; the rest of them are in the report."""
    if facts.baseline:
        return []
    messages = []
    for target in serving(targets):
        events = []
        if "conflict.added" in target.events and facts.added:
            events.append({"type": "conflict.added", "count": len(facts.added)})
        if "decision.stale" in target.events and facts.stale:
            events.append({"type": "decision.stale", "count": len(facts.stale)})
        if not events:
            continue  # nothing this target takes happened: no empty summary is sent
        room = DETAIL_ROOM if target.detail == "detailed" else 0
        stale = tuple(facts.stale[:room])
        added = tuple(facts.added[:room - len(stale)]) if room else ()
        messages.append(Message(
            event_id=_publish_id(kb, facts.revision, target.id), kind="publish",
            target_id=target.id, revision=facts.revision, run_id=facts.run_id,
            rollback=facts.rollback, at=at, events=tuple(events), stale=stale, added=added,
            returned=facts.returned, removed=facts.removed, missing=facts.missing,
            changed_documents=facts.changed_documents))
    return messages


def failure_summaries(facts: Facts, targets: list[Target], *, kb: str = "kb", at: str = "",
                      run_id: str = "", attempt: int = 0) -> list[Message]:
    """One message per target for one failed attempt: only the targets that take failures, told
    per attempt, with the reason the run gave. A run that published is not a failure to tell —
    the caller checks that before the facts come here."""
    messages = []
    for target in serving(targets):
        if "build.failed" not in target.events:
            continue
        messages.append(Message(
            event_id=_failure_id(kb, run_id, attempt, target.id), kind="failure",
            target_id=target.id, run_id=run_id, attempt=attempt, at=at,
            events=({"type": "build.failed", "count": 1},), error=facts.error))
    return messages


def stale_pruned(message: Message, still: set) -> Message | None:
    """A message whose decisions to review are checked as they stand now: one that was settled
    while the message waited is dropped, and the counts say so; a message with nothing left to
    say says nothing. A message whose issues all stand is given back as it was."""
    kept = tuple(issue for issue in message.stale if issue["issue_id"] in still)
    if kept == message.stale:
        return message
    events = []
    for event in message.events:
        if event["type"] == "decision.stale":
            if kept:
                events.append({**event, "count": len(kept)})
        else:
            events.append(event)
    if not events:
        return None
    from dataclasses import replace
    return replace(message, stale=kept, events=tuple(events))


def sample_for(target: Target, *, at: str, token: str) -> Message:
    """A fictional telling for trying a target with: marked as a test, made of nothing real — no
    knowledge read, no model asked — only the shape of what a telling is, with the counts of the
    events the target takes and issues named as the fictions they are."""
    event_id = "test:" + digest([target.id, token])
    if "build.failed" in target.events:
        return Message(event_id=event_id, kind="failure", target_id=target.id, run_id="test-run",
                       attempt=1, at=at, events=({"type": "build.failed", "count": 1},),
                       error="测试样例：目录检查未通过（虚构）", test=True)
    events, stale, added = [], (), ()
    if "conflict.added" in target.events or not target.events:
        events.append({"type": "conflict.added", "count": 2})
        added = ({"issue_id": "test-added", "topic": "测试新增议题（虚构）"},)
    if "decision.stale" in target.events:
        events.append({"type": "decision.stale", "count": 1})
        stale = ({"issue_id": "test-stale", "topic": "测试复核议题（虚构）", "seq": 1},)
    return Message(event_id=event_id, kind="publish", target_id=target.id, revision="git:test",
                   run_id="test-run", at=at, events=tuple(events), stale=stale, added=added,
                   changed_documents=2, test=True)


__all__ = ["DETAIL_ROOM", "Message", "failure_summaries", "publish_summaries", "sample_for",
           "stale_pruned"]
