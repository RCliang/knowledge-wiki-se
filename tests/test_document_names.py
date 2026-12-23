"""How an uploaded file becomes a document, and stops being one: a name the schema can hold that
still tells two files apart, the file's own name wherever a reader meets the document, and deleting
a document that was uploaded by hand."""
import json
import re
import unicodedata
from pathlib import Path

import httpx
import pytest

from kwiki import preprocess
from kwiki.incremental import doc_changes
from test_pipeline_e2e import ScriptedLLM
from test_question_answering import frames, service, session

HELD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")  # what the manifest accepts as a document slug


def slug_of(file_name):
    """What a file is called as a document: its callers name it by its stem, as this does."""
    return preprocess.doc_slug(Path(file_name).stem + ".txt")


def test_a_name_the_schema_can_hold_is_unchanged():
    assert preprocess.doc_slug("Design Order_v2.txt") == "design-order-v2"
    # Marks that are not letters carry nothing a reader needs, so nothing is added for them.
    assert slug_of("report（final）.md") == "report-final"


def test_a_name_in_another_script_ends_in_a_code_of_the_whole_name():
    order, payment = slug_of("订单服务设计文档.pdf"), slug_of("支付网关方案.pdf")
    assert re.fullmatch(r"doc-[0-9a-f]{8}", order) and re.fullmatch(r"doc-[0-9a-f]{8}", payment)
    assert order != payment
    # The same name gives the same slug, so that uploading a file again replaces its document.
    assert slug_of("订单服务设计文档.pdf") == order


def test_what_a_name_keeps_of_the_alphabet_stays_in_front():
    assert re.fullmatch(r"v2-[0-9a-f]{8}", slug_of("订单服务-v2.md"))
    assert re.fullmatch(r"2024-[0-9a-f]{8}", slug_of("2024年订单.md"))
    assert re.fullmatch(r"api-[0-9a-f]{8}", slug_of("API 设计说明.md"))


def test_one_name_written_two_ways_gives_one_slug():
    # A Mac may hand a file name in either Unicode form.
    composed, decomposed = (unicodedata.normalize(form, "café-design.md") for form in ("NFC", "NFD"))
    assert composed != decomposed
    assert slug_of(composed) == slug_of(decomposed)


def test_every_name_gives_a_slug_the_manifest_accepts():
    for name in ("订单服务设计文档.pdf", "订单服务-v2.md", "2024年订单.md", "report（final）.md", "📈.md", "….md"):
        assert HELD.fullmatch(slug_of(name)), name


def test_files_named_in_chinese_are_converted_apart(tmp_path):
    raw, docs = tmp_path / "raw", tmp_path / "docs"
    names = ("订单服务设计文档.md", "支付网关方案.md", "订单服务-v2.md")
    raw.mkdir()
    for name in names:
        (raw / name).write_text("# 标题\n正文\n", encoding="utf-8")
    written = preprocess.preprocess_dir(raw, docs)
    assert sorted(p.name for p in written) == sorted(slug_of(name) + ".txt" for name in names)
    assert preprocess.local_sources(docs) == {slug_of(name): name for name in names}


def test_a_file_converted_before_keeps_the_name_its_document_was_given(tmp_path):
    raw, docs = tmp_path / "raw", tmp_path / "docs"
    raw.mkdir()
    docs.mkdir()
    (raw / "订单服务设计文档.md").write_text("# 订单\n", encoding="utf-8")
    # Converted when every such name came down to "doc".
    header = "[SOURCE: 订单服务设计文档.md | type: md | as-of: unknown]"
    (docs / "doc.txt").write_text(header + "\n\n# 订单\n", encoding="utf-8")
    written = preprocess.preprocess_dir(raw, docs)
    assert [p.name for p in written] == ["doc.txt"]
    assert [p.name for p in docs.iterdir()] == ["doc.txt"]
    assert (docs / "doc.txt").read_text(encoding="utf-8").startswith(header)


