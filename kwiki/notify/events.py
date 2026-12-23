"""What changed, as the notification rules read it: the conflicts a publication put on record,
the decisions whose evidence moved under them, and whether a failed run ever published.

Nothing here asks a model anything — every fact comes from records that already exist: the audit
snapshots a publication stands between, the decision history fixed at the moment it switched, and
the run's own standing. What a record does not say is not guessed: a field that is missing is
omitted, not inferred.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .. import audit, worktree


@dataclass(frozen=True)
class Facts:
    """The facts of one publication or one failure, before any target filters them: counts and
    issue references, never a document's words. `stale` carries the issues whose settled
    decisions the publication moved — the ones a maintainer is asked to look at again."""
    revision: str = ""           # the knowledge revision that stands now; "" for a failure
    run_id: str = ""             # the run that published; "" for a rollback
    rollback: bool = False       # a rollback, named as one, not counted as ordinary additions
    added: tuple = ()            # {issue_id, topic} newly on record (conflict.added)
    stale: tuple = ()            # {issue_id, topic, seq} of decisions gone stale (decision.stale)
    returned: int = 0            # re-appeared conflicts — told as supplementary, not as new
    removed: int = 0             # confirmed gone — told as 已确认消除
    missing: int = 0             # evidence thin on the ground — told as supplementary
    changed_documents: int = 0   # documents the run took in, changed or cleared — from its record
    baseline: bool = False       # the first establishment of a library: nothing came before it
    error: str = ""              # a failure's reason, as the run said it


def publication_facts(snap: dict, before: dict | None, history: list, *,
                      revision: str = "", run_id: str = "", rollback: bool = False,
                      changed_documents: int = 0) -> Facts:
    """The facts of one publication, read between the snapshot it stands on and the one it
    replaced, under the decision history fixed at the moment the knowledge switched. New
    conflicts are counted from the record's own delta; a decision counts as gone stale only when
    the same record settled it before the change, still stands after it, and has now gone stale
    under the same record — reopened, replaced, already stale, or missing evidence do not count.
    A first baseline tells nothing: there was nothing before it to change."""
    if before is None:
        return Facts(revision=revision, run_id=run_id, rollback=rollback, baseline=True)
    view_before, view_after = audit.view(before, history), audit.view(snap, history)
    was = {issue["issue_id"]: issue for issue in view_before["issues"]
           if issue["issue_id"] in (before.get("issues") or {})}
    held = set(snap.get("issues") or {})
    stale = []
    for issue in view_after["issues"]:
        # only the issues the new snapshot still holds — what it no longer sees is gone, and
        # what went missing is told as that, not as a decision to look at again
        if issue["issue_id"] not in held:
            continue
        earlier = was.get(issue["issue_id"])
        if (earlier is not None and earlier["status"] == "resolved" and not earlier["stale"]
                and issue["stale"] and issue.get("seq") and issue.get("seq") == earlier.get("seq")):
            stale.append({"issue_id": issue["issue_id"], "topic": issue["topic"], "seq": issue["seq"]})
    delta = snap.get("delta") or {}
    issues = snap.get("issues") or {}
    # a rollback resets the terms of the evidence: what it brings back is not counted as newly
    # found, only the decisions it moved under themselves are told
    added = () if rollback else tuple(
        {"issue_id": key, "topic": (issues.get(key) or {}).get("topic", "")}
        for key in (delta.get("added") or []))
    return Facts(
        revision=revision, run_id=run_id, rollback=rollback,
        added=added,
        stale=tuple(stale),
        changed_documents=changed_documents,
        returned=len(delta.get("returned") or []),
        removed=len(delta.get("removed") or []),
        missing=len(delta.get("missing") or ()))


def failure_is_real(cfg, job: dict) -> bool:
    """Whether a failed run is a failure worth telling about: the run never published. A run that
    published and then failed — a report that would not write, a cleanup that broke — leaves the
    knowledge standing, and standing knowledge is not a failure; a cancelled or interrupted run
    was never finished failing."""
    if job.get("status") != "failed":
        return False
    try:
        return worktree.corpus_id(cfg.wiki_dir) != job.get("run_id")
    except ValueError:  # nothing published to speak of at all
        return True


__all__ = ["Facts", "publication_facts", "failure_is_real"]
