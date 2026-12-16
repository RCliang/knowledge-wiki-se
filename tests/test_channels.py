"""The channels a question can arrive by: the shared protocol an adapter keeps, the hub that keeps
questions in order and answers going out once, the manager that starts and stops connections, and
the adapters themselves. Platforms are stood in for; the protocol is what is under test here."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from kwiki.channels import (ADAPTERS, Adapter, AdapterStatus, DeliveryError, DeliveryHandle,
                            IncomingQuestion, PendingMessage, is_available)

REPO = Path(__file__).resolve().parents[1]
PLATFORMS = ("lark_oapi", "slack", "slack_bolt", "slack_sdk")


def test_importing_the_channels_loads_no_platform_sdk():
    """An adapter's SDK is the adapter's own business, and only when it connects: importing the
    channel package in a fresh interpreter costs no lark and no slack, whatever is installed."""
    code = ("import json, sys; import kwiki.channels; "
            "print(json.dumps([m for m in sys.modules if m.split('.')[0] in " f"{PLATFORMS!r}]))")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(REPO), timeout=60)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == []


def test_the_registry_names_the_adapters_without_importing_any():
    assert ADAPTERS == ("feishu", "slack") and is_available("feishu") and is_available("slack")
    assert not is_available("teams") and not is_available("")


def test_a_question_carries_its_own_isolation_keys():
    """A question knows the installation it belongs to and the conversation it is part of: a
    private chat is a person's, a channel message belongs to its thread."""
    private = IncomingQuestion("feishu", "tenant-1", "app-1", "oc_1", "dm", "ou_alice", "e_1", "om_1", "读超时是多少？")
    channel = IncomingQuestion("slack", "T1", "B1", "C1", "channel", "U1", "e_2", "m_2", "what is Acme?",
                               thread_id="1620.01")
    assert private.scope == ("feishu", "tenant-1", "app-1") and private.scope != channel.scope
    assert private.conversation == ("oc_1", "ou_alice")
    assert channel.conversation == ("C1", "1620.01")
    rootless = IncomingQuestion("slack", "T1", "B1", "C1", "channel", "U1", "e_3", "m_3", "?")
    assert rootless.conversation == ("C1", "m_3")  # a top-level mention is its own thread's root


def test_a_handle_is_bound_to_one_generation_of_one_connection():
    handle = DeliveryHandle("feishu", "tenant-1", "app-1", "oc_1", "om_9", generation=3)
    assert handle.scope == ("feishu", "tenant-1", "app-1")
    later = DeliveryHandle("feishu", "tenant-1", "app-1", "oc_1", "om_9", generation=4)
    assert handle != later  # the same message of a new connection is not the old one's target


def test_a_delivery_error_says_whether_a_retry_can_mend_it():
    temporary = DeliveryError("too many requests", retry_after=1.5)
    permanent = DeliveryError("the bot was removed from the chat", permanent=True)
    once = DeliveryError("the send came to nothing")
    assert (temporary.permanent, temporary.retry_after) == (False, 1.5)
    assert permanent.permanent and permanent.retry_after is None
    assert not once.permanent and once.reason == "the send came to nothing"


def test_a_pending_message_names_what_the_reader_waits_through():
    looking, queued, busy = PendingMessage("q"), PendingMessage("q", "queued", 2), PendingMessage("q", "busy")
    assert (looking.state, looking.ahead) == ("looking", 0)
    assert (queued.state, queued.ahead) == ("queued", 2)
    assert busy.state == "busy"
    assert PendingMessage("q") == PendingMessage("q")  # a value, not an identity


class FakeAdapter:
    """An adapter in full, of no platform at all: what it is asked is kept, and what it answers is
    named in advance. It stands for Feishu, Slack or a community adapter equally well.

    `answering` maps a message state to a `DeliveryError` to raise on its send; `update_failures`
    maps "queued" / "answer" / "error" to a list of exceptions, each raised once, in order, before
    the update goes through. `send_refusals` lists plain exceptions raised on send, one per call."""

    name = "fake"
    install_hint = "none-needed"

    def __init__(self, answering=None, update_failures=None):
        self.kept = []
        self.refusals = {state: list(errors) for state, errors in (answering or {}).items()}
        self.update_failures = {kind: list(errors) for kind, errors in (update_failures or {}).items()}
        self.kept_answers, self.calls = [], []

    def is_available(self):
        return True

    def start(self, config, on_question, generation):
        self.kept.append(("start", config, generation))

    def stop(self):
        self.kept.append(("stop",))

    def reload(self, config, on_question, generation):
        self.kept.append(("reload", config, generation))

    def status(self):
        return AdapterStatus("fake", enabled=True, installed=True, state="connected")

    def test_connection(self, config):
        return self.status()

    async def send_pending(self, question, message):
        self.kept.append(("send", question.message_id, message.state))
        refusals = self.refusals.get(message.state)
        if refusals:
            error = refusals.pop(0)
            raise error if isinstance(error, DeliveryError) else DeliveryError(str(error), permanent=True)
        return DeliveryHandle(question.channel, question.tenant_id, question.installation_id,
                              question.chat_id, question.message_id, generation=0)

    async def _through(self, kind, handle):
        self.calls.append(kind)
        failures = self.update_failures.get(kind)
        if failures:
            raise failures.pop(0)

    async def update_queued(self, handle, message):
        await self._through("queued", handle)
        self.kept.append(("queued", handle.message_id, message.ahead))

    async def update_answer(self, handle, answer):
        await self._through("answer", handle)
        self.kept.append(("answer", handle.message_id))
        self.kept_answers.append((handle.message_id, answer))

    async def update_error(self, handle, reason):
        await self._through("error", handle)
        self.kept.append(("error", handle.message_id, reason))


def test_an_adapter_keeps_the_protocol_without_a_platform():
    """The protocol is small enough to be kept whole by hand — no platform, no SDK, no connection:
    everything an adapter is asked, and everything it answers, in plain calls."""
    assert isinstance(FakeAdapter(), Adapter)  # structural: it keeps the whole protocol


# --- what an answer looks like in a chat -------------------------------------------------------------

from kwiki.channels import FormattedAnswer, cleaned, format_answer, title_of

ANSWER = ("存在口径冲突：公司口径 2.24 亿美元 [source: doc-a | as-of: 2024-02-28]，"
          "分析师口径 1.98 亿美元 [source: doc-b | as-of: 2024-05-14]。"
          "详见 [[entities/order-service]]。")
EVENT = {
    "type": "answer", "status": "ok", "text": ANSWER,
    "sources": [{"doc_slug": "doc-a", "title": "公司口径文档", "url": "https://docs.example.com/a"},
                {"doc_slug": "doc-b", "title": "分析师纪要", "url": ""}],
    "pages": ["entities/order-service.md"],
    "conflicts": [{"issue_id": "i1", "topic": "营收口径", "text": "CONFLICT: 营收口径",
                   "status": "open", "stale": False,
                   "paths": ["entities/order-service.md", "escalations.md"],
                   "sources": [{"doc_slug": "doc-a", "title": "公司口径文档"},
                               {"doc_slug": "doc-b", "title": "分析师纪要"}]}],
    "decisions": [],
    "usage": {"seconds": 3.4},
}


