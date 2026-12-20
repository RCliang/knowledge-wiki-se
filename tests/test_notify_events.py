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


import asyncio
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


# --- the one who sends what the queue holds ------------------------------------------------------------

from kwiki.channels import DeliveryError
from kwiki.notify import Worker
from kwiki.notify.delivery import CANCELLED, FAILED, PENDING, SENT


def a_worker(queue, sent, standings, refresh=None, clock=None):
    clock = clock or Ticking()
    async def send(target, message):
        sent.append((target.id, message))
        if isinstance(sent, dict):  # hmm — replaced below
            pass
    return Worker(queue, send=send, standings=standings, refresh=refresh, when=clock), clock


@pytest.mark.asyncio
async def test_a_temporary_failure_waits_out_its_backoff_and_the_fourth_ends_it():
    room = Path(tempfile.mkdtemp())
    try:
        clock = Ticking()
        queue = Queue(room, clock=clock)
        queue.put([a_telling()], "v1")
        sent, tried = [], 0

        async def refusing(target, message):
            nonlocal tried
            tried += 1
            raise DeliveryError("the platform is busy")

        standings = lambda: ([target_of("owner", FULL)], "v1")
        worker = Worker(queue, send=refusing, standings=standings, when=clock)
        await worker.pulse()  # the first try fails: 30 seconds to wait
        (record,) = queue.recent()
        assert (record.status, record.attempts, record.next_attempt) == (PENDING, 1, 1030.0)
        clock.now = 1030.0
        await worker.pulse()  # the second: two minutes
        (record,) = queue.recent()
        assert (record.attempts, record.next_attempt) == (2, 1150.0)
        clock.now = 1150.0
        await worker.pulse()  # the third: ten minutes
        (record,) = queue.recent()
        assert (record.attempts, record.next_attempt) == (3, 1750.0)
        clock.now = 1750.0
        await worker.pulse()  # the fourth failure ends the trying
        (record,) = queue.recent()
        assert record.status == FAILED and "the platform is busy" in record.last_error
        assert tried == 4  # the initial try and three retries — no more

        # a longer wait the platform itself asked for is honoured over the backoff
        clock.now, queue.put([a_telling("pub:y")], "v1")
        async def throttled(target, message):
            raise DeliveryError("too many requests", retry_after=900.0)
        worker = Worker(queue, send=throttled, standings=standings, when=clock)
        await worker.pulse()
        (record,) = [r for r in queue.recent() if r.event_id == "pub:y"]
        assert record.next_attempt == 2650.0  # the platform's 15 minutes, not the backoff's 30 seconds
    finally:
        shutil.rmtree(room, ignore_errors=True)


@pytest.mark.asyncio
async def test_a_permanent_failure_ends_the_trying_at_once():
    room = Path(tempfile.mkdtemp())
    try:
        clock = Ticking()
        queue = Queue(room, clock=clock)
        queue.put([a_telling()], "v1")

        async def refused(target, message):
            raise DeliveryError("the bot was removed from the chat", permanent=True)

        worker = Worker(queue, send=refused,
                        standings=lambda: ([target_of("owner", FULL)], "v1"), when=clock)
        await worker.pulse()
        (record,) = queue.recent()
        assert record.status == FAILED and record.attempts == 1  # once, and done
    finally:
        shutil.rmtree(room, ignore_errors=True)


