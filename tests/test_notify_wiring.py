"""The wiring: what the build does — a publication, a failure, a rollback — becomes what the
targets are told, exactly once each, and a telling that would not be made never changes what the
build was. The queue is the checkpoint: what stands in it is what the worker would send."""
import asyncio
import json

import httpx
import pytest

from kwiki.server import create_app

from test_pipeline_e2e import ScriptedLLM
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
