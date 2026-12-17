"""The plan a diff-only run is made from, and the report it leaves: what the last run left
unfinished, what this one changed, and how the two came out.

The planning order is the plan's own: the last run's list is read first, this run's changes are
merged over it, the stages to run are decided — and only then is anything judged skipped or
metadata-only. A document that changed again keeps its earliest unfinished wait and takes its new
digest; what finished last time is not redone.

The report says the four tallies — verified, waiting, failed, rolled back — and the mapping from
the batches as they were planned to the batches as they ended: a batch that rolled back shows
both, where it went and why. An intentional skip is never counted among the successes. And the
comparison mode: a candidate run that only reports — no publication, no adjudication written —
says what it would have done, for a reviewer to hold against the standard path.
"""
from __future__ import annotations

from .diffplan import plan_changes
from .diffstate import BatchTracker


def carry_over(tracker: BatchTracker) -> list:
    """The documents the last run left unfinished: still waiting, or rolled back and never taken
    the whole-text way to its end. Read before anything else — the plan begins with them."""
    unfinished = []
    for name, record in tracker.batches.items():
        if record.get("state") in ("diff_running", "full_running", "discarded", "pending", "failed"):
            unfinished.extend(record.get("members") or [name])
    return sorted(set(unfinished))


def plan_run(tracker: BatchTracker | None, changes: dict, cfg, previous) -> dict:
    """The plan for one diff-only run, in the plan's order: the last run's unfinished documents
    read first and merged over with this run's changes — a document that appears again keeps its
    place and takes the new judgement — the stages decided from the admission, and only then,
    last, whether the run as a whole is a skip or metadata-only. An empty plan says skip; a
    metadata-only change set says metadata-only; neither judgement ever reaches a document."""
    carried = carry_over(tracker) if tracker else []
    merged = {"added": list(changes["added"]), "deleted": list(changes["deleted"]),
              "modified": sorted(set(changes["modified"]) | set(carried))}
    planned = plan_changes(cfg, merged, previous)
    planned["carry_over"] = [slug for slug in carried if slug in merged["modified"]]
    small, full = planned["small"], planned["full"]
    if not small and not full:
        planned["verdict"] = "skipped"  # nothing to do: said only now, after the reading
    elif not small and not planned["carry_over"] and all(
            not (changes.get("changes") or {}).values() for _ in (0,)):
        planned["verdict"] = "full"
    else:
        planned["verdict"] = "diff"
    return planned


def report_of(planned: dict, outcomes: list, tracker: BatchTracker | None = None) -> dict:
    """The run's report: the four tallies, and the mapping from the batches as planned to the
    batches as they ended — every rolled-back batch shown with where it went and why, its
    original membership kept beside it. Refusal reasons travel with their documents. A skip is a
    skip: never a success, never a failure, said as what it is."""
    counts = {"verified": 0, "waiting": 0, "failed": 0, "rolled_back": 0}
    mapping = []
    by_slug = {record["slug"]: record for group in ("small", "full") for record in planned.get(group, [])}
    outcome_by_batch = {outcome.batch: outcome for outcome in outcomes}
    for outcome in outcomes:
        if outcome.full_text:
            counts["rolled_back"] += 1
        elif outcome.committed or outcome.deleted:
            counts["verified"] += 1
        else:
            counts["waiting"] += 1
    for name, outcome in outcome_by_batch.items():
        original = [record for record in planned.get("small", []) + planned.get("full", [])
                    if name in record["slug"] or record["slug"] in name]
        mapping.append({"batch": name,
                        "original": [r["slug"] for r in original] or name.split("+"),
                        "ended": "full_text" if outcome.full_text else "committed",
                        "reason": outcome.reason,
                        "writes": list(outcome.committed), "deletions": list(outcome.deleted)})
    if tracker is not None:
        tallies = tracker.counts()
        counts = {key: max(counts[key], tallies.get(key, 0)) for key in counts}
    return {"verdict": planned.get("verdict"), "counts": counts, "batches": mapping,
            "refusals": [{"slug": record["slug"], "reason": record["reason"]}
                         for record in planned.get("full", []) if record.get("reason")]}


def comparison_report(planned: dict, report: dict) -> dict:
    """What a comparison run says instead of publishing: the plan it ran, the report of how the
    difference path ended, and the word that nothing was published and no adjudication written —
    for a reviewer to hold against the standard path, before any library is switched on."""
    return {"mode": "comparison", "published": False, "adjudication": "untouched",
            "plan": {"verdict": planned.get("verdict"),
                     "small": [r["slug"] for r in planned.get("small", [])],
                     "full": [r["slug"] for r in planned.get("full", [])],
                     "carry_over": planned.get("carry_over", [])},
            "report": report}


__all__ = ["carry_over", "comparison_report", "plan_run", "report_of"]