@pytest.mark.asyncio
async def test_a_telling_whose_target_was_withdrawn_or_moved_is_cancelled_not_failed():
    room = Path(tempfile.mkdtemp())
    try:
        clock = Ticking()
        queue = Queue(room, clock=clock)
        queue.put([a_telling("pub:gone", "owner"), a_telling("pub:stopped", "ops"),
                   a_telling("pub:moved", "hook"), a_telling("pub:kept", "watcher")], "v1")
        sent = []

        async def send(target, message):
            sent.append(target.id)

        from dataclasses import replace as amended
        standings = lambda: ([target_of("watcher", FULL), target_of("ops", FULL, enabled=False),
                              amended(target_of("hook", FULL), problem="凭据未配置")], "v1")
        worker = Worker(queue, send=send, standings=standings, when=clock)
        await worker.pulse()
        by_id = {record.event_id: record.status for record in queue.recent()}
        assert by_id == {"pub:gone": CANCELLED, "pub:stopped": CANCELLED,
                         "pub:moved": CANCELLED, "pub:kept": SENT}
        assert sent == ["watcher"]  # only the one still standing as it was made

        # the targets moving under a new shape of configuration ends the waiting tellings too
        queue.put([a_telling("pub:v2", "watcher")], "v1")
        await Worker(queue, send=send, standings=lambda: ([target_of("watcher", FULL)], "v2"),
                     when=clock).pulse()
        (moved,) = [r for r in queue.recent() if r.event_id == "pub:v2"]
        assert moved.status == CANCELLED and "配置已变更" in moved.last_error
    finally:
        shutil.rmtree(room, ignore_errors=True)


@pytest.mark.asyncio
async def test_a_message_gone_stale_while_waiting_is_told_as_it_now_stands():
    room = Path(tempfile.mkdtemp())
    try:
        clock = Ticking()
        queue = Queue(room, clock=clock)
        queue.put([a_telling("pub:fresh", "owner"), a_telling("pub:stale", "owner")], "v1")
        sent = []

        async def send(target, message):
            sent.append(message)

        def refresh(message):
            if message.event_id == "pub:stale":
                return None  # what it had to say was settled while it waited
            return message

        worker = Worker(queue, send=send, standings=lambda: ([target_of("owner", FULL)], "v1"),
                        refresh=refresh, when=clock)
        await worker.pulse()
        assert len(sent) == 1 and sent[0].event_id == "pub:fresh"
        by_id = {record.event_id: record.status for record in queue.recent()}
        assert by_id["pub:stale"] == CANCELLED  # not sent, not failed: nothing left to say
        # the refresh runs only before the first send — a retried telling goes as it was made
    finally:
        shutil.rmtree(room, ignore_errors=True)


@pytest.mark.asyncio
async def test_a_restart_picks_up_where_the_queue_stands():
    room = Path(tempfile.mkdtemp())
    try:
        clock = Ticking()
        queue = Queue(room, clock=clock)
        queue.put([a_telling()], "v1")
        queue.retry("pub:x", "the platform was busy", 1030.0)  # a try failed before the restart
        clock.now = 1030.0

        async def send(target, message):
            pass

        # the worker after the restart is only a worker on the same queue
        again = Worker(queue, send=send, standings=lambda: ([target_of("owner", FULL)], "v1"),
                       when=clock)
        await again.pulse()
        (record,) = queue.recent()
        assert record.status == SENT  # the pending telling went out, on its due time
    finally:
        shutil.rmtree(room, ignore_errors=True)


# --- the card in a direct message --------------------------------------------------------------------

from kwiki.notify import FeishuSender, card_of


def texts_of(cards: dict) -> list[str]:
    return [part["content"] for part in cards["body"]["elements"] if part.get("tag") == "markdown"]


def test_the_card_says_the_counts_and_carries_the_entries():
    message = Message(event_id="pub:1", kind="publish", target_id="owner", revision="git:a83f27c",
                      run_id="run-101", at="2026-12-16T09:30:00Z",
                      events=({"type": "conflict.added", "count": 2},
                              {"type": "decision.stale", "count": 1}),
                      stale=({"issue_id": "i9", "topic": "支付重试上限", "seq": 4},),
                      returned=1, removed=1, changed_documents=12)
    cards = card_of(message, "https://kb.example.com")
    assert cards["header"]["title"]["content"] == "知识库更新 · 2 条新增冲突、1 条裁决待复核"
    assert cards["header"]["template"] == "blue"
    said = "\n".join(texts_of(cards))
    assert "本次更新 12 篇文档，已确认消除 1 条冲突，1 条冲突重新出现。" in said
    assert "git:a83f27c · run-101 · 2026-12-16T09:30:00Z" in said
    assert "[查看本次新增](https://kb.example.com/#/conflicts/added/git%3Aa83f27c)" in said
    assert "[前往复核](https://kb.example.com/#/conflicts/all/live)" in said
    assert "[查看构建报告](https://kb.example.com/#/runs/run-101)" in said
    assert "**待复核**　支付重试上限（原裁决依据已变化，请对照最新原文）" in said