def test_a_synced_document_is_not_taken_for_a_local_one(tmp_path):
    (tmp_path / "fs-abc.txt").write_text("[SOURCE: 订单服务 | provider: feishu | slug: fs-abc | rev: 1]\n\n正文\n",
                                         encoding="utf-8")
    (tmp_path / "doc-1a2b3c4d.txt").write_text(
        "[SOURCE: 订单服务.md | type: md | as-of: 2026-04-01 | pictures: 1 transcribed, 0 skipped]\n\n正文\n",
        encoding="utf-8")
    assert preprocess.local_sources(tmp_path) == {"doc-1a2b3c4d": "订单服务.md"}


def upload(api, name, text):
    return api.post("/api/docs/upload", files={"file": (name, text.encode("utf-8"), "text/markdown")})


@pytest.mark.asyncio
async def test_uploads_named_in_chinese_do_not_collide(tmp_path):
    app = service(tmp_path, None)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        first = await upload(api, "订单服务设计文档.md", "# 订单\n")
        second = await upload(api, "支付网关方案.md", "# 支付\n")
        assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
        order, payment = first.json()["doc_slug"], second.json()["doc_slug"]
        assert order.startswith("doc-") and payment.startswith("doc-") and order != payment
        listed = {doc["doc_slug"]: doc for doc in (await api.get("/api/docs")).json()}
        assert listed[order]["title"] == "订单服务设计文档.md"
        assert listed[payment]["title"] == "支付网关方案.md"
        # The same file again replaces its document.
        again = await upload(api, "订单服务设计文档.md", "# 订单（第二版）\n")
        assert again.json()["doc_slug"] == order
        docs = tmp_path / "ws" / "data_room" / "docs"
        assert sorted(p.stem for p in docs.glob("*.txt")) == sorted([order, payment])
        assert (docs / f"{order}.txt").read_text(encoding="utf-8").rstrip().endswith("# 订单（第二版）")


@pytest.mark.asyncio
async def test_a_file_converted_under_the_old_rule_is_replaced_not_doubled(tmp_path):
    workspace = tmp_path / "ws"
    docs, raw = workspace / "data_room" / "docs", workspace / "raw"
    docs.mkdir(parents=True)
    raw.mkdir(parents=True)
    # Converted when every such name came down to "doc".
    header = "[SOURCE: 订单服务设计文档.md | type: md | as-of: unknown]"
    (docs / "doc.txt").write_text(header + "\n\n# 订单\n", encoding="utf-8")
    (raw / "订单服务设计文档.md").write_text("# 订单\n", encoding="utf-8")
    app = service(tmp_path, None)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        sent = await upload(api, "订单服务设计文档.md", "# 订单（第二版）\n")
        assert sent.status_code == 200, sent.text
        assert sent.json()["doc_slug"] == "doc"
        assert [p.name for p in docs.glob("*.txt")] == ["doc.txt"]
        assert (docs / "doc.txt").read_text(encoding="utf-8").rstrip().endswith("# 订单（第二版）")


@pytest.mark.asyncio
async def test_another_file_that_wants_an_existing_name_is_refused(tmp_path):
    app = service(tmp_path, None)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        assert (await upload(api, "订单服务设计文档.md", "# 订单\n")).is_success
        # The slug is made from the name without its extension, so this file would share it.
        refused = await upload(api, "订单服务设计文档.pdf", "not really a pdf")
        assert refused.status_code == 409 and "same slug" in refused.text, refused.text


@pytest.mark.asyncio
async def test_a_citation_names_the_file_it_came_from(tmp_path):
    async with session(tmp_path, ScriptedLLM()) as api:
        page = (await api.get("/api/wiki/page/entities/acme.md")).json()
        assert [(s["doc_slug"], s["title"]) for s in page["sources"]] == [("doc-a", "doc-a.md")]
        asked = await api.post("/api/query", json={"question": "Acme?"})
        answer = [event for event in frames(asked.text) if event["type"] == "answer"][0]
        # A citation of a document that was never uploaded still comes back as it was written.
        assert [(s["doc_slug"], s["title"]) for s in answer["sources"]] == [
            ("doc-a", "doc-a.md"), ("doc-b", "doc-b")]


