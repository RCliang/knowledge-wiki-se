"""The wiring: what the build does — a publication, a failure, a rollback — becomes what the
targets are told, exactly once each, and a telling that would not be made never changes what the
build was. The queue is the checkpoint: what stands in it is what the worker would send."""
import asyncio
import json

import httpx
import pytest

from kwiki.server import create_app

from test_pipeline_e2e import ScriptedLLM
from test_notify_events import FULL, hook_of
from test_question_answering import service


class Down(ScriptedLLM):
    """A model that cannot build: the run fails, and nothing is published."""

    async def _create(self, messages, tools=None, **kwargs):
        raise RuntimeError("the model endpoint is unreachable")


QUARREL = ("\n- CONFLICT: prd 要求 {} 分钟；design 配置 order.close_timeout_sec=900"
           "（15 分钟）。[source: doc-a] [source: doc-b]\n")


class Quarrelled(ScriptedLLM):
    """A model whose pages carry the quarrel the test hands it: `line` set, every page written
    carries it — a conflict the audit reads, with evidence the test moves by setting another.
    The setting stays put, so the issue keeps its identity while its evidence moves."""

    def __init__(self):
        super().__init__()
        self.line = ""

    async def _create(self, messages, tools=None, **kwargs):
        reply = await super()._create(messages, tools, **kwargs)
        if self.line and "文档提取 Agent" in messages[0]["content"]:
            for call in reply.choices[0].message.tool_calls:
                if call.function.name == "write_file":
                    args = json.loads(call.function.arguments)
                    args["content"] += self.line
                    call.function.arguments = json.dumps(args, ensure_ascii=False)
        return reply


NOTIFIED = {"enabled": True, "targets": [
    {"id": "owner", "type": "feishu", "recipient_env": "OWNER_OPEN_ID",
     "events": ["conflict.added", "decision.stale", "build.failed"], "detail": "detailed"},
    {"id": "ops", "type": "webhook", "url_env": "OPS_URL", "secret_env": "OPS_SECRET",
     "events": ["build.failed"]},
]}


@pytest.fixture
def recipients(monkeypatch):
    monkeypatch.setenv("OWNER_OPEN_ID", "ou_alice")
    monkeypatch.setenv("OPS_URL", "https://ops.example.com/hook")
    monkeypatch.setenv("OPS_SECRET", "signing-secret")


async def build_wiki(api, document=b"design notes"):
    """Uploads one document and builds it to the end."""
    assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", document)})).is_success
    run_id = (await api.post("/api/runs/build", json={"mode": "full"})).json()["run_id"]
    reply = await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 120)
    assert "event: done" in reply.text
    return run_id


