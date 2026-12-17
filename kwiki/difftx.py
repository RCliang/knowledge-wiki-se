"""The diff batches as transactions: one batch's temporary modifications are the smallest unit of
commit and rollback, whole — never half of one.

Each batch works in an overlay of its own over the wiki as it stands — the batches before it
already committed, their verified results part of what it reads. What it writes is recorded; what
it deletes it says so, in an explicit list — a file gone from an overlay is a file untouched.
When a batch passes its validation its overlay is committed whole, file for file, never appended;
when it fails, or asks for the whole text, the overlay is discarded whole and the batch goes to
the standard full-document path once. The append-merge that once stitched concurrent writers
together is never called here: two batches that touch the same page meet by order, the later
reading the earlier's verified result, and either order leaves the same current facts.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .diffpack import Batch


@dataclass
class Outcome:
    """How one batch ended: committed whole, or rolled back to the full-text path."""
    batch: str
    committed: list = field(default_factory=list)   # the paths written into the wiki
    deleted: list = field(default_factory=list)     # the paths taken away, by name
    full_text: bool = False                         # rolled back, going the whole-document way
    reason: str = ""


def commit_overlay(wiki: Path, overlay: Path, deletions: list = ()) -> tuple[list, list]:
    """Commits an overlay whole: every file of it copied into the wiki, file for file — the
    append-merge is never called — and every named deletion taken away explicitly, a missing file
    in the overlay being no deletion at all. Returns (written, deleted) as relative paths."""
    written = []
    for path in sorted(overlay.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(overlay)
        target = wiki / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        written.append(rel.as_posix())
    deleted = []
    for named in deletions or ():
        target = wiki / named
        if target.is_file():
            target.unlink()
            deleted.append(named)
    return written, deleted


def discard(overlay: Path) -> None:
    """An overlay put away whole: whatever it held is gone, the wiki beneath it untouched."""
    shutil.rmtree(overlay, ignore_errors=True)


def run_serial(batches: list[Batch], *, wiki: Path, work: Path, execute, validate) -> list:
    """Runs the diff batches one after another, each in a fresh overlay over the wiki as it
    stands — the prior batches' verified results included, so two batches touching the same page
    meet by order and either order leaves the same current facts. `execute(batch, overlay)` runs
    the task and returns the model's answer; `validate(answer, batch)` is the program's own
    check. A batch that fails, times out, answers invalidly, or asks for the whole text is
    rolled back — its overlay discarded whole, the wiki restored to what stood before it — and
    marked for the standard full-document path once."""
    outcomes = []
    for place, batch in enumerate(batches, 1):
        name = "+".join(batch.members)
        overlay = work / f"overlay-{place}"
        discard(overlay)
        overlay.mkdir(parents=True)
        answer = execute(batch, overlay)
        verdict = validate(answer, batch)
        asked_whole = any(item.get("needs_full_extract") or item.get("status") == "needs_full_extract"
                          for item in (answer or {}).get("documents", []))
        if verdict["ok"] and not asked_whole:
            deletions = [path for item in (answer or {}).get("documents", [])
                         for path in (item.get("deletions") or [])]
            written, deleted = commit_overlay(wiki, overlay, deletions)
            discard(overlay)  # committed: the copy is the record now
            outcomes.append(Outcome(name, committed=written, deleted=deleted))
        else:
            discard(overlay)
            reason = "; ".join(verdict.get("problems") or []) or ("要求全文" if asked_whole else "校验未通过")
            outcomes.append(Outcome(name, full_text=True, reason=reason))
    return outcomes


__all__ = ["Batch", "Outcome", "commit_overlay", "discard", "run_serial"]