def test_a_rollback_is_named_and_a_failure_says_what_stands():
    rolled = Message(event_id="pub:2", kind="publish", target_id="owner", revision="git:rb1",
                     rollback=True, events=({"type": "decision.stale", "count": 1},))
    cards = card_of(rolled, "https://kb.example.com")
    assert cards["header"]["title"]["content"] == "版本回滚 · 1 条裁决待复核"
    assert cards["header"]["template"] == "orange"

    failed = Message(event_id="fail:3", kind="failure", target_id="ops", run_id="run-9",
                     attempt=2, at="2026-12-16T09:31:00Z",
                     events=({"type": "build.failed", "count": 1},), error="目录检查未通过")
    cards = card_of(failed, "https://kb.example.com")
    assert cards["header"]["title"]["content"] == "构建未发布（第 2 次尝试）"
    assert cards["header"]["template"] == "red"
    said = "\n".join(texts_of(cards))
    assert "本次构建未发布：目录检查未通过。" in said
    assert "当前仍提供上次成功发布的知识。" in said
    assert "[查看构建报告](https://kb.example.com/#/runs/run-9)" in said


def test_without_an_address_the_card_spells_out_what_it_has_in_words():
    message = Message(event_id="pub:4", kind="publish", target_id="owner", revision="git:abc",
                      run_id="run-2", at="2026-12-16T09:30:00Z",
                      events=({"type": "decision.stale", "count": 1},))
    said = "\n".join(texts_of(card_of(message)))
    assert "http" not in said and "查看" not in said  # no domain is guessed, no link is offered
    assert "git:abc · run-2" in said  # the version and the run, in plain words


def test_the_sender_sends_as_the_bots_own_client_keyed_by_the_telling():
    import kwiki.bot as bots
    sent = []

    class Plain:
        def __init__(self, app_id, app_secret):
            self.app_id, self.app_secret = app_id, app_secret

        async def send(self, cards, to, key=""):
            sent.append((self.app_id, to, key, cards))
            return "om_1"

    monkey = pytest.MonkeyPatch()
    monkey.setattr(bots, "LongConnection", Plain)
    try:
        message = Message(event_id="pub:5", kind="publish", target_id="owner",
                          events=({"type": "conflict.added", "count": 1},))
        sender = FeishuSender(lambda: ("cli_x", "s3cret"))
        target = target_of("owner", FULL)

        async def go():
            await sender.send(target, message)

        asyncio.run(go())
    finally:
        monkey.undo()
    (app_id, to, key, cards), = sent
    assert (app_id, to, key) == ("cli_x", "ou_owner", "pub:5")  # the telling's own id is the key
    assert cards["header"]["title"]["content"] == "知识库更新 · 1 条新增冲突"