def test_the_public_address_is_used_only_when_it_is_one_to_build_on():
    assert cleaned("https://kb.example.com/") == "https://kb.example.com"
    assert cleaned("http://kb.example.com/team") == "http://kb.example.com/team"
    assert cleaned("kb.example.com") == ""            # no scheme: a name, not an address
    assert cleaned("javascript:alert(1)") == ""       # not a page a link may open
    assert cleaned("https://user:pass@kb.example.com") == ""
    assert cleaned("") == ""


def test_an_answer_is_shaped_what_a_chat_can_show():
    shown = format_answer("营收口径是什么？", EVENT, public_url="https://kb.example.com/")
    assert isinstance(shown, FormattedAnswer)
    assert shown.title == "营收口径是什么？" and shown.state == "answered" and not shown.truncated
    assert "[1]" in shown.body and "[2]" in shown.body and "**" not in shown.body
    assert "[[" not in shown.body and "order-service" in shown.body  # the page is named, not linked
    assert [(s.number, s.name, s.url) for s in shown.sources] == [
        (1, "公司口径文档", "https://docs.example.com/a"), (2, "分析师纪要", "")]
    assert [(p.name, p.url) for p in shown.pages] == [
        ("order-service", "https://kb.example.com/#/wiki/entities/order-service.md")]
    assert shown.pages_note == "查看当前版本"  # the link opens the wiki as it now stands
    assert shown.conflicts == ["⚠️ 营收口径（order-service、escalations）：公司口径文档 与 分析师纪要"]
    assert shown.decisions == [] and shown.seconds == 3.4


def test_without_a_public_address_the_pages_are_named_and_not_linked():
    shown = format_answer("营收口径是什么？", EVENT)
    assert [(p.name, p.url) for p in shown.pages] == [("order-service", "")]
    assert shown.pages_note == ""  # nothing is offered as openable, so nothing is marked current


def test_a_long_answer_is_cut_and_what_matters_is_kept():
    long_event = {**EVENT, "text": "很长的回答。" * 400}
    shown = format_answer("营收口径是什么？", long_event, room=600)
    assert shown.truncated and len(shown.body) < 800
    assert "只放得下前面这一部分" in shown.body
    # the conflicts, the decisions and the sources are kept whole: they are the reason to trust the rest
    assert shown.conflicts and len(shown.conflicts[0]) > 10 and len(shown.sources) == 2


def test_a_settled_decision_and_a_failed_answer_are_shown_as_what_they_are():
    settled = format_answer("q", {**EVENT, "decisions": [
        {"issue_id": "i1", "topic": "营收口径", "status": "resolved",
         "paths": ["entities/order-service.md"], "sources": [],
         "decision": {"status": "resolved", "conclusion": "采用公司口径", "reason": "评审记录"}}]})
    assert settled.decisions == ["✅ 营收口径：采用公司口径（评审记录）"]
    failed = format_answer("q", {**EVENT, "status": "failed", "text": "", "pages": [], "conflicts": []})
    assert failed.state == "failed" and failed.body == ""
    unanswered = format_answer("q", {**EVENT, "text": "知识库中未收录该问题。"})
    assert unanswered.state == "unanswered"


def test_a_title_long_enough_to_name_a_room_is_cut_to_it():
    long = "这句话要长到超过一张卡片给标题留出的六十个字符位置才算数 " * 3
    assert len(title_of(long)) == 60 and title_of("短问题") == "短问题"


# --- the hub ----------------------------------------------------------------------------------------

from kwiki.channels import ConversationHub

QUESTION = "读超时是多少？"


def arrives(event_id, message=None, chat="oc_1", user="ou_alice", channel="feishu", kind="dm",
            thread="", text=QUESTION):
    """A question as an adapter hands it over."""
    return IncomingQuestion(channel, "t1", "a1", chat, kind, user, event_id, message or f"om_{event_id}",
                            text, thread_id=thread)


class Scripted:
    """The answer service, stood in for: the events each question is told to say, and a hold that
    keeps an answer going until the test lets it end. What it was asked — question and history —
    is kept, as the real service keeps its own."""

    def __init__(self):
        self.asked, self.scripts, self.holds = [], {}, {}

    def script(self, question, events):
        self.scripts[question] = events

    def hold_on(self, question):
        self.holds[question] = asyncio.Event()

    def let_go(self, question):
        self.holds.get(question, asyncio.Event()).set()

    async def __call__(self, question, history, request=None):
        self.asked.append((question, [dict(turn) for turn in history]))
        for event in self.scripts.get(question, [{"type": "answer", "status": "ok", "text": f"answer to {question}"}]):
            if event == "hold":
                await self.holds.setdefault(question, asyncio.Event()).wait()
                continue
            yield event


_waits = []


async def _no_wait(seconds):
    _waits.append(seconds)


def taken(scripted, adapter, *, authorize=None, queue_limit=16, per_conversation_limit=3,
          limits=lambda: (5, 20_000), retries=3, backoff=0.0, clock=lambda: 0.0):
    """A hub on the scripted service and the fake adapter, with no waits and a clock that stands
    still, as a test needs."""
    return ConversationHub(scripted, authorize=authorize, limits=limits, queue_limit=queue_limit,
                           per_conversation_limit=per_conversation_limit, retries=retries,
                           backoff=backoff, clock=clock, sleep=_no_wait)


@pytest.mark.asyncio
async def test_a_question_is_answered_with_one_card_that_is_finished():
    scripted, adapter = Scripted(), FakeAdapter()
    scripted.script(QUESTION, [{"type": "queued", "ahead": 2}, {"type": "step_start"},
                               {"type": "answer", "status": "ok", "text": "答案在这里"}])
    hub = taken(scripted, adapter)
    await hub.take(adapter, arrives("e_1"))
    assert [step[:2] for step in adapter.kept] == [("send", "om_e_1"), ("queued", "om_e_1"),
                                                   ("answer", "om_e_1")]
    assert adapter.kept[0][2] == "looking" and adapter.kept[1][2] == 2
    (message, answer), = adapter.kept_answers
    assert answer["text"] == "答案在这里" and answer["steps"] == 1


@pytest.mark.asyncio
async def test_an_event_the_platform_sends_again_is_answered_once():
    """Feishu and Slack both send an event again when they are not sure it was taken: it costs one
    answer and one card, however many times it arrives."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter)
    first = asyncio.create_task(hub.take(adapter, arrives("e_1")))
    await asyncio.sleep(0)  # the first has been taken in
    again = asyncio.create_task(hub.take(adapter, arrives("e_1")))
    await asyncio.gather(first, again)
    assert scripted.asked == [(QUESTION, [])] and len(adapter.kept) == 2  # send + answer, once
    # a resend after the end costs nothing either: the event is remembered as dealt with
    await hub.take(adapter, arrives("e_1"))
    assert len(scripted.asked) == 1


@pytest.mark.asyncio
async def test_a_question_not_ours_to_answer_is_dropped_without_a_word():
    """Only a permitted person's private chat is answered by default: anything else is dropped, and
    the drop is remembered, so a platform's resend of it costs nothing either."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter, authorize=lambda q: False)
    await hub.take(adapter, arrives("e_1"))
    await hub.take(adapter, arrives("e_1"))
    assert scripted.asked == [] and adapter.kept == []


