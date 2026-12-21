import httpx
import pytest

from kwiki.server import create_app


@pytest.mark.asyncio
async def test_stale_preview_is_rejected(tmp_path):
    config = tmp_path / "config.yaml"
    workspace = tmp_path / "ws"
    config.write_text(f"workspace: {workspace}\n")
    docs = workspace / "data_room/docs"
    docs.mkdir(parents=True)
    (docs / "a.txt").write_text("A")
    app = create_app(config)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get("/api/setup/model")).status_code == 401
        assert (await api.post("/api/setup/model", json={"base_url": "http://localhost:8000/v1",
                                                        "model": "new"})).status_code == 401
        profiles = await api.get("/api/profiles")
        assert profiles.status_code == 200
        assert len(profiles.json()) == 4
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "personal", "version": 1})).json()
        assert draft["revision"] == 1
        url = f"/api/profile/drafts/{draft['draft_id']}"
        preview = (await api.post(url + "/preview", json={"revision": 1})).json()
        assert not preview["blockers"]
        (docs / "b.txt").write_text("B")
        response = await api.post(url + "/apply", json={"revision": 1, "preview_id": preview["preview_id"],
                                                        "idempotency_key": "one"})
        assert response.status_code == 409
        assert not (workspace / "wiki/.profile/active.json").exists()
        assert (await api.get(url)).json()["revision"] == 1


@pytest.mark.asyncio
async def test_empty_setup_has_no_build(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\n")
    app = create_app(config)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        assert (await api.get("/api/profile")).json()["built"] is False
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "general", "version": 1})).json()
        preview = (await api.post(f"/api/profile/drafts/{draft['draft_id']}/preview",
                                  json={"revision": 1})).json()
        assert preview["blockers"]

@pytest.mark.asyncio
async def test_model_setup_preserves_other_yaml(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\n# keep this\ndefault_model:\n  api_key: SECRET\n  model: old # model comment\n")
    app = create_app(config)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as api:
        res = await api.post("/api/setup/model", json={"base_url": "http://localhost:8000/v1", "model": "new"})
        assert res.is_success, res.text
        content = config.read_text()
        assert "# keep this" in content and "# model comment" in content and "SECRET" in content
        assert "SECRET" not in res.text
        assert res.json()["model"] == "new"


@pytest.mark.asyncio
async def test_apply_twice_creates_one_run(tmp_path):
    from types import SimpleNamespace
    from test_pipeline_e2e import _resp, _tc

    class Model:
        async def create(self, messages, **kwargs):
            system = messages[0]["content"]
            if not any(message["role"] == "tool" for message in messages):
                if "文档提取 Agent" in system:
                    return _resp(tool_calls=[_tc("write_file", {"path": "wiki/entities/book.md",
                        "content": "---\nname: book\ndescription: Book\nmetadata:\n  type: work\n---\n- Evidence [source: a]"})])
                if "全局整理 Agent" in system:
                    return _resp(tool_calls=[_tc("write_file", {"path": "wiki/_index.md", "content": "[[book]]"})])
            return _resp("{}")

    config = tmp_path / "config.yaml"
    workspace = tmp_path / "ws"
    config.write_text(f"workspace: {workspace}\n")
    docs = workspace / "data_room/docs"
    docs.mkdir(parents=True)
    (docs / "a.txt").write_text("Evidence")
    app = create_app(config, client_factory=lambda _: SimpleNamespace(chat=SimpleNamespace(completions=Model())))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "personal"})).json()
        url = f"/api/profile/drafts/{draft['draft_id']}"
        preview = (await api.post(url + "/preview", json={"revision": 1})).json()
        data = {"revision": 1, "preview_id": preview["preview_id"], "idempotency_key": "one"}
        first = await api.post(url + "/apply", json=data)
        second = await api.post(url + "/apply", json=data)
        assert first.status_code == second.status_code == 202
        assert first.json() == second.json()
        run = first.json()["run_id"]
        await api.get(f"/api/runs/{run}/events")
        assert (await api.get("/api/profile")).json()["active"]["id"] == "personal"
        overview = (await api.get("/api/overview")).json()
        assert overview["entity_count"] == 1 and overview["entries"][0]["path"] == "entities/book.md"
        assert len((await api.get("/api/runs")).json()) == 1


