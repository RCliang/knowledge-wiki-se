"""The channels a question can arrive by: the shared protocol an adapter keeps, the hub that keeps
questions in order and answers going out once, the manager that starts and stops connections, and
the adapters themselves. Platforms are stood in for; the protocol is what is under test here."""
import json
import subprocess
import sys
from pathlib import Path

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
    named in advance. It stands for Feishu, Slack or a community adapter equally well."""

    name = "fake"

    def __init__(self, answering=None):
        self.kept, self.answering = [], answering or {}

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
        if message.state in self.answering:
            raise DeliveryError(self.answering[message.state])
        return DeliveryHandle(question.channel, question.tenant_id, question.installation_id,
                              question.chat_id, f"om_{question.message_id}", generation=0)

    async def update_queued(self, handle, message):
        self.kept.append(("queued", handle.message_id, message.ahead))

    async def update_answer(self, handle, answer):
        self.kept.append(("answer", handle.message_id))

    async def update_error(self, handle, reason):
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