@pytest.mark.asyncio
async def test_two_conversations_are_answered_together_and_one_conversation_in_order():
    """Questions of different conversations go together; questions of one conversation wait for
    their earlier ones to end, and are read with what those earlier ones were answered."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter)
    scripted.script("held", ["hold", {"type": "answer", "status": "ok", "text": "the held answer"}])
    one = asyncio.create_task(hub.take(adapter, arrives("e_1", chat="oc_1", user="ou_a", text="held")))
    await asyncio.sleep(0.05)  # the first is held mid-answer
    other = asyncio.create_task(hub.take(adapter, arrives("e_2", chat="oc_2", user="ou_b", text="held")))
    await asyncio.sleep(0.05)
    assert [q for q, _ in scripted.asked] == ["held", "held"]  # both are being answered together
    scripted.let_go("held")
    await asyncio.gather(one, other)
    assert [step for step in adapter.kept if step[0] == "answer"] == [
        ("answer", "om_e_1"), ("answer", "om_e_2")]

    # The same conversation's questions go one after another, in order of arrival.
    scripted.asked.clear()
    scripted.script("q1", ["hold", {"type": "answer", "status": "ok", "text": "a1"}])
    scripted.script("q2", [{"type": "answer", "status": "ok", "text": "a2"}])
    first = asyncio.create_task(hub.take(adapter, arrives("e_3", chat="oc_9", user="ou_z", text="q1")))
    second = asyncio.create_task(hub.take(adapter, arrives("e_4", chat="oc_9", user="ou_z", text="q2")))
    await asyncio.sleep(0.05)
    assert [q for q, _ in scripted.asked] == ["q1"]  # q2 waits for q1 to end
    scripted.let_go("q1")
    await asyncio.gather(first, second)
    assert [q for q, _ in scripted.asked] == ["q1", "q2"]
    _, history = scripted.asked[-1]
    assert history == [{"question": "q1", "answer": "a1"}]  # read in the context of what came before


@pytest.mark.asyncio
async def test_a_full_waiting_room_says_so_and_takes_nothing_more():
    """The waiting room has bounds — one for everyone together, one for a single conversation.
    Past either, the reader is told the service is busy, and no model is started for them."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter, queue_limit=1)
    scripted.script("held", ["hold", {"type": "answer", "status": "ok", "text": "done"}])
    answering = asyncio.create_task(hub.take(adapter, arrives("e_1", chat="oc_1", user="ou_a", text="held")))
    await asyncio.sleep(0.05)  # the first is mid-answer, held there
    same_chat = asyncio.create_task(hub.take(adapter, arrives("e_2", chat="oc_1", user="ou_a", text="later")))
    other_chat = asyncio.create_task(hub.take(adapter, arrives("e_3", chat="oc_2", user="ou_b", text="later")))
    await asyncio.sleep(0.05)
    sent = [step for step in adapter.kept if step[0] == "send"]
    assert [step[2] for step in sent] == ["looking", "busy"]  # the one answering; the 3rd refused
    assert [q for q, _ in scripted.asked] == ["held"]  # the 2nd waits its turn, and has not been asked
    scripted.let_go("held")
    await asyncio.gather(answering, same_chat, other_chat)
    assert [q for q, _ in scripted.asked] == ["held", "later"]  # the waiting one was answered after all
    sent = [step for step in adapter.kept if step[0] == "send"]
    assert [step[2] for step in sent] == ["looking", "busy", "looking"]  # its card came with its turn


@pytest.mark.asyncio
async def test_one_conversation_is_not_piled_up_without_end():
    """A conversation may hold only so many questions at once: past that, the reader is told the
    service is busy rather than left waiting behind a pile of their own earlier questions."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter, per_conversation_limit=1)
    scripted.script("held", ["hold", {"type": "answer", "status": "ok", "text": "done"}])
    answering = asyncio.create_task(hub.take(adapter, arrives("e_1", chat="oc_1", user="ou_a", text="held")))
    await asyncio.sleep(0.05)
    same_chat = asyncio.create_task(hub.take(adapter, arrives("e_2", chat="oc_1", user="ou_a", text="next")))
    await asyncio.sleep(0.05)
    sent = [step for step in adapter.kept if step[0] == "send"]
    assert [step[2] for step in sent] == ["looking", "busy"]  # the one being answered, and the refusal
    scripted.let_go("held")
    await asyncio.gather(answering, same_chat)
    assert [q for q, _ in scripted.asked] == ["held"]  # the refused one was never asked


@pytest.mark.asyncio
async def test_a_card_that_cannot_be_sent_stops_the_question():
    """No card, no answer: the model is never started on the strength of a send that did not land.
    The refusal is remembered, so a platform's resend does not start it either."""
    scripted = Scripted()
    adapter = FakeAdapter(answering={"looking": ["the platform would take no card"]})
    hub = taken(scripted, adapter, retries=2)
    await hub.take(adapter, arrives("e_1"))
    assert scripted.asked == []
    sends = [step for step in adapter.kept if step[0] == "send"]
    assert len(sends) == 1  # a placeholder is sent once: the failure was final, so no retry
    await hub.take(adapter, arrives("e_1"))
    assert scripted.asked == [] and len(adapter.kept) == 1


@pytest.mark.asyncio
async def test_a_placeholder_the_platform_would_not_take_yet_is_sent_again():
    """A send refused for the moment — a rate limit, with the platform naming its own wait — is
    tried again, and the answer goes ahead when one lands."""
    scripted = Scripted()
    adapter = FakeAdapter(answering={"looking": [DeliveryError("too many requests", retry_after=0.0)]})
    hub = taken(scripted, adapter, retries=1)
    await hub.take(adapter, arrives("e_1"))
    sends = [step for step in adapter.kept if step[0] == "send"]
    assert len(sends) == 2 and scripted.asked == [(QUESTION, [])]  # sent again, and answered
    assert adapter.kept[-1][0] == "answer"


