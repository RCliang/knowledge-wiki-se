"""Cancelling, discarding and ageing out runs: the service stays in control of what a build leaves behind."""
import asyncio
import threading

import httpx
import pytest
import yaml

from kwiki import worktree
from kwiki.builds import Builds
from kwiki.config import Config
from kwiki.errors import CodedError
from kwiki.server import create_app
from kwiki.storage import read_json

from test_pipeline_e2e import ScriptedLLM


class Held(ScriptedLLM):
    """ScriptedLLM whose organizer waits for the test, so a build can be caught in the middle. It runs on
    the build thread's loop, so the handshake with the test goes through thread-safe objects."""

    def __init__(self):
        super().__init__()
        self.loop = asyncio.get_running_loop()
        self.entered = asyncio.Event()
        self.release = threading.Event()
        self.hold = False

    async def _create(self, messages, tools=None, **kwargs):
        if "全局整理 Agent" in messages[0]["content"] and self.hold:
            self.loop.call_soon_threadsafe(self.entered.set)
            while not self.release.is_set():
                await asyncio.sleep(0.05)  # short, so a cancellation lands right away
        return await super()._create(messages, tools, **kwargs)


def service(tmp_path, model, **options):
    settings = tmp_path / "config.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "workspace"), "batch_tokens": 60,
                                        "chars_per_token": 1, "default_model": {"api_key": "test-key"},
                                        **options}), encoding="utf-8")
    return create_app(settings, client_factory=lambda _: model)


@pytest.mark.asyncio
async def test_resume_clears_previous_attempt_error_and_finish_time(tmp_path, monkeypatch):
    cfg = Config(workspace=tmp_path)
    builds = Builds()

    async def interrupted(cfg, folder, job):
        raise CodedError("build.publication_blocked", "failed lint")

    async def success(cfg, folder, job):
        pass

    monkeypatch.setattr(builds, "_interruptible", interrupted)
    run = (await builds.start(cfg, "full"))["run_id"]
    await builds.active
    file = cfg.runs_dir / run / "job.json"
    failed = read_json(file)
    assert failed["status"] == "failed"
    assert failed["error_code"] == "build.publication_blocked"
    assert failed["finished_at"]

    monkeypatch.setattr(builds, "_interruptible", success)
    monkeypatch.setattr(builds, "_tidy", lambda *_: None)
    await builds.start(cfg, None, resume=run)
    resumed = read_json(file)
    assert resumed["status"] == "running"
    assert all(key not in resumed for key in ("error_code", "error_params", "finished_at"))
    await builds.active
    completed = read_json(file)
    assert completed["status"] == "completed" and completed["error"] is None
    assert "error_code" not in completed and completed["finished_at"]


@pytest.mark.asyncio
async def test_cancel_stops_the_build_and_keeps_it_resumable(tmp_path):
    model = Held()
    app = service(tmp_path, model)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        async def settle(run_id):
            events = await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)
            assert "event: done" in events.text
            return (await api.get(f"/api/runs/{run_id}")).json()

        wiki = tmp_path / "workspace/wiki"
        assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
        model.hold = True
        run_id = (await api.post("/api/runs/build", json={"mode": "full"})).json()["run_id"]
        await asyncio.wait_for(model.entered.wait(), 30)
        folder, published = tmp_path / "workspace/runs" / run_id, worktree.git(wiki, "rev-parse", "HEAD")

        assert (await api.post(f"/api/runs/{run_id}/cancel")).status_code == 202
        stopped = await settle(run_id)
        assert stopped["status"] == "cancelled" and stopped["error"] is None, stopped
        assert worktree.git(wiki, "rev-parse", "HEAD") == published  # nothing of the half-built wiki went live
        assert (folder / "stage/wiki/.git").is_file()  # the staging area stays for the resume
        assert read_json(folder / "checkpoint.json")["extract_merged"] is True
        assert (folder / "transcripts/organize_organizer_try1.jsonl").is_file()  # the cut-off task left its trace
        assert (await api.post(f"/api/runs/{run_id}/cancel")).status_code == 409  # nothing left to cancel

        model.hold, _ = False, model.release.set()
        resumed = await settle((await api.post(f"/api/runs/{run_id}/resume")).json()["run_id"])
        assert resumed["status"] == "completed" and resumed["run_id"] == run_id, resumed
        assert (await api.get("/api/wiki/page/entities/acme.md")).is_success
        assert not (folder / "stage/wiki").exists()  # and the worktree went with the publication
        assert (await api.post(f"/api/runs/{run_id}/resume")).status_code == 400  # completed: nothing to resume


