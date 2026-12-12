import asyncio
import json

import httpx
import pytest
import yaml

from kwiki.server import create_app
from kwiki.sync.scheduler import Scheduler
from kwiki.sync.settings import SyncSettings
from test_backend import Source
from test_pipeline_e2e import _resp, _tc


@pytest.mark.asyncio
async def test_query_keeps_its_revision_through_sync_and_deletion(tmp_path):
    source = Source()
    entered, release = asyncio.Event(), asyncio.Event()
    diffs = []
    class Model:
        async def create(self, messages, **kwargs):
            system, task = (msg["content"] for msg in messages[:2])
            results = [m["content"] for m in messages if m["role"] == "tool"]
            if "只读问答" in system:
                if not results:
                    entered.set()
                    await release.wait()
                    return _resp(tool_calls=[_tc("read_file", {"path": "wiki/entities/service.md"})])
                return _resp(results[-1])
            if "文档提取 Agent" in system and not results:
                if "changes/fs-doca.diff" in task:
                    diffs.append(task)
                fact = f"{source.body} [source: fs-doca]"
                body = "---\nname: service\ndescription: Service\nmetadata:\n  type: service\n---\n" + fact
                metric = "---\nname: fs-doca\ndescription: Metrics\n---\n" + fact
                return _resp(tool_calls=[
                    _tc("write_file", {"path": "wiki/entities/service.md", "content": body}),
                    _tc("write_file", {"path": "wiki/metrics/fs-doca.md", "content": metric}, "c2")])
            if "全局整理 Agent" in system and not results:
                return _resp(tool_calls=[_tc("write_file", {"path": "wiki/_index.md",
                                                  "content": "Empty" if source.deleted else "[[service]]"})])
            return _resp("{}")

    from types import SimpleNamespace
    model = SimpleNamespace(chat=SimpleNamespace(completions=Model()))
    settings = tmp_path / "config.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "ws"),
                                        "sync": {"feishu": {"sources": [{"type": "doc_list", "tokens":["DocA"]}]}}}))
    app = create_app(settings, client_factory=lambda _: model, connector_factory=lambda *_: source)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        async def sync():
            res = (await api.post("/api/sync/feishu")).json()
            events = await asyncio.wait_for(api.get("/api/runs/"+res["run_id"]+"/events"), 30)
            assert '"status": "completed"' in events.text, events.text[-2000:]
            return res

        assert (await sync())["added"] == ["fs-doca"]
        source.revision = 2
        metadata = await sync()
        assert metadata["modified"] == []
        assert (await api.get("/api/runs/" + metadata["run_id"])).json()["report"]["metadata_only"]
        assert "rev: 2" in (await api.get("/api/docs/fs-doca")).json()["text"]
        pending = asyncio.create_task(api.post("/api/query", json={"question": "Value?"}))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            source.revision, source.body = 3, "second"
            assert (await sync())["modified"] == ["fs-doca"]
            now = (await api.get("/api/wiki/page/entities/service.md")).json()
            assert "second" in now["markdown"] and now["sources"][0]["url"].endswith("DocA")
            assert diffs and "-first" in diffs[0] and "+second" in diffs[0]
        finally:
            release.set()
        qa = await pending
        answer = next(json.loads(line[6:]) for line in qa.text.splitlines()
                      if line.startswith("data:") and json.loads(line[6:])["type"] == "answer")
        assert "first" in answer["text"] and "second" not in answer["text"]
        cited = await api.get("/api/docs/fs-doca", params={"run_id": answer["sources"][0]["run_id"]})
        assert "first" in cited.json()["text"]
        source.deleted = True
        assert (await sync())["deleted"] == ["fs-doca"]
        for page in ("entities/service.md", "metrics/fs-doca.md"):
            assert (await api.get("/api/wiki/page/"+page)).status_code == 404
        assert (await api.get("/api/docs")).json()[0]["status"] == "deleted"


@pytest.mark.asyncio
async def test_scheduler_debounces_multiple_documents():
    calls = []
    fired = asyncio.Event()
    async def submit(mode):
        calls.append(mode)
        fired.set()
    scheduler = Scheduler(lambda: SyncSettings(enabled=True, debounce_seconds=0.06), submit)
    task = asyncio.create_task(scheduler.run())
    try:
        scheduler.edited("one")
        await asyncio.sleep(0.03)
        scheduler.edited("two")
        await asyncio.sleep(0.04)
        assert not calls
        await asyncio.wait_for(fired.wait(), 2)
        assert calls == ["sync"]
        assert not scheduler.pending
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def until(what, seconds=2):
    """Waits for `what()` to hold, and fails on its own terms when it does not in time."""
    deadline = asyncio.get_running_loop().time() + seconds
    while not what():
        assert asyncio.get_running_loop().time() < deadline, "not in time"
        await asyncio.sleep(0.01)


def broken_until_mended():
    """Settings that cannot be read while `broken` is on, which say so each time they are read."""
    broken, reads, good = [True], [], []
    def settings():
        reads.append(1)
        if broken[0]:
            raise yaml.YAMLError("batch_tokens: [60")
        good.append(1)
        return SyncSettings(enabled=True, debounce_seconds=0.01)
    return broken, reads, good, settings


@pytest.mark.asyncio
async def test_scheduler_goes_on_when_a_broken_configuration_is_saved(monkeypatch):
    """A configuration broken by hand pauses what is scheduled instead of ending it, and a save
    wakes the scheduler at once."""
    monkeypatch.setattr("kwiki.sync.scheduler.UNREADABLE_RETRY_S", 5)
    broken, reads, good, settings = broken_until_mended()
    calls = []

    async def submit(mode):
        calls.append(mode)

    scheduler = Scheduler(settings, submit)
    task = asyncio.create_task(scheduler.run())
    try:
        await until(lambda: reads)
        broken[0] = False
        scheduler.reconfigure()  # what the configuration page does after a save
        await until(lambda: good, 1)  # long before the five seconds of the retry
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_scheduler_reads_a_configuration_mended_by_hand_on_its_own(monkeypatch):
    monkeypatch.setattr("kwiki.sync.scheduler.UNREADABLE_RETRY_S", 0.05)
    broken, reads, good, settings = broken_until_mended()
    calls = []

    async def submit(mode):
        calls.append(mode)

    scheduler = Scheduler(settings, submit)
    task = asyncio.create_task(scheduler.run())
    try:
        await until(lambda: reads)
        broken[0] = False
        await until(lambda: good, 1)
        scheduler.edited("one")
        await until(lambda: calls == ["sync"])
        assert not task.done()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