@pytest.mark.asyncio
async def test_an_answer_that_never_comes_or_fails_is_said_so_and_not_remembered():
    """A model that gives no answer, or breaks on the way, ends as a failure on the card — and
    never as a turn of the conversation, so a follow-up is not read in the context of a failure."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter)
    scripted.script(QUESTION, [{"type": "step_start"}])  # the answer never came
    await hub.take(adapter, arrives("e_1"))
    assert adapter.kept[-1][:2] == ("error", "om_e_1") and "没有得到回答" in adapter.kept[-1][2]

    scripted.script(QUESTION, [{"type": "error", "error": "the model endpoint is gone"}])
    await hub.take(adapter, arrives("e_2"))
    assert "model endpoint is gone" in adapter.kept[-1][2]

    scripted.script(QUESTION, [{"type": "answer", "status": "failed", "text": "", "error": "no answer"}])
    await hub.take(adapter, arrives("e_3"))
    assert "no answer" in adapter.kept[-1][2]

    scripted.script(QUESTION, ["hold"])
    unbuilt = asyncio.create_task(hub.take(adapter, arrives("e_4")))
    await asyncio.sleep(0.02)
    hub.cancel_scope(("feishu", "t1", "a1"))
    with pytest.raises(asyncio.CancelledError):
        await unbuilt
    scripted.let_go(QUESTION)
    # nothing of the conversation survived: no failure ever became a turn of it
    scripted.script("follow-up", [{"type": "answer", "status": "ok", "text": "ok"}])
    scripted.asked.clear()
    await hub.take(adapter, arrives("e_5"))
    _, history = scripted.asked[0]
    assert history == []


@pytest.mark.asyncio
async def test_an_answer_that_cannot_be_delivered_is_retried_not_reasked():
    """The answer is had, and the card will not take it: what is retried is the delivery of the
    answer as it was already computed — the question is never asked again, and the answer is
    remembered once however many deliveries it takes."""
    scripted = Scripted()
    adapter = FakeAdapter(update_failures={"answer": [DeliveryError("too many requests")]})
    hub = taken(scripted, adapter, retries=2)
    await hub.take(adapter, arrives("e_1"))
    assert adapter.calls.count("answer") == 2  # delivered on the second try
    assert [step for step in adapter.kept if step[0] == "answer"] == [("answer", "om_e_1")]
    assert len(scripted.asked) == 1  # and asked once only
    (message, answer), = adapter.kept_answers
    assert answer["text"] == "answer to 读超时是多少？"


@pytest.mark.asyncio
async def test_a_delivery_past_all_retry_or_past_our_permission_ends_there():
    """A delivery that cannot be mended — permanent, or past its retries — ends with a failure said
    on the card and no more asking. A delivery whose question is no longer ours to answer is not
    retried at all: the answer stays undelivered, and the reader is told nothing."""
    scripted = Scripted()
    permanent = FakeAdapter(update_failures={"answer": [DeliveryError("the bot was removed", permanent=True)]})
    hub = taken(scripted, permanent, retries=3)
    await hub.take(adapter := permanent, arrives("e_1"))
    assert [("error", "om_e_1", "回答有了，但没能发出来。")] == [step for step in permanent.kept if step[0] == "error"]

    scripted, gone = Scripted(), FakeAdapter(update_failures={"answer": [DeliveryError("rate limited")]})
    allowed = {"e_1": True}
    hub = taken(scripted, gone, retries=3, authorize=lambda q: allowed.pop(q.event_id, True))
    await hub.take(gone, arrives("e_1"))
    assert [step for step in gone.kept if step[0] == "error"] == []  # no longer ours: nothing sent
    assert len(scripted.asked) == 1


@pytest.mark.asyncio
async def test_a_card_of_one_installation_is_never_answered_on_behalf_of_another():
    """Two installations of one platform on one service are strangers to each other: the same event
    id, even the same chat and user, is each installation's own to answer."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter)
    first = asyncio.create_task(hub.take(adapter, arrives("e_1")))
    await asyncio.sleep(0)
    twin = IncomingQuestion("feishu", "t2", "a1", "oc_1", "dm", "ou_alice", "e_1", "om_e_1", QUESTION)
    await asyncio.gather(first, hub.take(adapter, twin))
    assert len(scripted.asked) == 2 and len(adapter.kept) == 4


@pytest.mark.asyncio
async def test_the_queue_updates_are_kept_down_to_one_a_while():
    """A reader waiting their turn is told where they stand, but not at every step of everyone
    else's: updates that come close together are held back to the first of them."""
    scripted, adapter = Scripted(), FakeAdapter()
    hub = taken(scripted, adapter, clock=lambda: 0.0)  # a clock that never moves: nothing is due
    scripted.script(QUESTION, [{"type": "queued", "ahead": 3}, {"type": "queued", "ahead": 2},
                               {"type": "queued", "ahead": 1}, {"type": "answer", "status": "ok", "text": "ok"}])
    await hub.take(adapter, arrives("e_1"))
    queued = [step for step in adapter.kept if step[0] == "queued"]
    assert queued == [("queued", "om_e_1", 3)]  # the first said it; the rest were too close behind

    class Ticking:
        def __init__(self): self.now = 0.0
        def __call__(self): return self.now

    clock = Ticking()
    scripted2, adapter2 = Scripted(), FakeAdapter()
    hub2 = taken(scripted2, adapter2, clock=clock)
    scripted2.script(QUESTION, [{"type": "queued", "ahead": 3}, "hold",
                                {"type": "queued", "ahead": 2}, {"type": "answer", "status": "ok", "text": "ok"}])
    task = asyncio.create_task(hub2.take(adapter2, arrives("e_1")))
    await asyncio.sleep(0.05)  # the first place in line has been said, and the answer is held
    clock.now += 5  # a while has passed: the next place in line is worth saying
    scripted2.let_go(QUESTION)
    await task
    queued = [step for step in adapter2.kept if step[0] == "queued"]
    assert [step[2] for step in queued] == [3, 2]


def test_a_conversation_quiet_long_enough_is_let_go_of():
    """A conversation idle past its while is let go of: a follow-up months later is read on its
    own, without the context of turns that have gone stale."""
    from kwiki.channels.hub import Conversations

    class Ticking:
        def __init__(self): self.now = 0.0
        def __call__(self): return self.now

    clock = Ticking()
    talks = Conversations(idle=12 * 3600, clock=clock)
    talks.remember(("oc_1", "ou_alice"), ("feishu", "t1", "a1"), "q", "a", 5)
    assert talks.history(("oc_1", "ou_alice"), 5, 20_000) == [{"question": "q", "answer": "a"}]
    clock.now += 13 * 3600
    assert talks.history(("oc_1", "ou_alice"), 5, 20_000) == []
    # another installation's quiet does not take this one's context with it
    talks.remember(("oc_2", "ou_bob"), ("feishu", "t2", "a2"), "q2", "a2", 5)
    talks.forget(("feishu", "t1", "a1"))
    assert talks.history(("oc_2", "ou_bob"), 5, 20_000) == [{"question": "q2", "answer": "a2"}]
    talks.forget(("feishu", "t2", "a2"))
    assert talks.history(("oc_2", "ou_bob"), 5, 20_000) == []


# --- the manager ------------------------------------------------------------------------------------

from kwiki.channels import ChannelManager


class Wired(FakeAdapter):
    """A fake adapter whose status answers as the test needs, and whose questions land on the hub
    as the manager wires them."""

    def __init__(self):
        super().__init__()
        self.standing = AdapterStatus("fake", enabled=True, installed=True, state="connected")
        self.received = []

    def status(self):
        return self.standing

    def start(self, config, on_question, generation):
        super().start(config, on_question, generation)
        self.on_question = on_question

    async def send_pending(self, question, message):
        self.received.append(question)
        return await super().send_pending(question, message)


@pytest.mark.asyncio
async def test_a_channel_is_started_stopped_and_reloaded_as_its_configuration_says():
    hub = ConversationHub(Scripted())
    adapter, other = Wired(), FakeAdapter()
    manager = ChannelManager(hub, {"fake": adapter, "plain": other})
    assert manager.channels() == ["fake", "plain"]

    started = manager.apply("fake", {"enabled": True, "app_id": "cli_x", "app_secret": "s"})
    assert (started.enabled, started.state) == (True, "connected")  # only the connection says connected
    assert adapter.kept[0][:2] == ("start", {"enabled": True, "app_id": "cli_x", "app_secret": "s"})
    assert adapter.kept[0][2] == 1  # the first generation

    # Saving the same configuration again leaves the connection alone, as the bot always has.
    kept = len(adapter.kept)
    manager.apply("fake", {"enabled": True, "app_id": "cli_x", "app_secret": "s"})
    assert len(adapter.kept) == kept
    # A changed one is a reload, onto a new generation: what belonged to the old connection can
    # be told apart from the new one's.
    manager.apply("fake", {"enabled": True, "app_id": "cli_x", "app_secret": "s2"})
    assert adapter.kept[-1] == ("reload", {"enabled": True, "app_id": "cli_x", "app_secret": "s2"}, 2)

    stopped = manager.apply("fake", {"enabled": False})
    assert (stopped.enabled, stopped.state) == (False, "disabled")
    assert ("stop",) in adapter.kept
    assert manager.status_of("fake").state == "disabled"


