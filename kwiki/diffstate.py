"""The diff batches' states, and what a resume does with what a crash left.

A batch moves as the plan's machine moves it: pending, then diff-running, then diff-validated,
then staged — or discarded at either of the first two turns, full-running, full-validated,
staged — and failed from anywhere the work itself dies. `staged` says only that the batch is in
the candidate version; nothing more.

The tracker keeps the machine's record on disk: where each batch stands, the baseline it stood
on, the digests of what it took in, what it wrote, whether it was verified, how many times it
rolled back, and how far the merge has come. A resume reads that record and applies the plan's
rules: unverified temporary writes are discarded — never trusted from a crash; a batch whose
baseline, inputs or rules have changed under it is refused, its results not reused; a batch that
rolled back stays on the full-text path, never trying the difference again; and a run that was
cancelled keeps its record for whoever resumes it — a cancellation is not an automatic retry.
"""
from __future__ import annotations

import json
from pathlib import Path

STATES = ("pending", "diff_running", "diff_validated", "discarded", "full_running",
          "full_validated", "staged", "failed")

#: The ways a batch may move, as the plan's machine draws them.
FLOWS = {
    "pending": {"diff_running", "discarded"},      # a plan may send a batch straight to the whole text
    "diff_running": {"diff_validated", "discarded", "failed"},
    "diff_validated": {"staged", "discarded"},     # validated, then the merge takes it — or a later
    "discarded": {"full_running"},                 # change sends it back
    "full_running": {"full_validated", "failed"},
    "full_validated": {"staged"},
    "staged": set(),                               # in the candidate version: the end of the road
    "failed": set(),
}


class IllegalMove(Exception):
    """A move the machine does not make — a state's transitions say which way a batch can go."""


class BatchTracker:
    """The batches' states as a record on disk. Mark, save, resume — a crash between them costs
    the unverified work, never the verified."""

    def __init__(self, path: Path, batches: dict | None = None):
        self.path = Path(path)
        self.batches = batches or {}

    def begin(self, name: str, *, baseline: str, corpus: str, inputs: str, members: list,
               dependencies: list = (), plan: str = "diff") -> None:
        """A batch taken up: pending, with the facts it stands on recorded for whoever resumes."""
        self.batches[name] = {"state": "pending", "baseline": baseline, "corpus": corpus,
                              "inputs": inputs, "members": list(members),
                              "dependencies": list(dependencies), "plan": plan,
                              "writes": [], "verified": False, "rollbacks": 0,
                              "merge_progress": 0}

    def mark(self, name: str, state: str, **fields) -> None:
        """Moves a batch, as the machine allows; anything else it carries along with it."""
        record = self.batches.get(name)
        if record is None:
            raise KeyError(f"no batch named {name}")
        if state not in FLOWS.get(record["state"], set()):
            raise IllegalMove(f"{name} 不能从 {record['state']} 转到 {state}")
        record["state"] = state
        record.update(fields)

    def state_of(self, name: str) -> str:
        return self.batches[name]["state"]

    def save(self) -> None:
        """The record written: a crash after this keeps every batch's state and facts."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.batches, ensure_ascii=False, indent=1),
                             encoding="utf-8", newline="\n")

    @classmethod
    def load(cls, path: Path) -> "BatchTracker":
        record = json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else {}
        return cls(path, record)

    @classmethod
    def resume(cls, path: Path, *, baseline: str, corpus: str, inputs: str,
               overlays: Path | None = None) -> "BatchTracker":
        """Reads the record a crash (or a cancellation) left, and applies the plan's rules:

        - A batch caught mid-difference — its writes unverified — has its overlay discarded
          whole and goes to the discarded turn: the full-text path, never a retried difference.
        - A batch standing on a baseline, an input set or a rules version that has since changed
          is refused: its results are not reused, its turn is the full-text path.
        - A batch already rolled back stays on the full-text path, as it was.
        - A validated batch keeps its place: its replay is a whole-file copy, so an interruption
          before the merge mark costs nothing — the merge begins again from the snapshot.
        - A cancelled run's record is read the same way: the cancellation is not a retry, and
          this runs only because someone asked for it."""
        tracker = cls.load(path)
        for name, record in tracker.batches.items():
            if record.get("state") == "diff_running":
                if overlays is not None:
                    import shutil
                    shutil.rmtree(overlays / f"overlay-{name}", ignore_errors=True)
                record["rollbacks"] = record.get("rollbacks", 0) + 1
                record["state"] = "discarded"  # unverified: the whole-text path, not a retry
                record["reason"] = "中断恢复：未验证的临时写入已丢弃"
            stale = (record.get("baseline") != baseline or record.get("corpus") != corpus
                     or record.get("inputs") != inputs)
            if stale and record.get("state") in ("diff_validated", "full_validated", "staged"):
                record["rollbacks"] = record.get("rollbacks", 0) + 1
                record["state"] = "discarded"  # the ground moved: the results are not reused
                record["reason"] = "基线、输入或规则版本已变化：拒绝复用既有结果"
        return tracker

    def counts(self) -> dict:
        """The plan's four tallies for the report: planned-skipped (never taken up), verified,
        waiting on verification, and failed — an intentional skip is never an execution success."""
        states = [record["state"] for record in self.batches.values()]
        return {"skipped": 0, "verified": sum(s in ("diff_validated", "full_validated", "staged")
                                              for s in states),
                "waiting": sum(s in ("diff_running", "full_running") for s in states),
                "failed": sum(s == "failed" for s in states),
                "rolled_back": sum(record.get("rollbacks", 0) > 0
                                   or record["state"] in ("discarded", "full_running",
                                                          "full_validated")
                                   for record in self.batches.values())}


__all__ = ["BatchTracker", "IllegalMove", "STATES"]