@pytest.mark.asyncio
async def test_a_publication_is_told_once_to_whoever_takes_it(tmp_path, recipients):
    model = Quarrelled()
    app = service(tmp_path, model, notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        await build_wiki(api)
        # a first baseline tells nobody anything
        assert app.state.notify_queue.recent() == []

        # a publication that puts a conflict on record tells whoever takes that
        model.line = QUARREL.format(30)
        await build_wiki(api)
        stood = app.state.notify_queue.recent()
        (told,) = [record for record in stood if record.target == "owner"]
        assert told.kind == "publish" and told.status == "pending"
        message = told.message
        assert {"type": "conflict.added", "count": 1} in message["events"]
        assert message["added"][0]["topic"]  # the issue's title, for the card in detail
        # the webhook target takes failures only: it is told nothing here
        assert not [record for record in stood if record.target == "ops"]


@pytest.mark.asyncio
async def test_a_failed_run_is_told_per_attempt_to_whoever_takes_failures(tmp_path, recipients):
    app = service(tmp_path, Down(), notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
        first = (await api.post("/api/runs/build", json={"mode": "full"})).json()["run_id"]
        await asyncio.wait_for(api.get(f"/api/runs/{first}/events"), 120)

        stood = app.state.notify_queue.recent()
        assert {record.target for record in stood} == {"owner", "ops"}  # both take failures
        (told,) = [record for record in stood if record.target == "ops"]
        assert told.kind == "failure" and told.message["attempt"] == 1
        assert "unreachable" in told.message["error"]

        # the run is resumed and fails again: another attempt, another telling of it
        second = (await api.post(f"/api/runs/{first}/resume", json={})).json()
        await asyncio.wait_for(api.get(f"/api/runs/{first}/events"), 120)
        attempts = sorted(record.message["attempt"] for record in app.state.notify_queue.recent()
                          if record.target == "ops")
        assert attempts == [1, 2]  # per attempt, and never twice for one


@pytest.mark.asyncio
async def test_a_rollback_is_told_by_the_same_rules(tmp_path, recipients):
    model = Quarrelled()
    app = service(tmp_path, model, notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        model.line = QUARREL.format(30)
        await build_wiki(api)
        # the conflict is settled by hand, against the evidence of that publication
        info = (await api.get("/api/wiki/conflicts")).json()
        first = {"sha": info["revision"][4:]}  # the publication the conflict was recorded on
        issue = info["issues"][0]
        settled = await api.post(f"/api/wiki/conflicts/{issue['issue_id']}/events", json={
            "revision": info["revision"], "seq": 0, "evidence_hash": issue["evidence_hash"],
            "status": "resolved", "conclusion": "采用30分钟", "reason": "评审"})
        assert settled.status_code == 200

        # a publication that moves the evidence under the decision: told as a review to do
        model.line = QUARREL.format(90)
        await build_wiki(api)
        records = [r for r in app.state.notify_queue.recent() if r.target == "owner"]
        (stale,) = [r for r in records if not r.message.get("rollback")]
        assert {"type": "decision.stale", "count": 1} in stale.message["events"]

        # the rollback resets the terms of the evidence: told by the same rules, named as one
        rolled = await api.post("/api/wiki/rollback", json={"sha": first["sha"]})
        assert rolled.is_success
        (told,) = [r for r in app.state.notify_queue.recent() if r.target == "owner"
                   and r.message["rollback"]]
        assert told.kind == "publish" and told.message["rollback"] is True
        assert told.message["run_id"] == ""  # a rollback stands on no run
        assert told.message["revision"].startswith("git:")
        assert {"type": "decision.stale", "count": 1} in told.message["events"]


@pytest.mark.asyncio
async def test_a_telling_that_would_not_be_made_never_changes_the_build(tmp_path, recipients, monkeypatch):
    app = service(tmp_path, ScriptedLLM(), notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        def broken(cfg, job, before, snap, history, commit):
            raise RuntimeError("the telling could not be made")

        app.state.builds._on_published = broken  # the hook the build itself holds
        run_id = await build_wiki(api)
        job = json.loads((tmp_path / "ws" / "runs" / run_id / "job.json").read_text(encoding="utf-8"))
        assert job["status"] == "completed"  # the build stands, whatever the telling did
        lines = (tmp_path / "ws" / "runs" / run_id / "events.jsonl").read_text(encoding="utf-8")
        assert "notify_failed" in lines  # the failure of the telling is a diagnostic of the run


# --- managing the telling ----------------------------------------------------------------------------

import kwiki.bot as bots
from kwiki import notify
from kwiki.notify import WebhookSender


class Carded:
    """The Feishu connection stood in for, keeping every card it was asked to send — in one
    outbox, whoever's instance the service happens to build."""

    outbox = []

    def __init__(self, app_id, app_secret):
        pass

    async def send(self, cards, to, key=""):
        Carded.outbox.append((to, key, cards))
        return "om_test"


@pytest.mark.asyncio
async def test_the_targets_are_shown_without_their_secrets_and_their_tellings_of_late(tmp_path, recipients):
    app = service(tmp_path, ScriptedLLM(), notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://away") as away:
            assert (await away.get("/api/notifications")).status_code == 401  # a maintainer's alone
        standing = (await api.get("/api/notifications")).json()
        assert standing["enabled"] is True and standing["version"]
        owner, ops = standing["targets"]
        assert (owner["id"], owner["type"], owner["detail"]) == ("owner", "feishu", "detailed")
        assert "ou_alice" not in json.dumps(standing)  # the recipient is not the page's to see
        assert "signing-secret" not in json.dumps(standing) and "ops.example.com" not in json.dumps(standing)
        assert owner["deliveries"] == []  # nothing told yet
        # a telling of late, with its status and its sanitized error
        told = a_message()
        app.state.notify_queue.put([told], "v")
        app.state.notify_queue.retry(told.event_id, "webhook 应答 503", 123.0)
        standing = (await api.get("/api/notifications")).json()
        owner, = [t for t in standing["targets"] if t["id"] == told.target_id]
        (delivery,) = owner["deliveries"]
        assert delivery["status"] == "pending" and delivery["attempts"] == 1
        assert delivery["error"] == "webhook 应答 503"


def a_message():
    from kwiki.notify import Message
    return Message(event_id="pub:told", kind="publish", target_id="owner",
                   events=({"type": "conflict.added", "count": 1},))


@pytest.mark.asyncio
async def test_the_form_chooses_among_the_registered_targets_and_nothing_else(tmp_path, recipients):
    app = service(tmp_path, ScriptedLLM(), notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        standing = (await api.get("/api/notifications")).json()
        version = standing["version"]
        unknown = await api.put("/api/notifications", json={
            "version": version, "targets": [{"id": "stranger", "enabled": True}]})
        assert unknown.status_code == 422 and "未在部署侧登记" in unknown.json()["detail"]
        named = await api.put("/api/notifications", json={
            "version": version, "targets": [{"id": "ops", "events": ["meteor.fell"]}]})
        assert named.status_code == 422 and "meteor.fell" in named.json()["detail"]
        stale = await api.put("/api/notifications", json={
            "version": "an-old-one", "targets": [{"id": "ops", "enabled": False}]})
        assert stale.status_code == 409  # the section moved under the form

        saved = await api.put("/api/notifications", json={
            "version": version,
            "targets": [{"id": "ops", "events": ["build.failed", "decision.stale"],
                         "detail": "detailed", "enabled": False}]})
        assert saved.status_code == 200 and saved.json()["saved"] is True
        raw = (tmp_path / "config.yaml").read_text(encoding="utf-8")
        # the registered list, edited where the form said — ids and credentials as they were
        assert "meteor" not in raw and "OPS_URL" in raw
        from kwiki.config import load_config
        cfg = load_config(tmp_path / "config.yaml")
        ops, = [t for t in cfg.notifications["targets"] if t["id"] == "ops"]
        assert ops["events"] == ["build.failed", "decision.stale"] and ops["detail"] == "detailed"
        assert ops["enabled"] is False and ops["url_env"] == "OPS_URL"
        # and the choice took effect at once
        standing = (await api.get("/api/notifications")).json()
        ops, = [t for t in standing["targets"] if t["id"] == "ops"]
        assert ops["enabled"] is False


@pytest.mark.asyncio
async def test_a_test_telling_is_fictional_marked_and_sent_the_same_way(tmp_path, recipients, monkeypatch):
    Carded.outbox.clear()
    monkeypatch.setattr(bots, "LongConnection", Carded)
    posted = []

    async def hooked(self, target, message, public_url=""):
        posted.append((target.id, message))
        return None

    monkeypatch.setattr(WebhookSender, "send", hooked)
    app = service(tmp_path, ScriptedLLM(), notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        missing = await api.post("/api/notifications/stranger/test")
        assert missing.status_code == 404

        sent = await api.post("/api/notifications/owner/test")
        assert sent.status_code == 200 and sent.json()["sent"] is True
        (to, key, told), = Carded.outbox
        assert to == "ou_alice" and key.startswith("test:")  # a telling of its own, keyed as a test
        # the target takes failures among its events: the sample says it is one, and a fiction
        assert told["header"]["title"]["content"].startswith("【测试】构建未发布")
        assert "虚构" in json.dumps(told, ensure_ascii=False)  # the reason says it is a fiction
        body = [part["content"] for part in told["body"]["elements"] if part.get("tag") == "markdown"]
        assert any("测试样例" in part for part in body)

        sent = await api.post("/api/notifications/ops/test")  # the webhook target, the same way
        assert sent.status_code == 200 and sent.json()["sent"] is True
        (identity, message), = posted
        assert identity == "ops" and message.test is True and message.kind == "failure"
        assert message.error.startswith("测试样例")
        # no knowledge was read and no model asked: the fiction carries its own grounds
        assert message.revision == "" and message.run_id == "test-run"


# --- the acceptance of the whole telling (§6, P1) ------------------------------------------------------

import hashlib
import hmac as signing

from kwiki.notify import WebhookSender as RealSender
from kwiki.notify.webhook import signature_of


def received(secret: bytes, timestamp: str, body: bytes, signature: str) -> bool:
    """A receiver's own check, as the plan describes it: the same digest over the same bytes,
    compared in the way comparisons are done."""
    expected = "sha256=" + signing.new(secret, timestamp.encode() + b"." + body,
                                       hashlib.sha256).hexdigest()
    return signing.compare_digest(expected, signature)


@pytest.mark.asyncio
async def test_one_publication_one_card_carrying_all_of_it(tmp_path, recipients, monkeypatch):
    """The first section's scenario: two conflicts newly on record, one confirmed gone, one
    settled decision gone stale — a target subscribed to both classes gets one card, saying all
    of it, delivered by the worker through the sender, with the answering bot never started."""
    Carded.outbox.clear()
    monkeypatch.setattr(bots, "LongConnection", Carded)
    model = Quarrelled()
    app = service(tmp_path, model, notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        assert app.state.bot.transport is None  # the answering bot never started: telling only

        model.line = (QUARREL.format(30) + "\n"
                      "- CONFLICT: prd 要求 45 分钟；design 配置 order.close_grace_sec=900"
                      "（15 分钟）。[source: doc-a] [source: doc-b]\n")
        await build_wiki(api)
        info = (await api.get("/api/wiki/conflicts")).json()
        timeout, = [i for i in info["issues"] if "close_timeout" in str(i["topic"])]
        settled = await api.post(f"/api/wiki/conflicts/{timeout['issue_id']}/events", json={
            "revision": info["revision"], "seq": 0, "evidence_hash": timeout["evidence_hash"],
            "status": "resolved", "conclusion": "采用", "reason": "评审"})
        assert settled.status_code == 200

        # the next publication: the timeout conflict's evidence moves, the grace one leaves,
        # two new ones arrive
        model.line = (QUARREL.format(90) + "\n"
                      "- CONFLICT: prd 要求 3 次；design 配置 payment.webhook.max_retries=3。\n"
                      "[source: doc-a] [source: doc-b]\n"
                      "- CONFLICT: prd 要求 5 次；design 配置 payment.webhook.max_retries=5。\n"
                      "[source: doc-a] [source: doc-b]\n")
        await build_wiki(api)
        records = [r for r in app.state.notify_queue.recent() if r.target == "owner"
                   and not r.message.get("rollback")]
        assert len(records) == 1  # one card for the whole of it, not one per thing
        told = records[0].message
        counts = {event["type"]: event["count"] for event in told["events"]}
        assert counts == {"conflict.added": 2, "decision.stale": 1}
        assert told["removed"] + told["missing"] == 1  # the grace conflict gone from the record

        # delivered: the worker takes it, the sender sends it, the card says all of it
        await app.state.notify_worker.pulse()
        (to, key, card), = Carded.outbox
        assert to == "ou_alice"
        assert card["header"]["title"]["content"] == "知识库更新 · 2 条新增冲突、1 条裁决待复核"
        said = "\n".join(part["content"] for part in card["body"]["elements"]
                         if part.get("tag") == "markdown")
        assert "已确认消除" in said or "依据不足" in said  # the gone conflict, told as that


@pytest.mark.asyncio
async def test_a_re_decided_issue_tells_again_when_it_goes_stale_again(tmp_path, recipients):
    """A settled decision that went stale is told once; settled again on the new evidence and
    gone stale again, it is told again — the telling is of the transition, not of the issue."""
    model = Quarrelled()
    app = service(tmp_path, model, notifications=NOTIFIED)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        model.line = QUARREL.format(30)
        await build_wiki(api)
        info = (await api.get("/api/wiki/conflicts")).json()
        issue = info["issues"][0]
        settled = await api.post(f"/api/wiki/conflicts/{issue['issue_id']}/events", json={
            "revision": info["revision"], "seq": 0, "evidence_hash": issue["evidence_hash"],
            "status": "resolved", "conclusion": "初裁决", "reason": "评审"})
        assert settled.status_code == 200

        model.line = QUARREL.format(90)
        await build_wiki(api)  # the evidence moved under the decision: told
        first, = [r for r in app.state.notify_queue.recent() if r.target == "owner"]

        # settled again, against the evidence as it now stands
        info = (await api.get("/api/wiki/conflicts")).json()
        again = [i for i in info["issues"] if i["issue_id"] == issue["issue_id"]][0]
        settled = await api.post(f"/api/wiki/conflicts/{issue['issue_id']}/events", json={
            "revision": info["revision"], "seq": again["seq"], "evidence_hash": again["evidence_hash"],
            "status": "resolved", "conclusion": "再裁决", "reason": "评审"})
        assert settled.status_code == 200

        model.line = QUARREL.format(60)
        await build_wiki(api)  # and moved again: told again
        tellings = [r for r in app.state.notify_queue.recent() if r.target == "owner"]
        assert len(tellings) == 2
        assert tellings[0].event_id != tellings[1].event_id  # another telling, not the same twice


@pytest.mark.asyncio
async def test_the_receiver_of_a_signed_post_rejects_what_it_cannot_verify(tmp_path):
    """A receiver holding the secret verifies what we send; a byte moved, or a signature not
    ours, is refused — the telling may be retried, but not forged."""
    hook = hook_of(events=FULL)
    stamps = iter(["1766244600"])

    class Timed:
        def __call__(self):
            return int(next(stamps))

    from test_notify_events import Replies, a_reply
    told = a_message()
    client = Replies(a_reply(200))
    await WebhookSender(client=client, when=Timed()).send(hook, told, "https://kb.example.com")
    (url, body, headers), = client.posts
    stamp = headers["X-Kwiki-Timestamp"]
    signature = headers["X-Kwiki-Signature"]
    assert received(b"signing-secret", stamp, body, signature) is True  # ours, as sent
    assert received(b"signing-secret", stamp, body + b" ", signature) is False  # a byte moved
    assert received(b"another-secret", stamp, body, signature) is False  # not our secret's word
    assert received(b"signing-secret", str(int(stamp) - 600), body, signature) is False  # another time
