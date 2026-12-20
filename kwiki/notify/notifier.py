"""The bridge the build crosses to tell: a publication or a failure arrives as facts — snapshots
fixed at the switch, a job's own standing — and leaves as tellings in the queue, made once and
kept until they are sent.

Nothing here asks a model anything, and nothing here reaches a platform: the facts become
messages, the messages queue entries, and the sending is the worker's, in its own time, apart
from anything the build holds.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .events import Facts, failure_is_real, publication_facts
from .settings import Target
from .summaries import failure_summaries, publish_summaries


class Notifier:
    """Takes what the build hands over — a publication confirmed, a run failed, a rollback done —
    and turns it into tellings for whoever is configured to hear, taken into the queue once. The
    tellings are made against the snapshots the build itself fixed: nothing is re-read, nothing
    is re-decided, and nothing of the telling ever reaches back into the build's outcome."""

    def __init__(self, queue, settings_of, stamp=None):
        self._queue = queue
        self._settings_of = settings_of  # () -> (targets as they stand, their config version)
        self._stamp = stamp or (lambda: datetime.now(timezone.utc).isoformat())

    def published(self, cfg, job, before, snap, history, commit) -> int:
        """A publication confirmed by the switch: what it changed, told to whoever takes it. The
        counts of the documents come from the run's own record; the revision is the commit the
        knowledge now stands on."""
        targets, version = self._settings_of()
        if not targets:
            return 0
        changes = job.get("changes") or {}
        facts = publication_facts(
            snap, before, history, revision="git:" + commit, run_id=str(job.get("run_id") or ""),
            changed_documents=sum(len(group) for group in changes.values() if isinstance(group, list)))
        messages = publish_summaries(facts, targets, kb=str(cfg.workspace), at=self._stamp())
        return len(self._queue.put(messages, version))

    def failed(self, cfg, job) -> int:
        """A run that ended failed: told per attempt — the run's own number of it — but only when
        the run never published. Standing knowledge is not a failure, whatever broke after it."""
        if not failure_is_real(cfg, job):
            return 0
        targets, version = self._settings_of()
        if not targets:
            return 0
        facts = Facts(error=str(job.get("error") or ""))
        messages = failure_summaries(facts, targets, kb=str(cfg.workspace), at=self._stamp(),
                                     run_id=str(job.get("run_id") or ""),
                                     attempt=int(job.get("attempt") or 1))
        return len(self._queue.put(messages, version))

    def rolled_back(self, cfg, before, snap, history, revision) -> int:
        """A rollback, told by the same rules a publication is: the decisions it moved under
        themselves, named as a rollback — its conflicts are not counted as newly found."""
        targets, version = self._settings_of()
        if not targets:
            return 0
        facts = publication_facts(snap, before, history, revision="git:" + str(revision), rollback=True)
        messages = publish_summaries(facts, targets, kb=str(cfg.workspace), at=self._stamp())
        return len(self._queue.put(messages, version))


__all__ = ["Notifier"]