@pytest.mark.asyncio
async def test_a_channel_without_its_sdk_says_so_and_stays_disabled():
    class Bare(FakeAdapter):
        def is_available(self):
            return False

    hub = ConversationHub(Scripted())
    manager = ChannelManager(hub, {"bare": Bare()})
    off = manager.status_of("bare")
    assert (off.enabled, off.installed, off.state) == (False, False, "missing_dependency")


@pytest.mark.asyncio
async def test_changed_credentials_cancel_the_old_connection_s_work():
    """A reload onto the same credentials lets the old connection's answers go on; onto changed
    ones, the old tasks are cancelled and their conversations let go of, so nothing of the old
    trust delivers onto the new connection's targets."""
    scripted = Scripted()
    hub = ConversationHub(scripted)
    adapter = Wired()
    manager = ChannelManager(hub, {"fake": adapter})

    manager.apply("fake", {"enabled": True, "app_id": "cli_x", "app_secret": "s", "reply_scope": "p2p"})
    scripted.script("读超时是多少？", ["hold", {"type": "answer", "status": "ok", "text": "done"}])
    adapter.on_question(arrives("e_1"))
    await asyncio.sleep(0.05)  # the question is in flight on the old connection

    cancelled = []
    original = hub.cancel_channel
    hub.cancel_channel = lambda channel: (cancelled.append(channel), original(channel))
    manager.apply("fake", {"enabled": True, "app_id": "cli_y", "app_secret": "s", "reply_scope": "p2p"})
    assert cancelled == ["fake"]  # the credentials changed: the old work is not the new one's
    hub.cancel_channel = original
    manager.apply("fake", {"enabled": True, "app_id": "cli_y", "app_secret": "s2", "reply_scope": "p2p"})
    hub.cancel_channel = lambda channel: (cancelled.append(channel), original(channel))
    manager.apply("fake", {"enabled": True, "app_id": "cli_y", "app_secret": "s2", "reply_scope": "dm_and_mention"})
    assert cancelled == ["fake", "fake"]  # the receiving scope changed too
    hub.cancel_channel = original


@pytest.mark.asyncio
async def test_a_reconnect_is_carried_out_once_and_only_for_a_running_channel():
    hub = ConversationHub(Scripted())
    adapter = Wired()
    manager = ChannelManager(hub, {"fake": adapter})
    assert manager.reconnect("fake") == "disabled"  # nothing running: nothing to reconnect

    manager.apply("fake", {"enabled": True})
    assert manager.reconnect("fake") == "started"
    assert manager.reconnect("fake") == "merged"  # asked again before it was done: one reconnect
    await asyncio.sleep(0.1)
    assert ("reload", {"enabled": True}, 2) in adapter.kept  # the second generation, same config
    assert manager.reconnect("fake") == "started"  # done, and ready to be asked again


@pytest.mark.asyncio
async def test_an_adapters_question_is_answered_on_the_services_loop():
    """What an adapter hands over reaches the hub as the manager wired it, whatever thread the
    adapter called from."""
    scripted = Scripted()
    hub = ConversationHub(scripted)
    adapter = Wired()
    manager = ChannelManager(hub, {"fake": adapter})
    manager.apply("fake", {"enabled": True})

    def from_the_platforms_thread():
        adapter.on_question(arrives("e_1"))

    await asyncio.to_thread(from_the_platforms_thread)  # the adapter's own thread, as a real one
    await asyncio.sleep(0.1)
    assert [q for q, _ in scripted.asked] == ["读超时是多少？"]
    assert [step[:2] for step in adapter.kept if step[0] in ("send", "answer")] == [
        ("send", "om_e_1"), ("answer", "om_e_1")]


# --- the feishu channel -----------------------------------------------------------------------------

from types import SimpleNamespace

import kwiki.bot as bots
from kwiki.channels import adapter_for
from kwiki.channels.feishu import BUSY, FeishuAdapter, incoming_of


def lark_event(text="读超时是多少？", chat="oc_1", asker="ou_alice", message="om_1", event_id="e_1",
               tenant="2ca1", app="cli_x"):
    """A message-receive event as the SDK hands it to the handler."""
    said = SimpleNamespace(event=SimpleNamespace(
        message=SimpleNamespace(chat_id=chat, chat_type="p2p", message_type="text", message_id=message,
                                content=json.dumps({"text": text})),
        sender=SimpleNamespace(sender_type="user", sender_id=SimpleNamespace(open_id=asker))))
    if event_id or tenant or app:
        said.header = SimpleNamespace(event_id=event_id, tenant_key=tenant, app_id=app)
    return said


def test_an_event_becomes_a_question_with_its_own_isolation_keys():
    question = incoming_of(lark_event(), {"app_id": "cli_x"})
    assert (question.channel, question.tenant_id, question.installation_id) == ("feishu", "2ca1", "cli_x")
    assert (question.chat_id, question.chat_type, question.user_id) == ("oc_1", "dm", "ou_alice")
    assert (question.event_id, question.message_id, question.question) == ("e_1", "om_1", "读超时是多少？")
    # the older interface: no event id of its own, deduplicated by the message it carried
    older = incoming_of(lark_event(event_id="", tenant="", app=""), {"app_id": "cli_y"})
    assert older.event_id == "om_1"  # the message stands in for the event
    assert (older.tenant_id, older.installation_id) == ("feishu", "cli_y")  # stable stand-ins, never empty
    assert incoming_of(lark_event(text="  "), {}) is None  # nothing in it to answer


class Plugged:
    """The Feishu connection stood in for: the cards sent and rewritten, keyed as Feishu keys them,
    and the events it hands over. Built in the shape the bot's own connection has, so the channel
    reaches it the same way the bot does."""

    made = []

    def __init__(self, app_id, app_secret):
        self.app_id, self.app_secret = app_id, app_secret
        self.sent, self.rewrites, self.stopped = [], [], False
        self.receive = None
        self.standing = {"state": "connected", "detail": ""}
        Plugged.made.append(self)

    def start(self, receive):
        self.receive = receive

    def stop(self):
        self.stopped = True

    def state(self):
        return dict(self.standing)

    async def send(self, cards, to, key=""):
        self.sent.append((cards, to, key))
        return f"om_{len(self.sent)}"

    async def rewrite(self, message, cards):
        self.rewrites.append((message, cards))

    def delivers(self, event):
        self.receive(event)


@pytest.fixture
def plugged(monkeypatch):
    monkeypatch.setattr(bots, "LongConnection", Plugged)
    Plugged.made.clear()
    yield
    Plugged.made.clear()


ANSWERED = {
    "type": "answer", "status": "ok",
    "text": "公司口径 2.24 亿美元 [source: doc-a]，详见 [[entities/acme]]。",
    "sources": [{"doc_slug": "doc-a", "title": "公司口径文档", "url": "https://docs.example.com/a"}],
    "pages": ["entities/acme.md"],
    "conflicts": [{"topic": "营收口径", "paths": ["entities/acme.md"], "sources": [
        {"doc_slug": "doc-a", "title": "公司口径文档"}, {"doc_slug": "doc-b", "title": "分析师纪要"}],
        "status": "open"}],
    "decisions": [{"topic": "营收口径", "paths": ["entities/acme.md"], "status": "resolved",
                   "decision": {"conclusion": "采用公司口径", "reason": "评审记录"}}],
    "usage": {"seconds": 4.0},
}


