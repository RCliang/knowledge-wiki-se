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
