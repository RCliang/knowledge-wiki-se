import asyncio
import json

import httpx
import pytest
import yaml

from kwiki.server import create_app
from kwiki.storage import read_json
from kwiki.sync.base import synchronize
from kwiki.sync.feishu import FeishuConnector
from kwiki.sync.settings import Feishu
from test_pipeline_e2e import ScriptedLLM


class Source:
    def __init__(self):
        self.revision = 1
        self.body = "first"
        self.reads = 0
        self.deleted = False

    async def inventory(self):
        return {} if self.deleted else {"DocA": {"title": "Architecture", "url": "https://feishu.cn/docx/DocA",
                                                "revision_id": self.revision}}

    async def content(self, token, info):
        self.reads += 1
        return self.body


@pytest.mark.asyncio
async def test_manifest_preview_revision_filter_and_deletion(tmp_path):
    src = Source()
    room = tmp_path / "data_room"
    assert (await synchronize(room, src, True))["added"] == ["fs-doca"]
    assert not room.exists()
    await synchronize(room, src)
    await synchronize(room, src)
    assert src.reads == 2
    src.revision = 2
    assert not any((await synchronize(room, src)).values())
    src.revision, src.body = 3, "revised"
    assert (await synchronize(room, src))["modified"] == ["fs-doca"]
    assert "first" in (room / "history/fs-doca/rev_2.txt").read_text(encoding="utf-8")
    src.deleted = True
    assert (await synchronize(room, src))["deleted"] == ["fs-doca"]
    assert read_json(room / "manifest.json")["DocA"]["status"] == "deleted"
    assert not list((room / "docs").iterdir())


@pytest.mark.asyncio
async def test_versioned_connector_walks_pages_before_deletion():
    calls = []
    def handle(req):
        path = req.url.path
        calls.append(path)
        if "auth/" in path:
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "example"})
        assert req.headers["Authorization"] == "Bearer example"
        if path.endswith("/nodes"):
            data = {"items": [{"obj_type": "docx", "obj_token": "docX", "node_token": "nodeX"}]}
        elif path.endswith("/batch_query"):
            assert json.loads(req.content) == {"request_docs": [{"doc_token":"docX", "doc_type":"docx"}],
                                               "with_url": True}
            data = {"metas": [{"doc_token":"docX", "url":"https://sample.feishu.cn/docx/docX"}]}
        elif path.endswith("/files"):
            if req.url.params.get("page_token") == "next":
                data = {"files": [], "has_more": False}
            else:
                data = {"files": [{"type": "docx", "token": "docA", "url": "https://feishu.cn/docx/docA"}],
                        "has_more": True, "page_token": "next"}
        elif path.endswith("/blocks"):
            assert req.url.params["document_revision_id"] == "12"
            data = {"items": [{"block_id": "docA", "page": {}, "children": ["title", "image"]},
                              {"block_id": "title", "heading1": {"elements": [{"text_run": {"content": "API"}}]}},
                              {"block_id": "image", "image": {}}]}
        else:
            data = {"document": {"title": "Doc", "revision_id": 12}}
        return httpx.Response(200, json={"code": 0, "data": data})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle), base_url="https://example.test/") as http:
        src = FeishuConnector(Feishu(app_id="test", app_secret="example", sources=[
            {"type": "drive_folder", "folder_token": "folder"}, {"type":"wiki_space", "space_id":"123"}]), http)
        docs = await src.inventory()
        assert docs["docX"]["url"] == "https://sample.feishu.cn/wiki/nodeX"
        body = await src.content("docA", docs["docA"])
        assert calls.count("/drive/v1/files") == 2
        assert "# API" in body and "[内嵌 image]" in body


@pytest.mark.asyncio
async def test_service_publication_resume_qa_and_rollback(tmp_path):
    ws = tmp_path / "workspace"
    settings = tmp_path / "config.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(ws), "batch_tokens": 60, "chars_per_token": 1,
                                       "default_model": {"api_key": "test-key"}}), encoding="utf-8")
    model = ScriptedLLM()
    app = create_app(settings, client_factory=lambda _: model)

    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        async def run(path, **data):
            res = await api.post(path, json=data)
            assert res.status_code == 202, res.text
            run_id = res.json()["run_id"]
            response = await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)
            assert "event: done" in response.text
            return (await api.get(f"/api/runs/{run_id}")).json()

        assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
        first = await run("/api/runs/build", mode="full")
        assert first["status"] == "completed", first
        assert first["report"]["base_revision"] is None
        assert first["report"]["revision"] == "git:" + first["commit"]
        assert not any(first["report"]["conflict_delta"].values())
        page = (await api.get("/api/wiki/page/entities/acme.md")).json()
        assert page["frontmatter"]["metadata"]["type"] == "service"
        assert "_index.md" in page["backlinks"]
        assert (await api.get("/api/wiki/search", params={"q": "Acme"})).json()["pages"]
        graph = (await api.get("/api/wiki/graph", params={"center": "acme"})).json()
        assert graph["edges"]
        qa = (await api.post("/api/query", json={"question": "Acme?"})).text
        assert "event: tool_call" in qa and "event: answer" in qa and '"sources":' in qa

        assert (await api.post("/api/docs/upload", files={"file": ("doc-b.md", b"b"*25)})).is_success
        model.fail_extract_once = True
        failed = await run("/api/runs/build", mode="full")
        assert failed["status"] == "failed", failed
        assert failed["checkpoint"]["extracted"]
        assert (await api.get("/api/wiki/history")).json()[0]["sha"] == first["commit"]
        model.fail_extract_once = False
        resumed = await run("/api/runs/" + failed["run_id"] + "/resume")
        assert resumed["status"] == "completed", resumed
        assert resumed["report"]["base_revision"] == first["report"]["revision"]
        assert (await api.get("/api/wiki/diff/" + resumed["commit"])).is_success
        rolled = await api.post("/api/wiki/rollback", json={"sha": first["commit"]})
        assert rolled.is_success and rolled.json()["sha"] != first["commit"]
        audit = (await api.get("/api/wiki/conflicts")).json()
        assert audit["rollback"] and audit["base_revision"] == resumed["report"]["revision"]
        historic = (await api.get("/api/wiki/conflicts", params={"revision": first["report"]["revision"]})).json()
        assert historic["historical"] and historic["base_revision"] is None

        # The rollback commit identifies the matching corpus, so doc-b is pending again.
        inc = await run("/api/runs/build", mode="incremental")
        assert inc["changes"]["added"] == ["doc-b"] and inc["status"] == "completed", inc
        skipped = await run("/api/runs/build", mode="incremental")
        assert skipped["report"]["skipped"]

        # The page reads the file as written and sends it back; what it leaves masked is kept.
        raw = (await api.get("/api/config")).json()["text"]
        assert "api_key: '********'" in raw and "test-key" not in raw
        assert (await api.put("/api/config", json={"text": raw})).is_success
        assert yaml.safe_load(settings.read_text(encoding="utf-8"))["default_model"]["api_key"] == "test-key"
        assert (await api.put("/api/config", json={"text": f"{raw.rstrip()}max_concurrency: 0\n"})).status_code == 422
        assert (await api.put("/api/prompts/steering", json={"content":"test override"})).json()["overridden"]
        assert (await api.post("/api/webhooks/feishu", json={"type":"url_verification"})).status_code == 403