@pytest.mark.asyncio
async def test_a_local_document_can_be_deleted(tmp_path):
    app = service(tmp_path, None)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        slug = (await upload(api, "订单服务设计文档.md", "# 订单\n")).json()["doc_slug"]
        workspace = tmp_path / "ws"
        assert (workspace / "raw" / "订单服务设计文档.md").is_file()
        assert (await api.delete(f"/api/docs/{slug}")).is_success
        assert not (workspace / "raw" / "订单服务设计文档.md").exists()
        assert not (workspace / "data_room" / "docs" / f"{slug}.txt").exists()
        assert (await api.get("/api/docs")).json() == []
        assert (await api.delete(f"/api/docs/{slug}")).status_code == 404


@pytest.mark.asyncio
async def test_a_synced_document_is_not_deleted_here(tmp_path):
    room = tmp_path / "ws" / "data_room"
    (room / "docs").mkdir(parents=True)
    (room / "docs" / "fs-doca.txt").write_text("[SOURCE: DocA | provider: feishu | slug: fs-doca | rev: 1]\n\n正文\n",
                                               encoding="utf-8")
    (room / "manifest.json").write_text(json.dumps({"doca": {"doc_slug": "fs-doca", "provider": "feishu", "title": "DocA"}}),
                                        encoding="utf-8")
    app = service(tmp_path, None)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        refused = await api.delete("/api/docs/fs-doca")
        assert refused.status_code == 409, refused.text
        assert (room / "docs" / "fs-doca.txt").is_file()


@pytest.mark.asyncio
async def test_the_next_incremental_build_sees_a_deleted_document(tmp_path):
    # A build diffs the corpus against the snapshot of the version it published.
    async with session(tmp_path, ScriptedLLM()) as api:
        slug = (await upload(api, "订单服务设计文档.md", "# 订单\n")).json()["doc_slug"]
        live = tmp_path / "ws" / "data_room" / "docs"
        published = next((tmp_path / "ws" / "runs").glob("*/stage/data_room")) / "docs"
        # As that snapshot would be after a build that took the document in.
        (published / f"{slug}.txt").write_bytes((live / f"{slug}.txt").read_bytes())
        assert doc_changes(live, published)["deleted"] == []
        assert (await api.delete(f"/api/docs/{slug}")).is_success
        assert doc_changes(live, published) == {"added": [], "modified": [], "deleted": [slug]}


@pytest.mark.asyncio
async def test_the_page_is_told_what_the_next_incremental_build_will_do(tmp_path):
    async with session(tmp_path, ScriptedLLM()) as api:
        # Built and published: nothing is waiting.
        assert (await api.get("/api/corpus/changes")).json() == {"added": [], "modified": [], "deleted": [], "titles": {}}
        added = (await upload(api, "订单服务设计文档.md", "# 订单\n")).json()["doc_slug"]
        assert (await api.get("/api/corpus/changes")).json() == {
            "added": [added], "modified": [], "deleted": [], "titles": {added: "订单服务设计文档.md"}}
        (await upload(api, "doc-a.md", "design, second edition\n"))
        changed = (await api.get("/api/corpus/changes")).json()
        assert changed["added"] == [added] and changed["modified"] == ["doc-a"]
        assert (await api.delete(f"/api/docs/{added}")).is_success
        # It never reached the wiki, so there is nothing of it to clear.
        assert (await api.get("/api/corpus/changes")).json() == {
            "added": [], "modified": ["doc-a"], "deleted": [], "titles": {"doc-a": "doc-a.md"}}
        assert (await api.delete("/api/docs/doc-a")).is_success
        assert (await api.get("/api/corpus/changes")).json() == {
            "added": [], "modified": [], "deleted": ["doc-a"], "titles": {"doc-a": "doc-a.md"}}


@pytest.mark.asyncio
async def test_before_anything_is_published_every_document_is_still_to_be_taken_in(tmp_path):
    app = service(tmp_path, None)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        assert (await upload(api, "订单服务设计文档.md", "# 订单\n")).is_success
        changes = (await api.get("/api/corpus/changes")).json()
        assert changes["added"] == [slug_of("订单服务设计文档.md")] and not changes["deleted"]
