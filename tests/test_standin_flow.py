"""The path a reader takes with the reading-notes sample, from the model check to the diff of an
incremental build, with no model: the service is real and so is the HTTP to the model endpoint,
which is the scripted stand-in under evals/standin. It checks the service's own plumbing in English —
not what a model would make of the documents, which takes a real one."""
import asyncio
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from test_question_answering import frames

from evals.standin import model as standin
from kwiki.profiles import load_profile
from kwiki.server import create_app

DOCS = Path(__file__).resolve().parents[1] / "examples/reading_workspace/data_room/docs"


@pytest.fixture
def model_endpoint(tmp_path, monkeypatch):
    """The scripted model on a port of its own, building by its fixed script. The service's requests
    to it stay on this machine, whatever proxy the environment names."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    mode, log = tmp_path / "mode.txt", tmp_path / "requests.jsonl"
    mode.write_text("discovery=ok\nanswer=answered\nlanguage=en\nbuild=scripted\n")
    standin.args = SimpleNamespace(mode=str(mode), log=str(log))
    standin.state.update(mode=None, counts={})
    server = ThreadingHTTPServer(("127.0.0.1", 0), standin.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1", log
    server.shutdown()


def configured(tmp_path, base):
    """A workspace of its own whose every model is the stand-in, for a service to run on."""
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\nlanguage: en\ndefault_model:\n  base_url: {base}\n"
                      "  api_key: EMPTY\n  model: standin\n")
    return config


async def settled(api, url):
    """The draft once its recommendation is no longer running."""
    for _ in range(300):
        record = (await api.get(url)).json()
        if record["discovery"]["status"] != "running":
            return record
        await asyncio.sleep(0.02)
    raise AssertionError("the recommendation did not settle")


async def built(api, run_id):
    """When the run has ended, by its own events."""
    events = (await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 120)).text
    assert "event: done" in events, events[-600:]
    assert (await api.get(f"/api/runs/{run_id}")).json()["status"] == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode, code", [("truncated", "discovery.truncated"), ("empty", "discovery.empty_response"),
                                       ("rejected", "discovery.rejected")])
async def test_the_ways_a_recommendation_fails_are_named_over_http(tmp_path, model_endpoint, mode, code):
    """A recommendation that cannot be used fails by name, after the one retry the service makes, and
    leaves the domain's own structure in place for the preview."""
    base, asked = model_endpoint
    Path(standin.args.mode).write_text(f"discovery={mode}\nanswer=unanswered\nlanguage=en\n")
    app = create_app(configured(tmp_path, base))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        document = DOCS / "reading-group-may.txt"
        assert (await api.post("/api/docs/upload", files={"file": (document.name, document.read_bytes())})).is_success
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "personal"})).json()
        url = f"/api/profile/drafts/{draft['draft_id']}"
        assert (await api.post(url + "/discover", json={"revision": 1})).status_code == 202
        record = await settled(api, url)
        assert (record["discovery"]["status"], record["discovery"]["code"]) == ("failed", code)
        assert record["profile"]["entity_types"] == load_profile("personal").entity_types  # the preset, as it was
        assert not (await api.post(url + "/preview", json={"revision": record["revision"]})).json()["blockers"]
    kinds = [line.split('"kind": "')[1].split('"')[0] for line in asked.read_text(encoding="utf-8").splitlines()]
    assert kinds == ["discovery", "discovery"]  # asked twice: once, and again after the answer could not be used


@pytest.mark.asyncio
async def test_the_reading_notes_sample_from_the_model_check_to_an_incremental_diff(tmp_path, model_endpoint):
    base, asked = model_endpoint
    app = create_app(configured(tmp_path, base))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        # The model, before anything is asked of it.
        check = (await api.post("/api/setup/check", json={})).json()
        assert (check["text"], check["tools"], check.get("error_code")) == ("ok", "ok", None)
        # The sample's documents, a domain, and what the model recommends for them.
        for path in sorted(DOCS.glob("*.txt")):
            assert (await api.post("/api/docs/upload", files={"file": (path.name, path.read_bytes())})).is_success
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "personal"})).json()
        url = f"/api/profile/drafts/{draft['draft_id']}"
        assert (await api.post(url + "/discover", json={"revision": 1})).status_code == 202
        record = await settled(api, url)
        assert record["discovery"]["status"] == "completed", record["discovery"]
        assert record["profile"]["entity_types"]["reading_group"].startswith("A group")
        assert {item["kind"] for item in record["proposal"]["evidence"]} == {"type", "relation"}  # each with its quote
        assert len(record["proposal"]["sampled"]) == 6
        # The first build, started by hand once the preview has nothing left to block it.
        preview = (await api.post(url + "/preview", json={"revision": record["revision"]})).json()
        assert not preview["blockers"], preview["blockers"]
        first = await api.post(url + "/apply", json={"revision": record["revision"], "preview_id": preview["preview_id"],
                                                     "idempotency_key": "first"})
        assert first.status_code == 202, first.text
        await built(api, first.json()["run_id"])
        assert (await api.get("/api/profile?lang=en")).json()["active"]["display"]["title"] == "Personal reading"
        tree = (await api.get("/api/wiki/tree")).json()
        assert {page["path"] for group in tree["groups"] for page in group["pages"]} == {
            "_index.md", "_schema.md", *(f"entities/{path.stem}.md" for path in DOCS.glob("*.txt"))}
        # A question in English, answered from the published wiki with its sources.
        answer = [event for event in frames((await api.post(
            "/api/query", json={"question": "How long should I practise?"})).text) if event["type"] == "answer"][-1]
        assert answer["status"] == "ok" and answer["text"].startswith("The book recommends")
        assert [source["doc_slug"] for source in answer["sources"]] == ["starlit-practice-book", "atlas-weekly-review"]
        # One document changes; an incremental build takes in only that; the version shows what moved.
        changed = (DOCS / "reading-notes-april.txt").read_text(encoding="utf-8").replace(
            "40-minute session on Sunday", "50-minute session on Saturday")
        assert (await api.post("/api/docs/upload", files={"file": ("reading-notes-april.txt", changed.encode())})).is_success
        await built(api, (await api.post("/api/runs/build", json={"mode": "incremental"})).json()["run_id"])
        page = (await api.get("/api/wiki/page/entities/reading-notes-april.md")).json()["markdown"]
        assert "50-minute session on Saturday" in page and "40-minute session on Sunday" not in page
        history = (await api.get("/api/wiki/history")).json()
        assert [item["message"].split(" (")[0] for item in history] == [
            "build: incremental", "profile: personal: full", "stage: initial wiki"]
        diff = (await api.get(f"/api/wiki/diff/{history[0]['sha']}")).json()["diff"]
        assert "- This replaces my March plan. From today: 10 minutes a day from Monday to Friday, and one 40-minute" in diff
        assert "+- This replaces my March plan. From today: 10 minutes a day from Monday to Friday, and one 50-minute" in diff
    # What the model was asked, end to end: the check, the recommendation, each build's agents (the
    # extractor in four turns a batch, the organizer in three), and the question in two turns.
    kinds = [line.split('"kind": "')[1].split('"')[0] for line in asked.read_text(encoding="utf-8").splitlines()]
    assert kinds[:4] == ["check_text", "probe", "probe", "discovery"]
    assert kinds.count("build_extract") == 8 and kinds.count("build_organize") == 6 and kinds.count("question") == 2
