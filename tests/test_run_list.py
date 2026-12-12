"""The list of runs: the most recent first, as many as asked for; and events that say when they happened."""
import json

import httpx
import pytest

from test_pipeline_e2e import ScriptedLLM
from test_question_answering import service, session


@pytest.mark.asyncio
async def test_runs_are_listed_most_recent_first(tmp_path):
    app = service(tmp_path, None)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        runs = tmp_path / "ws" / "runs"
        # Run folders are named by random ids, so their names say nothing about the order.
        for name, started in (("zzz-old", "2026-01-01T00:00:00+00:00"), ("mmm-middle", "2026-02-01T00:00:00+00:00"),
                              ("aaa-new", "2026-03-01T00:00:00+00:00")):
            (runs / name).mkdir(parents=True)
            (runs / name / "job.json").write_text(
                json.dumps({"run_id": name, "status": "completed", "started_at": started}), encoding="utf-8")
        assert [run["run_id"] for run in (await api.get("/api/runs")).json()] == ["aaa-new", "mmm-middle", "zzz-old"]
        listed = (await api.get("/api/runs", params={"limit": 2})).json()
        assert [run["run_id"] for run in listed] == ["aaa-new", "mmm-middle"]


@pytest.mark.asyncio
async def test_events_say_when_they_happened(tmp_path):
    async with session(tmp_path, ScriptedLLM()) as api:
        log = next((tmp_path / "ws" / "runs").glob("*/events.jsonl"))
        events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        assert events and all(isinstance(event["t"], (int, float)) for event in events)
        assert [event["t"] for event in events] == sorted(event["t"] for event in events)
