"""The event rules: what a publication put on record, which settled decisions it moved under
themselves, and whether a failed run ever published. Every fact comes from records that exist —
nothing is asked of a model, and nothing is guessed."""
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from kwiki import audit, lint
from kwiki.config import Config
from kwiki.notify import Facts, failure_is_real, publication_facts
from kwiki.server import Decision

DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"


@pytest.fixture
def cfg(tmp_path):
    cfg = Config(workspace=tmp_path / "kb")
    for name in ("wiki", "data_room"):
        shutil.copytree(DEMO / name, cfg.workspace / name)
    return cfg


def pages_of(cfg):
    return lint.load_wiki(cfg.wiki_dir)


def snapshot_of(cfg, revision, files, previous, **kwargs):
    room = cfg.docs_dir.parent
    return audit.snapshot(revision, audit.extract(files, room), room, previous, **kwargs)


def decide(cfg, snap, issue, status="resolved", actor="Owner", **fields):
    """One decision on an issue, saved as the endpoint saves one: the expected seq is the last
    record's, and the record that lands takes the next of its own."""
    events = audit.events(cfg)
    seq = max((event.get("seq", 0) for event in events if event["issue_id"] == issue["issue_id"]),
              default=0)
    body = Decision(revision=snap["revision"], seq=seq, evidence_hash=issue["evidence_hash"],
                    status=status, conclusion="采用30分钟", reason="评审记录", **fields)
    audit.save(cfg, audit.decision(snap, issue["issue_id"], body, actor), seq)
    return audit.events(cfg)


def without(needle: str):
    """A rewrite that drops every line the needle names — a conflict gone from the record."""
    def change(body: str) -> str:
        kept = [line for line in body.splitlines() if needle not in line]
        return "\n".join(kept) + ("\n" if body.endswith("\n") else "")
    return change


VALUE_CHANGED = {"entities/order-service.md"}  # the page whose numbers the demo corpus quarrels over


def with_pages(cfg, change):
    """The demo pages as `change` rewrites them."""
    return {path: change(body) for path, body in pages_of(cfg).items()}


def test_a_first_baseline_tells_nothing(cfg):
    initial = audit.current(cfg)
    facts = publication_facts(initial, None, [], revision="git:first", run_id="run-1")
    assert facts == Facts(revision="git:first", run_id="run-1", baseline=True)
    assert not facts.added and not facts.stale  # everything on record came with the library


def test_what_leaves_is_gone_and_what_returns_is_not_new(cfg):
    initial = audit.current(cfg)
    # the order-timeout conflict leaves the record — every line that carries it
    away = with_pages(cfg, without("order.close_timeout_sec"))
    empty = snapshot_of(cfg, "rev-empty", away, initial)
    facts = publication_facts(empty, initial, [])
    # the record's own call: the wiki line left while its sources stand — missing, not removed;
    # either way it is gone from the record, and told as that, not as new
    assert facts.missing + facts.removed == 1 and not facts.added and not facts.stale

    back = pages_of(cfg)  # the library as it stood: the conflict returns
    returned = snapshot_of(cfg, "rev-back", back, empty)
    facts = publication_facts(returned, empty, [])
    assert facts.returned == 1 and not facts.added  # returned is told as supplementary, not as new

    # a conflict that was never on record before: counted as new
    fresh = pages_of(cfg)
    fresh["escalations.md"] = fresh["escalations.md"] + "\n- CONFLICT: 新口径不一致。\n"
    grown = snapshot_of(cfg, "rev-grown", fresh, returned)
    facts = publication_facts(grown, returned, [])
    assert len(facts.added) == 1 and not facts.stale


def test_a_settled_decision_whose_evidence_moved_is_told_to_look_at_again(cfg):
    initial = audit.current(cfg)
    first = list(initial["issues"].values())[0]
    history = decide(cfg, initial, first)
    # the evidence under the decision changes: the same record, now stale
    changed = with_pages(cfg, lambda body: body.replace("=900", "=1200"))
    snap = snapshot_of(cfg, "rev2", changed, initial)
    facts = publication_facts(snap, initial, history, revision="git:second", run_id="run-2")
    told, = facts.stale
    assert told["issue_id"] == first["issue_id"] and told["seq"] == 1  # the record that settled it


def test_what_the_matrix_says_not_to_tell(cfg):
    initial = audit.current(cfg)
    first, second = list(initial["issues"].values())

    # only ever acknowledged — no settled decision to move: nothing to tell
    acknowledged = decide(cfg, initial, first, status="acknowledged")
    changed = with_pages(cfg, lambda body: body.replace("=900", "=1200"))
    snap = snapshot_of(cfg, "rev2", changed, initial)
    assert publication_facts(snap, initial, acknowledged).stale == ()

    # reopened by a later decision: the record stands open, not stale
    settled = decide(cfg, initial, first)
    reopened = decide(cfg, initial, first, status="open")
    snap2 = snapshot_of(cfg, "rev3", changed, initial)
    assert publication_facts(snap2, initial, reopened).stale == ()

    # already stale at the last publication: the next one does not tell it again
    once = snapshot_of(cfg, "rev4", changed, initial)
    again = with_pages(cfg, lambda body: body.replace("=900", "=1500"))
    twice = snapshot_of(cfg, "rev5", again, once)
    assert publication_facts(twice, once, settled).stale == ()

    # the issue itself is gone: not a decision to look at again
    away = with_pages(cfg, without("order.close_timeout_sec"))
    vanished = snapshot_of(cfg, "rev6", away, initial)
    assert publication_facts(vanished, initial, settled).stale == ()
    facts = publication_facts(vanished, initial, settled)
    assert facts.missing + facts.removed == 1  # the issue itself is gone


def test_a_failure_is_told_only_when_the_run_never_published(cfg, monkeypatch):
    import kwiki.notify.events as events
    job = {"run_id": "run-9", "status": "failed", "error": "lint blocked"}
    published = SimpleNamespace(corpus_id=lambda wiki: "run-9")
    nothing = SimpleNamespace(corpus_id=lambda wiki: (_ for _ in ()).throw(ValueError("no git")))
    monkeypatch.setattr(events, "worktree", published)
    assert failure_is_real(cfg, job) is False  # the knowledge stands: not a failure to tell
    monkeypatch.setattr(events, "worktree", nothing)
    assert failure_is_real(cfg, job) is True
    assert failure_is_real(cfg, {"status": "cancelled", "run_id": "run-9"}) is False
    assert failure_is_real(cfg, {"status": "interrupted", "run_id": "run-9"}) is False
    assert failure_is_real(cfg, {"status": "completed", "run_id": "run-9"}) is False