def test_what_feishu_would_not_take_is_told_as_a_delivery_error():
    import kwiki.bot as bots

    class Refusing:
        def __init__(self, app_id, app_secret):
            pass

        async def send(self, cards, to, key=""):
            raise RuntimeError(f"Feishu would not take the card: {self.code} {self.msg}")

    Refusing.code, Refusing.msg = "230027", "no permission"
    monkey = pytest.MonkeyPatch()
    monkey.setattr(bots, "LongConnection", Refusing)
    try:
        sender = FeishuSender(lambda: ("cli_x", "s"))
        message = Message(event_id="pub:6", kind="publish", target_id="owner", events=())

        async def go():
            await sender.send(target_of("owner", FULL), message)

        with pytest.raises(DeliveryError) as taken:
            asyncio.run(go())
        assert taken.value.permanent is True and "230027" in taken.value.reason

        Refusing.code, Refusing.msg = "11232", "frequency limit"
        with pytest.raises(DeliveryError) as taken:
            asyncio.run(go())
        assert taken.value.permanent is False  # a rate limit is worth waiting out
    finally:
        monkey.undo()


# --- the signed POST ----------------------------------------------------------------------------------

import hashlib
import hmac
import json as jsoned

import httpx

from kwiki.notify import WebhookSender, body_of, checked, reason_code, signature_of
from kwiki.notify.settings import Target


def hook_of(identity="ops", secret="signing-secret", url="https://ops.example.com/hook", events=("build.failed",)):
    return Target(identity, "webhook", tuple(events), "summary", True, "", url, secret)


def test_the_body_is_the_summary_alone_with_the_links_of_what_it_took():
    message = Message(event_id="evt_9e41c2", kind="publish", target_id="ops",
                      revision="git:a83f27c", run_id="run-101", at="2026-12-16T09:30:00Z",
                      events=({"type": "conflict.added", "count": 2},
                              {"type": "decision.stale", "count": 1}))
    body = jsoned.loads(body_of(message, "https://kb.example.com"))
    assert body["schema_version"] == 1 and body["event_id"] == "evt_9e41c2"
    assert body["occurred_at"] == "2026-12-16T09:30:00Z"
    assert body["knowledge_revision"] == "git:a83f27c" and body["run_id"] == "run-101"
    assert body["events"] == [{"type": "conflict.added", "count": 2},
                              {"type": "decision.stale", "count": 1}]
    assert body["links"] == {"added": "https://kb.example.com/#/conflicts/added/git:a83f27c",
                             "review": "https://kb.example.com/#/conflicts/all/live"}
    # nothing of a document, a note, a prompt, a stack or a token rides along
    said = body_of(message, "")
    assert b"conclusion" not in said and b"prompt" not in said
    assert "links" not in jsoned.loads(said)  # no address named: none offered


def test_a_failure_carries_its_attempt_and_a_short_reason_a_rollback_its_lack_of_a_run():
    failed = Message(event_id="fail:1", kind="failure", target_id="ops", run_id="run-9", attempt=3,
                     at="2026-12-16T09:31:00Z", events=({"type": "build.failed", "count": 1},),
                     error="publication blocked; see report.json\nTraceback (most recent call last): …")
    body = jsoned.loads(body_of(failed, "https://kb.example.com"))
    assert body["knowledge_revision"] == "" and body["events"] == [{"type": "build.failed", "count": 1}]
    assert body["attempt"] == 3
    assert body["reason"] == "publication blocked; see report.json"  # one line, no stack
    assert body["links"] == {"report": "https://kb.example.com/#/runs/run-9"}
    rolled = Message(event_id="pub:1", kind="publish", target_id="ops", revision="git:rb",
                     rollback=True, events=({"type": "decision.stale", "count": 1},))
    body = jsoned.loads(body_of(rolled, "https://kb.example.com"))
    assert body["run_id"] == "" and "report" not in body.get("links", {})
    assert reason_code("a\nb\nc") == "a"  # the first line alone