@pytest.mark.asyncio
async def test_the_feishu_channel_answers_through_the_hub_as_the_bot_always_has(plugged):
    """A question arriving on the connection is answered with one card, rewritten as the answer
    goes on — and the card now says too what conflicts and what settled decisions the answer
    stands among, and that its page links open the wiki as it now stands."""
    scripted = Scripted()
    scripted.script("读超时是多少？", [ANSWERED])
    hub = ConversationHub(scripted)
    manager = ChannelManager(hub, {"feishu": FeishuAdapter()})
    manager.apply("feishu", {"enabled": True, "app_id": "cli_x", "app_secret": "s",
                             "public_url": "https://kb.example.com"})
    connection, = Plugged.made
    connection.delivers(lark_event())

    async def settle():
        while not connection.rewrites:
            await asyncio.sleep(0.01)

    await asyncio.wait_for(settle(), 5)
    (cards, to, key), = connection.sent
    assert (to, key) == ("ou_alice", "om_1")  # to the asker, keyed by the message it answers
    assert cards["header"]["template"] == "blue"  # looking
    message, answer_card = connection.rewrites[-1]
    assert answer_card["header"]["template"] == "green" and answer_card["header"]["title"]["content"] == "读超时是多少？"
    said = [part["content"] for part in answer_card["body"]["elements"] if part.get("tag") == "markdown"]
    assert "**出处**" in said[1] and "[1] [公司口径文档](https://docs.example.com/a)" in said[1]
    assert "**提到的页面**（查看当前版本）" in said[2] and "acme" in said[2]
    assert any("未决冲突" in part and "公司口径文档 与 分析师纪要" in part for part in said)
    assert any("已裁决" in part and "采用公司口径" in part for part in said)


@pytest.mark.asyncio
async def test_a_busy_question_gets_one_card_and_no_answer(plugged):
    scripted = Scripted()
    hub = ConversationHub(scripted, queue_limit=0)
    manager = ChannelManager(hub, {"feishu": FeishuAdapter()})
    manager.apply("feishu", {"enabled": True, "app_id": "cli_x", "app_secret": "s"})
    connection, = Plugged.made
    connection.delivers(lark_event())
    await asyncio.sleep(0.1)
    (cards, to, key), = connection.sent
    assert cards["body"]["elements"][0]["content"] == BUSY
    assert scripted.asked == [] and connection.rewrites == []


def test_the_feishu_channel_says_how_the_connection_is(plugged):
    adapter = FeishuAdapter()
    off = adapter.status()
    assert (off.enabled, off.state) == (False, "disabled")
    adapter.start({"enabled": True, "app_id": "cli_x", "app_secret": "s"}, lambda q: None, 1)
    assert adapter.status().state == "connected"
    connection, = Plugged.made
    connection.standing = {"state": "refused", "detail": "app disabled"}
    standing = adapter.status()
    assert (standing.state, standing.detail) == ("error", "app disabled")
    adapter.stop()
    assert connection.stopped


@pytest.mark.asyncio
async def test_the_feishu_connection_is_stopped_and_started_as_the_configuration_says(plugged):
    scripted = Scripted()
    hub = ConversationHub(scripted)
    manager = ChannelManager(hub, {"feishu": FeishuAdapter()})
    manager.apply("feishu", {"enabled": True, "app_id": "cli_x", "app_secret": "s"})
    first, = Plugged.made
    manager.apply("feishu", {"enabled": False})
    assert first.stopped and Plugged.made == [first]
    manager.apply("feishu", {"enabled": True, "app_id": "cli_x", "app_secret": "s"})
    assert len(Plugged.made) == 2  # a new connection, as the old one was put away


def test_the_adapter_the_registry_names_is_the_feishu_one():
    assert adapter_for("feishu") is FeishuAdapter


# --- what each channel is to do, as the configuration stands -----------------------------------------

from kwiki.channels.settings import feishu, of, referenced, resolved, slack


class Standing:
    """A configuration, as the channels read one."""
    def __init__(self, feishu_bot=False, channels=None, sync=None, public_url=""):
        self.feishu_bot, self.channels = feishu_bot, channels or {}
        self.sync, self.public_url = sync or {}, public_url


def test_a_reference_is_resolved_only_when_it_is_a_complete_one():
    env = {"FEISHU_APP_ID": "cli_x"}
    assert resolved("${FEISHU_APP_ID}", env) == "cli_x"
    assert resolved("${NOT_SET}", env) == ""
    assert resolved("cli_plain", env) == "cli_plain"
    assert resolved("prefix-${FEISHU_APP_ID}", env) == "prefix-${FEISHU_APP_ID}"  # not a complete one
    assert referenced("${FEISHU_APP_ID}") == "FEISHU_APP_ID" and referenced("cli_x") == ""


def test_the_feishu_switch_comes_in_its_order_and_a_new_false_never_falls_back():
    # the environment above all, then the channel's own, then the old scalar — and a new false
    # holds even against an old true
    with_sync = dict(sync={"feishu": {"app_id": "cli_s", "app_secret": "sec_s"}})
    assert feishu(Standing(feishu_bot=True, **with_sync))["enabled"] is True  # the old switch still works
    assert feishu(Standing(channels={"feishu": {"enabled": False}}), {"KW_FEISHU_BOT": "true"})["enabled"] is False
    assert feishu(Standing(feishu_bot=True, channels={"feishu": {"enabled": False}}))["enabled"] is False
    assert feishu(Standing(feishu_bot=False, channels={"feishu": {"enabled": True}},
                           sync={"feishu": {"app_id": "cli_s", "app_secret": "sec_s"}}),
                  {})["enabled"] is True
    # off by default, and the environment can turn it off as well as on
    assert feishu(Standing(), {})["enabled"] is False
    assert feishu(Standing(feishu_bot=True), {"KW_FEISHU_BOT": "false"})["enabled"] is False


def test_feishu_credentials_are_its_own_pair_or_the_sync_pair_never_half_of_either():
    own = feishu(Standing(channels={"feishu": {"app_id": "cli_m", "app_secret": "sec_m"},
                                    "enabled": True},
                          sync={"feishu": {"app_id": "cli_s", "app_secret": "sec_s"}}), {})
    assert (own["app_id"], own["app_secret"]) == ("cli_m", "sec_m")  # its own, as a pair

    reused = feishu(Standing(channels={"feishu": {"enabled": True}},
                              sync={"feishu": {"app_id": "cli_s", "app_secret": "sec_s"}}), {})
    assert (reused["app_id"], reused["app_secret"]) == ("cli_s", "sec_s")  # the sync pair, as sync reads it

    mixed = feishu(Standing(channels={"feishu": {"enabled": True, "app_id": "cli_m"}}), {})
    assert mixed["enabled"] is False and "成对" in mixed["problem"]

    half_sync = feishu(Standing(channels={"feishu": {"enabled": True}},
                                 sync={"feishu": {"app_id": "cli_s", "app_secret": ""}}), {})
    assert half_sync["enabled"] is False and "成对" in half_sync["problem"]