@pytest.mark.asyncio
async def test_discovery_job_is_refreshable_and_stale_evidence_blocks_preview(tmp_path):
    import asyncio
    import json
    from types import SimpleNamespace
    from test_pipeline_e2e import _resp

    entered, release = asyncio.Event(), asyncio.Event()
    class Model:
        async def create(self, **kwargs):
            entered.set()
            await release.wait()
            return _resp(json.dumps({"entity_types": {"author": "Author"}, "relations": {},
                                     "evidence": [{"kind": "type", "id": "author", "name": "Lin",
                                                   "doc_slug": "a", "quote": "Lin wrote"}]}))

    config = tmp_path / "config.yaml"
    workspace = tmp_path / "ws"
    config.write_text(f"workspace: {workspace}\n")
    docs = workspace / "data_room/docs"
    docs.mkdir(parents=True)
    (docs / "a.txt").write_text("Lin wrote a book.")
    app = create_app(config, client_factory=lambda _: SimpleNamespace(chat=SimpleNamespace(completions=Model())))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "general"})).json()
        url = f"/api/profile/drafts/{draft['draft_id']}"
        started = await api.post(url + "/discover", json={"revision": 1, "selected_docs": ["a"]})
        assert started.status_code == 202
        await asyncio.wait_for(entered.wait(), 2)
        assert (await api.get(url)).json()["discovery"]["status"] == "running"
        release.set()
        for _ in range(100):
            record = (await api.get(url)).json()
            if record["discovery"]["status"] != "running":
                break
            await asyncio.sleep(0.01)
        assert record["discovery"]["status"] == "completed", record
        assert record["profile"]["entity_types"]["author"] == "Author"
        revision = record["revision"]
        assert not (await api.post(url + "/preview", json={"revision": revision})).json()["blockers"]
        (docs / "a.txt").write_text("Changed")
        preview = (await api.post(url + "/preview", json={"revision": revision})).json()
        assert any("推荐" in item for item in preview["blockers"])


@pytest.mark.asyncio
async def test_demo_is_read_only_and_independent_from_workspace(tmp_path):
    config = tmp_path / "config.yaml"
    workspace = tmp_path / "empty"
    config.write_text(f"workspace: {workspace}\n")
    app = create_app(config)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        demo = (await api.get("/api/demo/wiki/tree")).json()
        assert demo["count"] > 0
        assert (await api.get("/api/demo/wiki/page/entities/order-service.md")).is_success
        source = await api.get("/api/demo/docs/prd-order-v2")
        assert source.is_success and "30 分钟" in source.json()["text"]
        assert (await api.get("/api/demo/wiki/search", params={"q": "ORD_409_DUPLICATE"})).is_success
        assert (await api.get("/api/wiki/tree")).json()["count"] == 0
        assert not (workspace / "wiki").exists()


@pytest.mark.asyncio
async def test_published_prompt_remains_readable_with_invalid_requested_profile(tmp_path):
    from types import SimpleNamespace
    from kwiki.config import load_config
    from kwiki.profiles import load_profile
    from kwiki.publication import build_profile, publish_state
    from test_pipeline_e2e import _resp
    from test_question_answering import frames

    class Model:
        async def create(self, messages, **kwargs):
            assert "个人心得" in messages[0]["content"]
            assert "研发技术知识库" not in messages[0]["content"]
            return _resp("Personal")

    config = tmp_path / "config.yaml"
    workspace = tmp_path / "ws"
    config.write_text(f"workspace: {workspace}\n")
    cfg = load_config(config)
    cfg.wiki_dir.mkdir(parents=True)
    (cfg.wiki_dir / "_index.md").write_text("Personal")
    _, state = build_profile(cfg, load_profile("personal"))
    publish_state(cfg.wiki_dir, state)
    config.write_text(f"workspace: {workspace}\nprofile: unknown-profile\n")
    app = create_app(config, client_factory=lambda _: SimpleNamespace(chat=SimpleNamespace(completions=Model())))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        profile = (await api.get("/api/profile")).json()
        assert profile["active"]["id"] == "personal"
        assert profile["configured"] is None
        assert profile["configuration_error"]
        prompt = (await api.get("/api/prompts/qa_system")).json()
        assert "个人心得" in prompt["builtin"]
        assert "研发技术知识库" not in prompt["content"]
        assert (await api.get("/api/wiki/tree")).is_success
        response = await api.post("/api/query", json={"question": "What's in my notes?"})
        answer = next(event for event in frames(response.text) if event["type"] == "answer")
        assert answer["text"] == "Personal"
        assert answer["knowledge_revision"] == profile["revision"]
        assert "verification_status" in answer