def test_the_signature_is_hmac_over_the_timestamp_and_the_body_as_sent():
    body = body_of(a_telling(), "https://kb.example.com")
    stamp = "1766244600"
    signed = signature_of("signing-secret", stamp, body)
    digest = hmac.new(b"signing-secret", stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    assert signed == f"sha256={digest}"  # what a receiver computes, ours matches


def test_the_address_is_looked_at_before_it_is_sent_to():
    for url, said in [("http://ops.example.com/hook", "HTTPS"), ("ftp://ops.example.com", "HTTPS"),
                      ("https://user:pass@ops.example.com", "凭据"),
                      ("https://127.0.0.1/hook", "本机"), ("https://10.0.0.5/hook", "内网"),
                      ("https://192.168.1.9/hook", "内网"), ("https://[::1]/hook", "本机")]:
        with pytest.raises(DeliveryError, match=said):
            checked(url)
    assert checked("https://ops.example.com/hook") == "https://ops.example.com/hook"
    assert checked("https://8.8.8.8/hook") == "https://8.8.8.8/hook"  # a public address is fine


class Replies:
    """A client that answers as the test needs, keeping what was asked of it."""
    def __init__(self, *answers):
        self.answers, self.posts = list(answers), []

    async def post(self, url, content=None, headers=None):
        self.posts.append((url, content, dict(headers)))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def aclose(self):
        pass


def a_reply(status, headers=None):
    return httpx.Response(status, headers=headers or {}, request=httpx.Request("POST", "https://x"))


@pytest.mark.asyncio
async def test_a_2xx_is_a_success_and_each_sending_signs_anew():
    told = a_telling()
    hook = hook_of(events=FULL)
    stamps = iter(["1766244600", "1766244900"])

    class Timed:
        def __call__(self):
            return int(next(stamps))

    client = Replies(a_reply(200), a_reply(200))
    sender = WebhookSender(client=client, when=Timed())
    for _ in range(2):
        await sender.send(hook, told, "https://kb.example.com")
    (url, body, headers), again = client.posts
    assert url == "https://ops.example.com/hook"
    assert headers["Content-Type"].startswith("application/json")
    assert headers["X-Kwiki-Timestamp"] == "1766244600"
    assert headers["X-Kwiki-Signature"] == signature_of(hook.secret, "1766244600", body)
    # the second sending: the same telling — the same body — signed anew
    (url2, body2, headers2) = again
    assert body2 == body and headers2["X-Kwiki-Timestamp"] == "1766244900"
    assert headers2["X-Kwiki-Signature"] != headers["X-Kwiki-Signature"]


@pytest.mark.asyncio
async def test_what_the_receiver_answers_decides_what_is_worth_waiting_out():
    told = a_telling()
    hook = hook_of(events=FULL)

    waited = Replies(a_reply(429, {"retry-after": "900"}), a_reply(429, {"retry-after": "900"}))
    with pytest.raises(DeliveryError) as taken:
        await WebhookSender(client=waited, when=lambda: 1000).send(hook, told)
    assert taken.value.permanent is False and taken.value.retry_after == 900.0  # the wait it named
    (url, body, headers), = waited.posts
    with pytest.raises(DeliveryError) as taken:
        await WebhookSender(client=waited, when=lambda: 1000).send(hook, told)
    assert taken.value.permanent is False and taken.value.retry_after == 900.0

    for status in (500, 503):
        with pytest.raises(DeliveryError) as taken:
            await WebhookSender(client=Replies(a_reply(status)), when=lambda: 1000).send(hook, told)
        assert taken.value.permanent is False and taken.value.retry_after is None

    for status in (301, 404, 410):
        with pytest.raises(DeliveryError) as taken:
            await WebhookSender(client=Replies(a_reply(status)), when=lambda: 1000).send(hook, told)
        assert taken.value.permanent is True  # not followed, not waited out

    with pytest.raises(DeliveryError) as taken:
        await WebhookSender(client=Replies(httpx.ConnectError("no road")),
                            when=lambda: 1000).send(hook, told)
    assert taken.value.permanent is False  # the road, not the receiver

    with pytest.raises(DeliveryError) as taken:
        await WebhookSender(client=Replies(a_reply(200)),
                            when=lambda: 1000).send(hook_of(url="http://ops.example.com"), told)
    assert "HTTPS" in taken.value.reason  # the address was looked at before the sending
