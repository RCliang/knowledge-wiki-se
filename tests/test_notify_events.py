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


# --- one telling, per target ------------------------------------------------------------------------

from kwiki.notify import Message, failure_summaries, publish_summaries
from kwiki.notify.settings import Target


def target_of(identity, events, detail="summary", enabled=True):
    return Target(identity, "feishu" if identity != "hook" else "webhook", tuple(events), detail,
                  enabled, recipient="ou_" + identity)


FULL = ("conflict.added", "decision.stale", "build.failed")


def test_a_publication_is_told_once_per_target_as_each_takes_it():
    facts = Facts(revision="git:r2", run_id="run-2", added=({"issue_id": "i1", "topic": "订单关单"},
                                                            {"issue_id": "i2", "topic": "支付重试"}),
                  stale=({"issue_id": "i3", "topic": "营收口径", "seq": 5},),
                  returned=1, removed=1, missing=1, changed_documents=12)
    both = [target_of("owner", FULL), target_of("watcher", ("decision.stale",)),
            target_of("quiet", ("build.failed",))]
    messages = publish_summaries(facts, both, kb="kb", at="2026-12-16T09:30:00Z")
    # one telling each for the two that take what happened; the failures-only target gets nothing
    assert [message.target_id for message in messages] == ["owner", "watcher"]
    owner, watcher = messages
    assert owner.events == ({"type": "conflict.added", "count": 2}, {"type": "decision.stale", "count": 1})
    assert (owner.returned, owner.removed, owner.missing, owner.changed_documents) == (1, 1, 1, 12)
    assert watcher.events == ({"type": "decision.stale", "count": 1},)  # its own subscription alone
    # the id is what the message is about: the same telling keeps it, another target has its own
    assert owner.event_id != watcher.event_id
    assert publish_summaries(facts, both, kb="kb") == publish_summaries(facts, both, kb="kb")


def test_nothing_taken_happened_no_empty_summary_is_sent():
    facts = Facts(revision="git:r3", run_id="run-3", returned=2)  # supplementary alone
    assert publish_summaries(facts, [target_of("owner", FULL)]) == []
    baseline = Facts(revision="git:first", run_id="run-1", added=({"issue_id": "x", "topic": "t"},),
                     baseline=True)
    assert publish_summaries(baseline, [target_of("owner", FULL)]) == []  # first baseline: nothing


def test_a_card_in_detail_has_room_for_three_the_decisions_first():
    stale = tuple({"issue_id": f"s{n}", "topic": f"裁决{n}", "seq": n} for n in range(3))
    added = tuple({"issue_id": f"a{n}", "topic": f"新增{n}"} for n in range(4))
    facts = Facts(revision="git:r4", added=added, stale=stale)
    told, = publish_summaries(facts, [target_of("owner", FULL, detail="detailed")])
    # the three decisions to look at again fill the room: the new conflicts stay in the report
    assert [issue["issue_id"] for issue in told.stale] == ["s0", "s1", "s2"] and told.added == ()
    fewer = Facts(revision="git:r4", added=added, stale=stale[:1])
    told, = publish_summaries(fewer, [target_of("owner", FULL, detail="detailed")])
    assert [issue["issue_id"] for issue in told.stale] == ["s0"]
    assert [issue["issue_id"] for issue in told.added] == ["a0", "a1"]  # the room left over
    # a summary target sees the counts only
    summary, = publish_summaries(fewer, [target_of("boss", FULL)])
    assert summary.stale == () and summary.added == ()
    assert {event["type"]: event["count"] for event in summary.events} == {
        "conflict.added": 4, "decision.stale": 1}


def test_a_rollback_is_named_as_one_and_adds_nothing_as_new():
    facts = Facts(revision="git:r5", rollback=True, stale=({"issue_id": "i3", "topic": "营收",
                                                            "seq": 5},), returned=2)
    told, = publish_summaries(facts, [target_of("owner", FULL)])
    assert told.rollback is True and told.events == ({"type": "decision.stale", "count": 1},)
    assert told.event_id != publish_summaries(Facts(revision="git:r6", rollback=True,
                                                    stale=facts.stale),
                                              [target_of("owner", FULL)])[0].event_id