def test_an_enabled_feishu_channel_names_the_variable_it_cannot_read():
    env = {}  # nothing set
    given = feishu(Standing(channels={"feishu": {"enabled": True, "app_id": "${FEISHU_APP_ID}",
                                                "app_secret": "${FEISHU_APP_SECRET}"}}), env)
    assert given["enabled"] is False
    assert given["problem"] == "环境变量 FEISHU_APP_ID、FEISHU_APP_SECRET 未设置"
    assert given["app_id"] == ""  # the placeholder itself is never handed on

    enabled = feishu(Standing(channels={"feishu": {"enabled": True, "app_id": "${FEISHU_APP_ID}",
                                                   "app_secret": "${FEISHU_APP_SECRET}"}}),
                     {"FEISHU_APP_ID": "cli_e", "FEISHU_APP_SECRET": "sec_e"})
    assert enabled["enabled"] is True and (enabled["app_id"], enabled["app_secret"]) == ("cli_e", "sec_e")


def test_slack_names_its_tokens_and_its_bounds():
    base = slack(Standing(channels={"slack": {"enabled": True, "bot_token": "xoxb-1", "app_token": "xapp-1",
                                              "allowed_workspaces": ["T1"]}}), {})
    assert base["enabled"] is True and base["reply_scope"] == "dm"
    assert base["allowed_workspaces"] == ["T1"] and base["allowed_channels"] == []

    nothing = slack(Standing(channels={"slack": {"enabled": True}}), {})
    assert nothing["enabled"] is False and "没有配置" in nothing["problem"]

    one = slack(Standing(channels={"slack": {"enabled": True, "bot_token": "xoxb-1"}}), {})
    assert one["enabled"] is False and "成对" in one["problem"]

    no_workspaces = slack(Standing(channels={"slack": {"enabled": True, "bot_token": "xoxb-1",
                                                       "app_token": "xapp-1"}}), {})
    assert no_workspaces["enabled"] is False and "工作区不能为空" in no_workspaces["problem"]

    mentions = slack(Standing(channels={"slack": {"enabled": True, "bot_token": "xoxb-1",
                                                  "app_token": "xapp-1", "allowed_workspaces": ["T1"],
                                                  "reply_scope": "dm_and_mention"}}), {})
    assert mentions["enabled"] is False and "频道列表" in mentions["problem"]

    unset = slack(Standing(channels={"slack": {"enabled": True, "bot_token": "${SLACK_BOT_TOKEN}",
                                               "app_token": "${SLACK_APP_TOKEN}",
                                               "allowed_workspaces": ["T1"]}}), {})
    assert unset["enabled"] is False
    assert unset["problem"] == "环境变量 SLACK_BOT_TOKEN、SLACK_APP_TOKEN 未设置"


def test_the_settings_of_a_channel_no_one_knows_are_nothing():
    assert of("teams", Standing()) == {}
    assert of("feishu", Standing(feishu_bot=True,
                                 sync={"feishu": {"app_id": "cli_s", "app_secret": "sec_s"}}), {})["enabled"] is True


# --- the slack channel ------------------------------------------------------------------------------

from kwiki.channels.slack import SlackAdapter, incoming_of as slack_incoming

SLACK_ON = {"enabled": True, "bot_token": "xoxb-1", "app_token": "xapp-1", "reply_scope": "dm",
            "allowed_workspaces": [], "allowed_channels": []}


def envelope(kind="message", text="what is Acme?", channel="D1", user="U1", ts="1000.01", thread=None,
             event_id="e_1", team="T1", app="A1", subtype=None, bot=None, channel_type="im"):
    """An event as Socket Mode hands it over, in its envelope: the event's own ids, the team and
    the app it is for, and the message it carries."""
    event = {"channel": channel, "user": user, "ts": ts, "text": text, "channel_type": channel_type}
    if thread:
        event["thread_ts"] = thread
    if subtype:
        event["subtype"] = subtype
    if bot:
        event["bot_id"] = bot
    return {"type": kind, "event_id": event_id, "team_id": team, "api_app_id": app, "event": event}


def test_a_slack_dm_becomes_a_question_with_its_own_isolation_keys():
    question = slack_incoming(envelope(), SLACK_ON)
    assert (question.channel, question.tenant_id, question.installation_id) == ("slack", "T1", "A1")
    assert (question.chat_id, question.chat_type, question.user_id) == ("D1", "dm", "U1")
    assert (question.event_id, question.message_id) == ("e_1", "1000.01")
    assert question.conversation == ("D1", "U1")  # a person's private chat
    assert question.question == "what is Acme?"
    # a direct message of a thread of its own is still the private chat's conversation
    threaded = slack_incoming(envelope(thread="999.00"), SLACK_ON)
    assert threaded.conversation == ("D1", "U1")


def test_nothing_else_a_slack_event_carries_is_a_question():
    assert slack_incoming(envelope(subtype="message_changed"), SLACK_ON) is None  # an edit
    assert slack_incoming(envelope(bot="B1"), SLACK_ON) is None  # the bot's own message
    assert slack_incoming(envelope(text="   "), SLACK_ON) is None
    assert slack_incoming({"type": "pong", "event": {}}, SLACK_ON) is None
    assert slack_incoming(envelope(channel_type="public"), SLACK_ON) is None  # a channel, not a dm


def test_a_channel_mention_is_a_question_only_where_it_is_allowed():
    on = {**SLACK_ON, "reply_scope": "dm_and_mention", "allowed_workspaces": ["T1"],
          "allowed_channels": ["C1"]}
    mentioned = slack_incoming(envelope(kind="app_mention", text="<@U0> what is Acme?", channel="C1",
                                        channel_type="channel", ts="2000.01"), on)
    assert (mentioned.chat_type, mentioned.chat_id) == ("channel", "C1")
    assert mentioned.question == "what is Acme?"  # the bot's own name is not the question
    assert mentioned.conversation == ("C1", "2000.01")  # a top-level mention is its own thread's root
    in_thread = slack_incoming(envelope(kind="app_mention", text="<@U0> and its EBITDA?", channel="C1",
                                        channel_type="channel", ts="2001.01", thread="2000.01"), on)
    assert in_thread.conversation == ("C1", "2000.01")  # two questions of one thread, one context

    # nowhere the configuration has not allowed
    assert slack_incoming(envelope(kind="app_mention", channel="C1", channel_type="channel"),
                          {**on, "reply_scope": "dm"}) is None  # channels closed
    assert slack_incoming(envelope(kind="app_mention", channel="C2", channel_type="channel"),
                          on) is None  # a channel not named
    assert slack_incoming(envelope(kind="app_mention", channel="C1", channel_type="channel", team="T2"),
                          on) is None  # a workspace not named


class SlackPlugged(SlackAdapter):
    """The Slack channel with its platform stood in for: what was posted and updated, keyed by the
    platform's own ts, and the events handed over — the SDK's own socket never opened."""

    def __init__(self):
        super().__init__()
        self.posted, self.updated, self.handed = [], [], []

    def is_available(self):
        return True  # the SDK stood in for: the platform is here, whatever is installed

    def _platform(self, config):
        return None  # no bolt app: the events come from the test, the posts stay here

    async def _serve(self):
        return  # no socket: nothing to serve

    def take(self, body):
        self.handed.append(body)
        super().take(body)

    async def _post(self, question, blocks):
        self.posted.append((question.chat_id, question.thread_id, blocks))
        return f"{len(self.posted)}000.00"

    async def _update(self, handle, blocks):
        self.updated.append((handle.chat_id, handle.message_id, blocks))


