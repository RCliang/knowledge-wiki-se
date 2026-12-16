"""The example adapter, proven: it passes the shared protocol through the real hub, without
touching the answering service or anything else of the product. Copy `examples/echo_adapter.py`,
keep this test green with your platform's own events in `take`, and your adapter is a channel."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

from echo_adapter import EchoAdapter, Refusing  # noqa: E402

from kwiki.channels import Adapter, ChannelManager, ConversationHub  # noqa: E402


class Scripted:
    """The answer service, stood in for: the events of one answer, as the hub reads them."""

    def __init__(self):
        self.asked = []

    async def __call__(self, question, history, request=None):
        self.asked.append((question, [dict(turn) for turn in history]))
        yield {"type": "answer", "status": "ok", "text": f"answer to {question}"}


def event(text="a question", event_id="e_1", **fields):
    body = {"team": "T1", "app": "A1", "channel": "C1", "user": "U1", "event_id": event_id,
            "message_id": f"om_{event_id}", "text": text}
    body.update(fields)
    return body


@pytest.mark.asyncio
async def test_the_example_adapter_passes_the_protocol_end_to_end():
    """A question taken in, answered once, delivered once — on the real hub, with the answering
    service stood in for and nothing else replaced."""
    assert isinstance(EchoAdapter(), Adapter)  # the protocol, kept whole

    scripted = Scripted()
    adapter = EchoAdapter()
    hub = ConversationHub(scripted)
    manager = ChannelManager(hub, {"echo": adapter})
    manager.apply("echo", {"enabled": True})

    adapter.take(event())
    await asyncio.sleep(0.2)
    assert [q for q, _ in scripted.asked] == ["a question"]
    assert [said for _, said in adapter.posted] == [
        "正在查…", "问题收到了：a question（回声渠道没有模型，只是把问题送回去。）"]
    # a platform's resend of the event costs nothing
    adapter.take(event())
    await asyncio.sleep(0.1)
    assert len(scripted.asked) == 1 and len(adapter.posted) == 2

    # a follow-up is read with what came before — the hub's conversation, not the adapter's
    adapter.take(event("a follow-up", event_id="e_2"))
    await asyncio.sleep(0.2)
    _, history = scripted.asked[-1]
    assert history == [{"question": "a question", "answer": f"answer to a question"}]


@pytest.mark.asyncio
async def test_the_example_adapter_stands_down_and_refuses():
    """Stopping takes no more questions; a platform that would take no message ends the question
    without a model run."""
    scripted = Scripted()
    adapter = Refusing()
    hub = ConversationHub(scripted)
    manager = ChannelManager(hub, {"echo": adapter})
    manager.apply("echo", {"enabled": True})
    adapter.take(event())
    await asyncio.sleep(0.1)
    assert scripted.asked == [] and adapter.posted == []  # no card, no answer

    plain = EchoAdapter()
    manager.apply("echo", {"enabled": False})
    plain.stop()
    assert plain.status().state == "disabled"
    plain.take(event())  # nothing answers: the channel stands down
    assert plain.posted == []