def test_a_failure_is_told_per_attempt_to_whoever_takes_them():
    facts = Facts(error="lint blocked the publication")
    messages = failure_summaries(facts, [target_of("owner", FULL), target_of("ops", ("build.failed",)),
                                         target_of("watcher", ("decision.stale",))],
                                 kb="kb", run_id="run-9", attempt=2, at="2026-12-16T09:31:00Z")
    assert [message.target_id for message in messages] == ["owner", "ops"]
    owner = messages[0]
    assert owner.kind == "failure" and owner.events == ({"type": "build.failed", "count": 1},)
    assert owner.run_id == "run-9" and owner.attempt == 2 and owner.error == "lint blocked the publication"
    assert owner.revision == ""  # a failure stands on no version
    # another attempt of the same run is another telling, with an id of its own
    again = failure_summaries(facts, [target_of("owner", FULL)], kb="kb", run_id="run-9", attempt=3)
    assert again[0].event_id != owner.event_id
    # a disabled target is told nothing
    assert failure_summaries(facts, [target_of("off", FULL, enabled=False)], kb="kb",
                             run_id="run-9", attempt=2) == []


# --- the queue of pending tellings -------------------------------------------------------------------

from kwiki.notify import Message
from kwiki.notify.delivery import CANCELLED, FAILED, PENDING, SENT, Queue, message_of


def a_telling(event_id="pub:x", target="owner", kind="publish", **fields):
    return Message(event_id=event_id, kind=kind, target_id=target,
                   events=({"type": "conflict.added", "count": 2},), **fields)


class Ticking:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now


import shutil
import tempfile


def test_a_telling_is_taken_once_and_stays_itself_across_a_restart():
    clock = Ticking()
    room = Path(tempfile.mkdtemp())
    try:
        queue = Queue(room, clock=clock)
        taken = queue.put([a_telling()], "v1")
        assert taken == ["pub:x"]
        # the same telling again — a resend, a restart's second look — costs nothing
        assert queue.put([a_telling()], "v1") == []
        record, = queue.due()
        assert (record.status, record.attempts, record.config_version) == (PENDING, 0, "v1")
        assert record.message["events"] == [{"type": "conflict.added", "count": 2}]

        # a restart is only the queue opened again: the telling stands as it was
        queue.settled("pub:x")
        again = Queue(room, clock=clock)
        assert again.due() == []  # sent stays sent
        (standing,) = again.recent()
        assert standing.status == SENT and standing.event_id == "pub:x"
        # and the message comes back as it went in
        told = message_of(standing)
        assert told.events == ({"type": "conflict.added", "count": 2},) and told.target_id == "owner"
    finally:
        shutil.rmtree(room, ignore_errors=True)


def test_the_due_come_oldest_first_and_retries_wait_their_turn():
    room = Path(tempfile.mkdtemp())
    try:
        clock = Ticking()
        queue = Queue(room, clock=clock)
        queue.put([a_telling("pub:a", "owner"), a_telling("pub:b", "ops")], "v1")
        queue.retry("pub:a", "the platform was busy", 1030.0)  # 30 seconds later, the first backoff
        queue.put([a_telling("pub:c", "ops")], "v1")
        clock.now = 1010.0
        due = [record.event_id for record in queue.due()]
        assert due == ["pub:b", "pub:c"]  # the retried one waits for its turn; the rest, oldest first
        (standing,) = [record for record in queue.due() if record.event_id == "pub:b"]
        assert standing.attempts == 0  # the retry touched only the one it named
        queue.settled("pub:b")
        queue.settled("pub:c")  # the worker sent them
        clock.now = 1030.0
        assert [record.event_id for record in queue.due()] == ["pub:a"]
        (a,) = queue.due()
        assert a.last_error == "the platform was busy"
    finally:
        shutil.rmtree(room, ignore_errors=True)


def test_giving_up_and_cancelling_end_the_trying_without_erasing_the_record():
    room = Path(tempfile.mkdtemp())
    try:
        clock = Ticking()
        queue = Queue(room, clock=clock)
        queue.put([a_telling("fail:1", "ops", "failure"), a_telling("fail:2", "ops", "failure"),
                   a_telling("pub:z", "owner")], "v1")
        queue.given_up("fail:1", "永久错误：令牌被吊销")
        counted = queue.cancel_for("ops")
        assert counted == 1  # the given-up one is no longer pending; the other is taken out
        standings = {record.event_id: record.status for record in queue.recent()}
        assert standings == {"fail:1": FAILED, "fail:2": CANCELLED, "pub:z": PENDING}
        (lost,) = [record for record in queue.recent() if record.event_id == "fail:1"]
        assert "令牌被吊销" in lost.last_error  # the reason stays for the page to say
    finally:
        shutil.rmtree(room, ignore_errors=True)