@pytest.mark.asyncio
async def test_a_dm_question_is_answered_on_the_service_its_thread_untouched():
    scripted = Scripted()
    scripted.script("what is Acme?", [{"type": "answer", "status": "ok", "text": "3 秒。",
                                       "sources": [], "pages": [], "usage": {}}])
    hub = ConversationHub(scripted)
    adapter = SlackPlugged()
    manager = ChannelManager(hub, {"slack": adapter})
    manager.apply("slack", SLACK_ON)

    adapter.take(envelope())
    for _ in range(200):
        if adapter.updated:
            break
        await asyncio.sleep(0.05)
    (chat, thread, blocks), = adapter.posted  # posted once, in the dm, no thread to answer in
    assert (chat, thread) == ("D1", "")
    assert blocks[0]["text"]["text"] == "正在查…"
    (chat, ts, blocks), = adapter.updated
    assert (chat, ts) == ("D1", "1000.00")
    assert blocks[0]["text"]["text"] == "3 秒。"


@pytest.mark.asyncio
async def test_a_channel_mention_is_answered_in_its_own_thread():
    """Two questions of one channel, each in the thread it was asked in: the answers never cross
    threads, and the context of a thread is the thread's alone."""
    scripted = Scripted()
    scripted.script("first", [{"type": "answer", "status": "ok", "text": "one", "sources": [], "usage": {}}])
    scripted.script("second", [{"type": "answer", "status": "ok", "text": "two", "sources": [], "usage": {}}])
    hub = ConversationHub(scripted, authorize=lambda question: True)  # the threads are the test, not the scope
    adapter = SlackPlugged()
    manager = ChannelManager(hub, {"slack": adapter})
    manager.apply("slack", {**SLACK_ON, "reply_scope": "dm_and_mention",
                            "allowed_workspaces": ["T1"], "allowed_channels": ["C1"]})

    adapter.take(envelope(kind="app_mention", text="<@U0> first", channel="C1", channel_type="channel",
                          ts="2000.01", event_id="e_1"))
    adapter.take(envelope(kind="app_mention", text="<@U0> second", channel="C1", channel_type="channel",
                          ts="2001.01", thread="2000.05", event_id="e_2"))
    for _ in range(200):
        if len(adapter.updated) == 2:
            break
        await asyncio.sleep(0.05)
    threads = [thread for chat, thread, blocks in adapter.posted]
    assert threads == ["2000.01", "2000.05"]  # each answer in the thread it was asked in
    _, history = scripted.asked[-1]
    assert history == []  # the second thread was not the first's context


@pytest.mark.asyncio
async def test_an_event_slack_sends_again_costs_one_answer():
    """Slack sends an event again when it is not sure it was taken: the question is answered once,
    and the card posted once — the resend of the envelope changes nothing."""
    scripted = Scripted()
    hub = ConversationHub(scripted)
    adapter = SlackPlugged()
    manager = ChannelManager(hub, {"slack": adapter})
    manager.apply("slack", SLACK_ON)
    adapter.take(envelope())
    await asyncio.sleep(0.05)  # taken in
    adapter.take(envelope())  # the resend
    for _ in range(200):
        if adapter.updated:
            break
        await asyncio.sleep(0.05)
    assert len(scripted.asked) == 1 and len(adapter.posted) == 1


@pytest.mark.asyncio
async def test_two_workspaces_of_the_same_names_are_strangers():
    """The same channel name in two workspaces is two channels: one installation's question is
    never another's, and their answers never cross."""
    scripted = Scripted()
    scripted.script("what is Acme?", [{"type": "answer", "status": "ok", "text": "ok", "sources": [],
                                       "usage": {}}])
    hub = ConversationHub(scripted)
    adapter = SlackPlugged()
    manager = ChannelManager(hub, {"slack": adapter})
    manager.apply("slack", SLACK_ON)
    adapter.take(envelope(team="T1", event_id="e_1"))
    adapter.take(envelope(team="T2", event_id="e_1"))  # the same event id, another workspace
    for _ in range(200):
        if len(adapter.updated) == 2:
            break
        await asyncio.sleep(0.05)
    assert len(scripted.asked) == 2 and len(adapter.posted) == 2  # each answered, each posted


@pytest.mark.asyncio
async def test_a_send_slack_would_not_take_ends_the_question():
    """A placeholder the platform would not take — a token revoked, a channel the bot left —
    ends the question: the model is never started on the strength of a send that did not land."""
    scripted = Scripted()

    class Refusing(SlackPlugged):
        async def _post(self, question, blocks):
            raise DeliveryError("the bot was removed from the chat", permanent=True)

    adapter = Refusing()
    hub = ConversationHub(scripted)
    manager = ChannelManager(hub, {"slack": adapter})
    manager.apply("slack", SLACK_ON)
    adapter.take(envelope())
    await asyncio.sleep(0.1)
    assert scripted.asked == []  # never asked: no card, no answer
    assert adapter.updated == []


@pytest.mark.asyncio
async def test_the_slack_channel_is_reconnected_as_it_is_configured():
    """A reconnect stops the old connection's work and starts again on the same configuration —
    what the old one had in flight is cancelled with it, not delivered onto the new one."""
    scripted = Scripted()
    scripted.script("what is Acme?", ["hold", {"type": "answer", "status": "ok", "text": "ok",
                                               "sources": [], "usage": {}}])
    adapter = SlackPlugged()
    stopped = []
    stopped_apply = SlackAdapter.stop

    hub = ConversationHub(scripted)
    manager = ChannelManager(hub, {"slack": adapter})
    manager.apply("slack", SLACK_ON)
    adapter.take(envelope())
    await asyncio.sleep(0.05)  # the question is in flight
    assert manager.reconnect("slack") == "started"
    await asyncio.sleep(0.1)
    assert len(scripted.asked) == 1 and adapter.updated == []  # cancelled, nothing delivered
    assert scripted.asked[0][0] == "what is Acme?"  # and never re-asked


def test_the_slack_answer_blocks_say_what_the_answer_stands_among():
    adapter = SlackAdapter()
    adapter._public_url = "https://kb.example.com"
    blocks = adapter._answer_blocks({
        "text": "公司口径 2.24 亿。", "sources": [{"doc_slug": "doc-a", "title": "公司口径文档",
                                                 "url": "https://docs.example.com/a"}],
        "pages": ["entities/acme.md"],
        "conflicts": [{"topic": "营收口径", "paths": ["entities/acme.md"], "sources": []}],
        "decisions": [{"topic": "营收口径", "paths": ["entities/acme.md"],
                       "decision": {"conclusion": "采用公司口径"}}],
    })
    said = [block for block in blocks if block["type"] == "section"]
    context = [block for block in blocks if block["type"] == "context"]
    assert said[0]["text"]["text"] == "公司口径 2.24 亿。"
    assert "[1] <https://docs.example.com/a|公司口径文档>" in context[0]["elements"][0]["text"]
    assert "<https://kb.example.com/#/wiki/entities/acme.md|acme>" in context[1]["elements"][0]["text"]
    assert "查看当前版本" in context[1]["elements"][0]["text"]
    assert "未决冲突" in context[2]["elements"][0]["text"] and "营收口径" in context[2]["elements"][0]["text"]
    assert "已裁决" in context[3]["elements"][0]["text"] and "采用公司口径" in context[3]["elements"][0]["text"]