@pytest.mark.asyncio
async def test_discard_removes_an_abandoned_run_but_never_the_published_one(tmp_path):
    model = ScriptedLLM()
    app = service(tmp_path, model)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        async def build(mode):
            res = await api.post("/api/runs/build", json={"mode": mode})
            assert res.status_code == 202, res.text
            run_id = res.json()["run_id"]
            assert "event: done" in (await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)).text
            return run_id

        wiki, runs = tmp_path / "workspace/wiki", tmp_path / "workspace/runs"
        assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
        first = await build("full")
        assert (await api.post("/api/docs/upload", files={"file": ("doc-b.md", b"b" * 25)})).is_success
        model.fail_extract_once = True
        stuck = await build("full")
        model.fail_extract_once = False
        assert read_json(runs / stuck / "job.json")["status"] == "failed"
        assert (runs / stuck / "stage/wiki/.git").is_file()

        assert (await api.delete(f"/api/runs/{first}")).status_code == 409  # its snapshot is the published one
        assert (await api.delete(f"/api/runs/{stuck}")).status_code == 200
        assert (await api.delete(f"/api/runs/{stuck}")).status_code == 404
        assert not (runs / stuck).exists()
        assert stuck not in worktree.git(wiki, "worktree", "list")
        assert [r["run_id"] for r in (await api.get("/api/runs")).json()] == [first]


@pytest.mark.asyncio
async def test_runs_age_out_after_the_retention_and_a_missing_snapshot_asks_for_a_full_build(tmp_path):
    model = ScriptedLLM()
    app = service(tmp_path, model, runs_retention=2)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        async def build(mode):
            res = await api.post("/api/runs/build", json={"mode": mode})
            assert res.status_code == 202, res.text
            run_id = res.json()["run_id"]
            assert "event: done" in (await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)).text
            return (await api.get(f"/api/runs/{run_id}")).json()

        async def upload(name):
            assert (await api.post("/api/docs/upload", files={"file": (name, b"text")})).is_success

        runs = tmp_path / "workspace/runs"
        await upload("doc-a.md")
        a = await build("full")
        await upload("doc-b.md")
        model.fail_extract_once = True
        b = await build("full")
        model.fail_extract_once = False
        c = await build("incremental")
        await upload("doc-c.md")
        d = await build("incremental")
        await upload("doc-d.md")
        e = await build("incremental")
        assert [r["status"] for r in (a, b, c, d, e)] == ["completed", "failed", "completed", "completed", "completed"]

        # A finished run keeps its corpus snapshot; what only a resume would need is gone.
        for done in (d, e):
            folder = runs / done["run_id"]
            assert (folder / "stage/data_room/docs").is_dir() and not (folder / "stage/wiki").exists()
            assert not (folder / "stage/data_room/batches").exists() and not (folder / "stage/wiki_drafts").exists()
            assert (folder / "transcripts").is_dir()

        # Two runs back, only the small records stay. The list of runs is unaffected.
        for old in (a, b, c):
            folder = runs / old["run_id"]
            assert read_json(folder / "job.json")["pruned"] is True
            assert not (folder / "stage").exists() and not (folder / "transcripts").exists()
            assert (folder / "report.json").exists() or old is b
        assert b["run_id"] not in worktree.git(tmp_path / "workspace/wiki", "worktree", "list")
        assert len((await api.get("/api/runs")).json()) == 5
        refused = await api.post(f"/api/runs/{b['run_id']}/resume")
        assert refused.status_code == 400 and "runs_retention" in refused.text

        # Rolling back onto a version whose snapshot is gone says so...
        kept = await api.post("/api/wiki/rollback", json={"sha": d["commit"]})
        assert kept.is_success and "warning" not in kept.json()
        aged = await api.post("/api/wiki/rollback", json={"sha": a["commit"]})
        assert aged.is_success and "warning" in aged.json()
        # ...an incremental build then reports instead of rebuilding everything on its own...
        blocked = await build("incremental")
        assert blocked["status"] == "failed" and "start a full build by hand" in blocked["error"], blocked
        # ...and the full build started by hand is what recovers.
        assert (await build("full"))["status"] == "completed"