@pytest.mark.asyncio
async def test_late_discovery_does_not_overwrite_manual_edits(tmp_path):
    import asyncio
    import json
    from types import SimpleNamespace
    from test_pipeline_e2e import _resp

    entered, release = asyncio.Event(), asyncio.Event()

    class Model:
        async def create(self, **kwargs):
            entered.set()
            await release.wait()
            return _resp(json.dumps({"entity_types": {"author": "Author"}, "evidence": [
                {"kind": "type", "id": "author", "name": "Lin", "doc_slug": "a", "quote": "Lin wrote"}]}))

    config = tmp_path / "config.yaml"
    workspace = tmp_path / "ws"
    config.write_text(f"workspace: {workspace}\n")
    docs = workspace / "data_room/docs"
    docs.mkdir(parents=True)
    (docs / "a.txt").write_text("Lin wrote a book.")
    app = create_app(config, client_factory=lambda _: SimpleNamespace(chat=SimpleNamespace(completions=Model())))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "general"})).json()
        url = f"/api/profile/drafts/{draft['draft_id']}"
        response = await api.post(url + "/discover", json={"revision": 1, "selected_docs": ["a"]})
        assert response.status_code == 202
        await asyncio.wait_for(entered.wait(), 2)
        profile = draft["profile"]
        profile["entity_types"]["concept"] = "Manual"
        edited = await api.put(url, json={"revision": 1, "profile": profile})
        assert edited.is_success
        release.set()
        await asyncio.sleep(0.05)
        record = (await api.get(url)).json()
        assert record["revision"] == 2
        assert "author" not in record["profile"]["entity_types"]
        assert record["profile"]["entity_types"]["concept"] == "Manual"


@pytest.mark.asyncio
async def test_cancel_discovery_keeps_the_original_structure(tmp_path):
    import asyncio
    from types import SimpleNamespace

    entered = asyncio.Event()
    class Model:
        async def create(self, **kwargs):
            entered.set()
            await asyncio.Event().wait()

    config = tmp_path / "config.yaml"
    workspace = tmp_path / "ws"
    config.write_text(f"workspace: {workspace}\n")
    docs = workspace / "data_room/docs"
    docs.mkdir(parents=True)
    (docs / "a.txt").write_text("Text")
    app = create_app(config, client_factory=lambda _: SimpleNamespace(chat=SimpleNamespace(completions=Model())))
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "personal"})).json()
        url = f"/api/profile/drafts/{draft['draft_id']}"
        assert (await api.post(url + "/discover", json={"revision": 1})).status_code == 202
        await asyncio.wait_for(entered.wait(), 2)
        cancelled = (await api.post(url + "/discover/cancel", json={"revision": 1})).json()
        assert cancelled["discovery"]["status"] == "cancelled"
        assert cancelled["profile"] == draft["profile"]
        assert cancelled["revision"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("final,expected", [("KWIKI_TOOL_PROBE_RESULT", "ok"), ("OK", "failed")])
async def test_model_check_verifies_actual_tool_result(final, expected):
    from types import SimpleNamespace
    from kwiki.config import Config
    from kwiki.setup import check_model
    from test_pipeline_e2e import _resp, _tc

    class Model:
        async def create(self, messages, **kwargs):
            if len(messages) > 1:
                assert messages[-1]["role"] == "tool"
                return _resp(final)
            if kwargs.get("tools"):
                return _resp(tool_calls=[_tc("probe", {})])
            return _resp("OK")

    client = SimpleNamespace(chat=SimpleNamespace(completions=Model()))
    result = await check_model(Config(), lambda _: client)
    assert result["text"] == "ok" and result["tools"] == expected
