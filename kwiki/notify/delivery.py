"""The pending tellings, kept in the workspace as one small SQLite file: what is to be sent, to
which target as it was configured when the telling was made, what the message was, how far the
trying has gone, and when the next try comes.

The queue is kept apart from the knowledge on purpose. A record that would not write says so in
the run's diagnostics and nothing more — it never turns a published build into a failed one, and
a failed delivery never rolls a publication back. Nothing in the record is a secret: the message
holds counts and issue titles, the target an alias; what the target is reached with stays where
it lives, in the settings and the environment.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass

from .summaries import Message

PENDING, SENT, FAILED, CANCELLED = "pending", "sent", "failed", "cancelled"


@dataclass(frozen=True)
class Record:
    """One telling as it stands in the queue: the message it carries, how the trying is going,
    and — when the trying is over — how it ended."""
    event_id: str
    target: str
    kind: str
    config_version: str
    message: dict            # the telling as it was made, in full — counts and issue titles
    status: str
    attempts: int
    next_attempt: float      # unix seconds; a sent or failed record keeps its last one
    last_error: str
    created_at: float
    updated_at: float


class Queue:
    """The tellings of one workspace. Writes are idempotent by a telling's own id: a resend or a
    restart leaves a telling already standing as it is, and the id itself is derived from what
    the telling is about, so it holds across retries and restarts alike."""

    def __init__(self, workspace, clock=time.time):
        self.path = workspace / "notify" / "deliveries.sqlite3"
        self._clock = clock
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS deliveries ("
                       "event_id TEXT PRIMARY KEY, target TEXT NOT NULL, kind TEXT NOT NULL,"
                       "config_version TEXT NOT NULL, message TEXT NOT NULL, status TEXT NOT NULL,"
                       "attempts INTEGER NOT NULL, next_attempt REAL NOT NULL, last_error TEXT,"
                       "created_at REAL NOT NULL, updated_at REAL NOT NULL)")

    def _db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return closing(sqlite3.connect(self.path))

    def put(self, messages: list[Message], config_version: str) -> list[str]:
        """Takes tellings into the queue, at once and idempotently. A telling already standing —
        the same one sent again, or found again after a restart — is left exactly as it is; the
        tellings that were not standing are returned, in the order given."""
        now, taken = self._clock(), []
        with self._db() as db, db:
            for message in messages:
                standing = db.execute("SELECT 1 FROM deliveries WHERE event_id=?",
                                      (message.event_id,)).fetchone()
                if standing:
                    continue  # the same telling: no second copy, no reset of its trying
                db.execute("INSERT INTO deliveries VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           (message.event_id, message.target_id, message.kind, config_version,
                            json.dumps(asdict(message), ensure_ascii=False), PENDING, 0, now,
                            "", now, now))
                taken.append(message.event_id)
        return taken

    def due(self, limit: int = 32) -> list[Record]:
        """The tellings whose next try has come, oldest first: the ones the worker takes up."""
        now = self._clock()
        with self._db() as db:
            rows = db.execute(
                "SELECT * FROM deliveries WHERE status=? AND next_attempt<=?"
                " ORDER BY next_attempt, created_at LIMIT ?", (PENDING, now, limit)).fetchall()
        return [self._of(row) for row in rows]

    def settled(self, event_id: str) -> None:
        """A telling sent: it is done, and its trying is over."""
        with self._db() as db, db:
            db.execute("UPDATE deliveries SET status=?, last_error='', updated_at=? WHERE event_id=?",
                       (SENT, self._clock(), event_id))

    def retry(self, event_id: str, error: str, next_attempt: float) -> None:
        """A try that did not take, with the wait the platform asked for or the backoff names."""
        with self._db() as db, db:
            db.execute("UPDATE deliveries SET attempts=attempts+1, last_error=?, next_attempt=?,"
                       " updated_at=? WHERE event_id=?",
                       (error, next_attempt, self._clock(), event_id))

    def given_up(self, event_id: str, error: str) -> None:
        """A telling whose trying is over without a send: the reason stays for the page to say."""
        with self._db() as db, db:
            db.execute("UPDATE deliveries SET status=?, attempts=attempts+1, last_error=?,"
                       " updated_at=? WHERE event_id=?",
                       (FAILED, error, self._clock(), event_id))

    def cancel_for(self, target: str) -> int:
        """A target withdrawn or replaced: its pending tellings are taken out of the queue —
        what was already sent stays sent, and the record of what was cancelled stays for the
        diagnostics. Returns how many were cancelled."""
        with self._db() as db, db:
            counted = db.execute("SELECT COUNT(*) FROM deliveries WHERE target=? AND status=?",
                                 (target, PENDING)).fetchone()[0]
            db.execute("UPDATE deliveries SET status=?, updated_at=? WHERE target=? AND status=?",
                       (CANCELLED, self._clock(), target, PENDING))
        return counted

    def cancel(self, event_id: str, reason: str) -> None:
        """One telling taken out of the queue — its target was withdrawn, or what it had to say
        was settled while it waited. The record and the reason stay for the diagnostics."""
        with self._db() as db, db:
            db.execute("UPDATE deliveries SET status=?, last_error=?, updated_at=? WHERE event_id=?",
                       (CANCELLED, reason, self._clock(), event_id))

    def recent(self, limit: int = 100) -> list[Record]:
        """The tellings as they stand, newest first: what the settings page shows of them."""
        with self._db() as db:
            rows = db.execute("SELECT * FROM deliveries ORDER BY updated_at DESC, created_at DESC"
                              " LIMIT ?", (limit,)).fetchall()
        return [self._of(row) for row in rows]

    def _of(self, row) -> Record:
        return Record(row[0], row[1], row[2], row[3], json.loads(row[4]), row[5], row[6],
                      row[7], row[8] or "", row[9], row[10])


def message_of(record: Record) -> Message:
    """The telling a record carries, back as it was made."""
    return Message(**{**record.message, "events": tuple(record.message.get("events") or ()),
                      "stale": tuple(record.message.get("stale") or ()),
                      "added": tuple(record.message.get("added") or ())})


__all__ = ["CANCELLED", "FAILED", "Message", "PENDING", "Queue", "Record", "SENT", "message_of"]
