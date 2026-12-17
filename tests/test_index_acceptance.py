"""The acceptance of the index as the plan states it: a build ends with the index it generates —
the guide the maintainers wrote preserved whole, the zone covering every page, the same library
producing the same index twice over, a broken anchor refusing to publish, and the increment's
model never reading or writing the index at all."""
import asyncio
import json

import httpx
import pytest

from kwiki.index import END, START
from kwiki.lint import blocking_findings, load_wiki, wiki_lint
from kwiki.tools import Mount, Sandbox, ToolError

from test_pipeline_e2e import ScriptedLLM
from test_question_answering import service

from pathlib import Path


async def build_once(api, mode="full", document=b"design notes"):
    assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", document)})).is_success
    run_id = (await api.post("/api/runs/build", json={"mode": mode})).json()["run_id"]
    reply = await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 120)
    assert "event: done" in reply.text
    return (await api.get(f"/api/runs/{run_id}")).json()


async def the_index(api):
    """The published index as it stands."""
    return (await api.get("/api/wiki/page/_index.md")).json()["markdown"]


@pytest.mark.asyncio
async def test_a_full_build_ends_with_the_index_it_generates(tmp_path):
    app = service(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        run = await build_once(api)
        assert run["status"] == "completed"
        assert run["report"]["index"]["pages"] >= 1
        assert run["report"]["index"]["migrated"] is True  # the model's legacy listing carried over

        text = await the_index(api)
        assert text.count(START) == 1 and text.count(END) == 1
        assert text.startswith("## 阅读指引")  # the guide stands above the anchors, untouched
        findings = wiki_lint(load_wiki(Path(tmp_path) / "ws" / "wiki"))
        assert not blocking_findings(findings)
        assert findings["zone_missing"] == [] and findings["zone_unnamed"] == []


@pytest.mark.asyncio
async def test_two_builds_with_nothing_between_leave_the_index_identical(tmp_path):
    app = service(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        await build_once(api)
        stood = await the_index(api)

        second = (await api.post("/api/runs/build", json={"mode": "incremental"})).json()
        await asyncio.wait_for(api.get(f"/api/runs/{second['run_id']}/events"), 120)
        assert await the_index(api) == stood  # the same library, the same index, byte for byte
        detail = (await api.get(f"/api/runs/{second['run_id']}")).json()
        if detail["report"].get("skipped"):
            pass  # a quiet poll: the pipeline never ran, so the index was never touched at all
        else:
            assert detail["report"]["index"]["written"] is False  # or it ran and wrote nothing


class Broken(ScriptedLLM):
    """An organizer that writes an index with a broken anchor — one marker doubled — when the
    test says to: the first build stands sound, the one with the break is refused."""

    def __init__(self):
        super().__init__()
        self.break_next = False

    async def _create(self, messages, tools=None, **kwargs):
        reply = await super()._create(messages, tools, **kwargs)
        if (self.break_next and "全局整理 Agent" in messages[0]["content"]
                and reply.choices[0].message.tool_calls):
            self.break_next = False
            for call in reply.choices[0].message.tool_calls:
                if call.function.name == "write_file" and "_index" in call.function.arguments:
                    args = json.loads(call.function.arguments)
                    args["content"] = f"{START}\n- x\n{START}\n{END}\n"
                    call.function.arguments = json.dumps(args, ensure_ascii=False)
        return reply


@pytest.mark.asyncio
async def test_a_broken_anchor_refuses_to_publish_and_leaves_the_published_index_alone(tmp_path):
    model = Broken()
    app = service(tmp_path, model)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        sound = await build_once(api)
        stood = await the_index(api)
        history = (await api.get("/api/wiki/history")).json()

        model.break_next = True  # the next organize writes an index with a broken anchor
        broken = await build_once(api, document=b"changed document")
        assert broken["status"] == "failed" and "锚点" in (broken.get("error") or "")
        assert await the_index(api) == stood  # the published index stands as it was
        assert (await api.get("/api/wiki/history")).json()[0]["sha"] == history[0]["sha"]


@pytest.mark.asyncio
async def test_the_increments_model_never_touches_the_index(tmp_path):
    app = service(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        await build_once(api)
        first = await the_index(api)

        run = await build_once(api, mode="incremental", document=b"a small change")
        text = await the_index(api)
        assert text.count(START) == 1 and text.count(END) == 1
        assert text.startswith("## 阅读指引")  # the guide still standing above the anchors

        # the boundary is enforced by the tools, not asked for by the prompts
        sandbox = Sandbox.of(Mount("wiki", Path(tmp_path) / "ws" / "wiki", writable=True,
                                   allowed_paths={"entities/acme.md"},
                                   denied_reads=frozenset({"_index.md"})))
        with pytest.raises(ToolError):
            sandbox.read_file("wiki/_index.md")
        with pytest.raises(ToolError):
            sandbox.write_file("wiki/_index.md", "the model tries\n")
