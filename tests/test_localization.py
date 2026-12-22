"""What a reader of either language is shown: the name beside each error the service gives, a
domain's built-in defaults in the reader's language, the pre-built samples each read through its
own address, and the fixed phrase that says the wiki holds nothing on a question."""
import asyncio
import contextlib
import json
import re
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from kwiki import browse, preview
from kwiki.config import Config, load_config
from kwiki.discovery import DiscoveryResponseError, SampleDoc, _response_payload, propose
from kwiki.errors import CodedError, Refused
from kwiki.profiles import catalog, display_of, language_of, load_profile
from kwiki.query import unanswered
from kwiki.server import create_app
from kwiki.setup import model_failure

EXAMPLES = __import__("pathlib").Path(__file__).resolve().parents[1] / "examples"


@contextlib.asynccontextmanager
async def started(config, **kwargs):
    app = create_app(config, **kwargs)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as api:
        yield api


# --- errors ----------------------------------------------------------------------------------------


def test_a_named_failure_keeps_its_message_and_carries_its_name():
    error = Refused(409, "preview.stale", "inputs changed; preview again")
    assert str(error) == "inputs changed; preview again"  # what a client that reads no further sees
    assert (error.status, error.code, error.params) == (409, "preview.stale", {})
    assert error.payload() == {"detail": "inputs changed; preview again", "code": "preview.stale", "params": {}}
    assert isinstance(error, ValueError)  # the command line and the tools catch it as they always did
    assert Refused(422, "doc.exists", "slug already exists", slug="a").with_status(409).params == {"slug": "a"}
    assert CodedError("write.busy").status == 400


@pytest.mark.asyncio
async def test_a_refusal_is_answered_with_its_message_as_before_and_its_name_beside_it(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\n")
    app = create_app(config)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://elsewhere") as api:
        refusal = await api.get("/api/setup/model")
    assert refusal.status_code == 401
    assert refusal.json() == {"detail": "需要维护者令牌：在部署环境设置 KW_ADMIN_TOKEN，或在本机访问",
                              "code": "auth.maintainer_required", "params": {}}


@pytest.mark.asyncio
async def test_a_refusal_raised_on_the_way_keeps_the_status_and_name_it_was_given(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\nbatch_tokens: 60\n")
    async with started(config) as api:
        config.write_text("batch_tokens: [60\n", encoding="utf-8")  # broken by hand, after it was read once
        unreadable = await api.get("/api/config")
        assert (unreadable.status_code, unreadable.json()["code"]) == (409, "yaml.invalid")
        # Saving is refused for the same reason, with the same status: the file on the server is what
        # is wrong, not the text sent — which the page says from the code.
        saved_over = await api.put("/api/config", json={"text": "batch_tokens: 60\n"})
        assert (saved_over.status_code, saved_over.json()["code"]) == (409, "yaml.invalid")
        assert "on the server is not valid YAML" in saved_over.json()["detail"]
        assert config.read_text(encoding="utf-8") == "batch_tokens: [60\n"  # and nothing was written over it


@pytest.mark.asyncio
async def test_the_setup_wizard_refusals_are_named(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\n")
    async with started(config) as api:
        bad_endpoint = await api.post("/api/setup/model", json={"base_url": "ftp://model", "model": "m"})
        assert (bad_endpoint.status_code, bad_endpoint.json()["code"]) == (422, "model.endpoint_invalid")
        draft = (await api.post("/api/profile/drafts", json={"profile_id": "general", "version": 1})).json()
        url = f"/api/profile/drafts/{draft['draft_id']}"
        stale = await api.put(url, json={"revision": 9, "profile": draft["profile"]})
        assert (stale.status_code, stale.json()["code"]) == (409, "draft.revision_changed")
        # Nothing imported yet: the preview names each reason, and a build asked for all the same is refused by name.
        preview = (await api.post(url + "/preview", json={"revision": 1})).json()
        assert preview["blockers"] == ["没有可用于构建的资料"]
        assert [(item["code"], item["params"]) for item in preview["blocker_codes"]] == [("blocker.no_documents", {})]
        blocked = await api.post(url + "/apply", json={"revision": 1, "preview_id": preview["preview_id"],
                                                       "idempotency_key": "one"})
        assert blocked.status_code == 422
        assert blocked.json()["code"] == "preview.blocked"
        assert blocked.json()["params"]["blockers"] == ["blocker.no_documents"]
        no_documents = await api.post(url + "/discover", json={"revision": 1})
        assert (no_documents.status_code, no_documents.json()["code"]) == (422, "discovery.no_documents")


@pytest.mark.asyncio
async def test_why_the_model_check_failed_is_named(tmp_path):
    class APIConnectionError(Exception):
        pass

    def unreachable(model):
        raise APIConnectionError("refused")

    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\n")
    async with started(config, client_factory=unreachable) as api:
        check = (await api.post("/api/setup/check")).json()
    assert (check["text"], check["tools"], check["error_code"]) == ("failed", "unknown", "model.unreachable")
    assert "模型请求未成功" in check["error"]  # the message, for a client that reads no further


def test_the_ways_a_model_request_fails_are_named():
    class Unauthorized(Exception):
        status_code = 401

    class NotFound(Exception):
        status_code = 404

    class APITimeoutError(Exception):
        pass

    class APIConnectionError(Exception):
        pass

    assert model_failure(Unauthorized()) == "model.auth"
    assert model_failure(NotFound()) == "model.not_found"
    assert model_failure(APITimeoutError()) == "model.timeout"
    assert model_failure(TimeoutError("timed out")) == "model.timeout"
    assert model_failure(APIConnectionError()) == "model.unreachable"
    assert model_failure(TypeError("json mode")) == "model.request_failed"


def test_the_ways_a_recommendation_fails_are_named():
    def choice(reason, content):
        return SimpleNamespace(finish_reason=reason, message=SimpleNamespace(content=content))

    with pytest.raises(DiscoveryResponseError) as cut:
        _response_payload(choice("length", ""))
    assert cut.value.code == "discovery.truncated"
    with pytest.raises(DiscoveryResponseError) as cut:
        _response_payload(choice("stop", ""))
    assert cut.value.code == "discovery.empty_response"
    with pytest.raises(DiscoveryResponseError) as cut:
        _response_payload(choice("stop", "not a recommendation at all"))
    assert cut.value.code == "discovery.invalid_json"


@pytest.mark.asyncio
async def test_the_recommendation_is_asked_for_in_the_language_the_wiki_is_built_in():
    seen = []

    async def create(**kwargs):
        seen.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(
            content='{"entity_types":{},"relations":{},"evidence":[]}'))], usage=None)

    client = lambda _: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    for language, asked in (("zh", "推荐最多"), ("en", "recommend at most 8 additional entity types")):
        await propose(replace(Config(), language=language), load_profile("general"), [SampleDoc("a", "Some text")], client)
        assert asked in seen[-1]["messages"][0]["content"]


WEB = __import__("pathlib").Path(__file__).resolve().parents[1] / "web" / "src" / "i18n" / "messages"
# The families of codes the service names; what it names with them is looked up by the page.
FAMILIES = ("auth", "config", "write", "sync", "draft", "discovery", "model", "yaml", "preview", "audit", "wiki",
            "answer", "notification", "channel", "mcp", "doc", "build", "blocker", "sample")
NOT_CODES = {"config.yaml"}  # a file the service reads, not a code


def codes_the_service_names():
    found = set()
    for source in sorted((EXAMPLES.parent / "kwiki").glob("*.py")):
        text = source.read_text(encoding="utf-8")
        for named in re.findall(r"""["']((?:%s)\.[a-z_]+)["']""" % "|".join(FAMILIES), text):
            found.add(named)
    return found - NOT_CODES


def copy_of(language):
    """Every message of a language's error catalog, by its dotted key: the catalog is written as one
    object literal, one key a line, closed by a line that holds only a brace."""
    keys, path = set(), []
    for line in (WEB / language / "errors.ts").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped in ("},", "}"):
            path.pop()
        elif re.fullmatch(r"[a-z_]+: \{", stripped):
            path.append(stripped[:-3])
        elif re.match(r"[a-z_]+: ['\"`]", stripped):
            keys.add(".".join(path + [stripped.split(":")[0]]))
    return keys


def test_every_code_the_service_names_is_said_in_both_languages():
    named = codes_the_service_names()
    assert {"preview.stale", "model.timeout", "blocker.no_documents"} <= named  # the search finds them
    for language in ("zh", "en"):
        missing = sorted(named - copy_of(language))
        assert not missing, f"{language} says nothing for {missing}"


@pytest.mark.asyncio
async def test_a_build_that_fails_where_the_service_names_it_keeps_the_name(tmp_path):
    from kwiki import browse
    from kwiki.builds import Builds
    from kwiki.publication import build_profile, corpus_digest, runtime_digest
    from kwiki.storage import read_json

    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\n")
    cfg = load_config(path, env={})
    cfg.docs_dir.mkdir(parents=True)
    (cfg.docs_dir / "a.txt").write_text("Old")
    spec = load_profile("personal")
    _, state = build_profile(cfg, spec)
    approval = {"base": browse.revision(cfg.wiki_dir), "corpus_digest": corpus_digest(cfg),
                "runtime_digest": runtime_digest(cfg), "fingerprint": state["fingerprint"]}
    (cfg.docs_dir / "a.txt").write_text("New")
    builds = Builds()
    run = await builds.start(cfg, "full", profile=spec, approval=approval)
    await builds.active
    job = read_json(cfg.runs_dir / run["run_id"] / "job.json")
    assert job["status"] == "failed" and job["error_code"] == "build.inputs_stale"
    assert job["error"].startswith("approved build inputs changed")  # the message, as it always was


# --- domains ---------------------------------------------------------------------------------------


def test_a_domains_defaults_are_shown_in_the_readers_language_by_stable_id():
    assert (language_of("en-US"), language_of("zh_CN"), language_of("fr"), language_of(None)) == ("en", "zh", None, None)
    shown = {item["id"]: item for item in catalog("en")}
    personal = shown["personal"]
    assert personal["title"] == "个人阅读"  # what is saved and built with does not change
    assert personal["display"]["title"] == "Personal reading"
    assert personal["display"]["entity_types"]["person"] == "Author, reviewer or note-taker"
    assert personal["display"]["examples"] == ["Which documents discuss the same topic?",
                                               "How does the author's view differ from my notes?"]
    assert list(personal["display"]["entity_types"]) == list(personal["entity_types"])
    assert shown["engineering"]["display"]["entity_types"]["api"] == "A core interface, external or between services"
    for item in catalog():
        assert "display" not in item  # not asked for a language: as it always was
    own = catalog("zh")[1]
    assert own["display"] == {"title": own["title"], "entity_types": own["entity_types"], "examples": own["examples"]}


def test_what_the_reader_wrote_is_shown_as_it_is():
    built_in = load_profile("personal")
    types = {**built_in.entity_types, "person": "People who leave reviews"}
    edited = load_profile("personal").model_copy(update={
        "title": "My reading", "entity_types": types, "examples": ["Who wrote this?"],
        "rules": ["Keep who said what."]})
    shown = display_of(edited, "en")
    assert shown["title"] == "My reading"  # the reader's own title, not the built-in one's translation
    assert shown["entity_types"]["person"] == "People who leave reviews"  # what the reader wrote
    assert shown["entity_types"]["work"] == "A work of its own"  # a default left as it was
    assert shown["examples"] == ["Who wrote this?"]


@pytest.mark.asyncio
async def test_the_api_shows_a_domain_in_the_language_asked_for(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\nprofile: personal\n")
    async with started(config) as api:
        assert "display" not in (await api.get("/api/profiles")).json()[1]
        english = (await api.get("/api/profiles?lang=en-GB")).json()[1]["display"]
        assert english["title"] == "Personal reading"
        status = (await api.get("/api/profile?lang=en")).json()
        assert status["configured"]["title"] == "个人阅读"
        assert status["configured"]["display"]["title"] == "Personal reading"
        assert status["demo"] is False


# --- the samples -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_each_sample_is_read_through_its_own_address(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\n")
    async with started(config) as api:
        reading = (await api.get("/api/demo/reading/wiki/tree")).json()
        assert reading["count"] == len(list((EXAMPLES / "reading_workspace/wiki").rglob("*.md")))
        page = (await api.get("/api/demo/reading/wiki/page/entities/the-starlit-practice.md")).json()
        assert page["frontmatter"]["metadata"]["type"] == "work"
        assert [source["title"] for source in page["sources"]] == [
            "The Starlit Practice (sample book)", "The Craft Notebook, episode 41"]
        source = (await api.get("/api/demo/reading/docs/starlit-practice-book")).json()
        assert source["text"].startswith("[SOURCE: The Starlit Practice (sample book)")
        graph = (await api.get("/api/demo/reading/wiki/graph?center=entities/the-starlit-practice.md&hops=1")).json()
        assert {"entities/mara-ellis.md", "entities/practice-length.md", "entities/notes-april-2025.md"} <= {
            node["id"] for node in graph["nodes"]}
        hits = (await api.get("/api/demo/reading/wiki/search?q=practice%20log")).json()
        assert "entities/practice-log.md" in {hit["path"] for hit in hits["hits"]}
        # The engineering sample: by name, and by the address the page always read.
        assert (await api.get("/api/demo/engineering/wiki/tree")).json() == (await api.get("/api/demo/wiki/tree")).json()
        assert (await api.get("/api/demo/docs/prd-order-v2")).status_code == 200
        # The knowledge space of each sample is read from that sample's own wiki.
        space = (await api.get("/api/demo/reading/overview?lang=en")).json()
        assert space["entity_count"] == 9 and "entities/the-starlit-practice.md" in {page["path"] for page in space["entries"]}
        assert (await api.get("/api/demo/engineering/overview")).json() == (await api.get("/api/demo/overview")).json()
        assert (await api.get("/api/demo/engineering/overview")).json()["entity_count"] == 4
        # The types of a sample are named as its domain names them, in the language asked for.
        assert space["type_names"] == {"topic": "Topic or concept", "person": "Author, reviewer or note-taker",
                                         "work": "A work of its own", "note": "A note of its own"}
        assert (await api.get("/api/demo/engineering/overview?lang=zh")).json()["type_names"]["service"].startswith("独立部署")
        # One sample never serves another's documents, and a sample that is not there is refused by name.
        assert (await api.get("/api/demo/reading/docs/prd-order-v2")).status_code == 404
        assert (await api.get("/api/demo/engineering/docs/starlit-practice-book")).status_code == 404
        missing = await api.get("/api/demo/nowhere/wiki/tree")
        assert (missing.status_code, missing.json()["code"]) == (404, "sample.unknown")


@pytest.mark.asyncio
async def test_each_sample_replays_its_own_draft_from_its_own_documents(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(f"workspace: {tmp_path}/ws\n")
    async with started(config) as api:  # whichever knowledge base the service runs
        report = (await api.get("/api/demo/reading/audits/replay")).json()
        missing = await api.get("/api/demo/nowhere/audits/replay")
    assert (missing.status_code, missing.json()["code"]) == (404, "sample.unknown")
    assert (report["mode"], report["decision_version"], report["checked"], report["skipped"]) == ("replay", 0, 3, 0)
    assert report["sample"].splitlines() == [row["claim"] for row in report["rows"]]  # the draft, as the page shows it
    assert [row["kind"] for row in report["rows"]] == ["new", "existing", "consistent"]
    assert [source["doc_slug"] for source in report["rows"][1]["sources"]] == [
        "starlit-practice-book", "atlas-weekly-review"]  # both sides of the dispute
    # Every quote is the line it names, in a document of that sample; and the report is in English.
    docs = EXAMPLES / "reading_workspace/data_room/docs"
    for row in report["rows"]:
        for source in row["sources"]:
            lines = (docs / f"{source['doc_slug']}.txt").read_text(encoding="utf-8").splitlines()
            assert lines[source["source_line"] - 1] == source["quote"]
    assert not re.search(r"[\u3400-\u9fff\uff00-\uffef]", json.dumps(report, ensure_ascii=False))


@pytest.mark.asyncio
async def test_the_engineering_sample_replays_the_same_report_under_either_address():
    async with started(EXAMPLES / "demo_config.yaml") as api:
        by_name = (await api.get("/api/demo/engineering/audits/replay")).json()
        by_address = (await api.post("/api/audits/preview", json={"text": preview.SAMPLE, "replay": True})).json()
        # A live check names what the service itself says of a passage, for a page in either language.
        live = (await api.post("/api/audits/preview", json={"text": preview.SAMPLE, "retrieve_only": True})).json()
        nothing = await api.post("/api/audits/preview", json={"text": "# Only a heading\n\n。\n"})
    assert by_name["rows"] == by_address["rows"] and by_name["sample"] == preview.SAMPLE
    assert live["mode"] == "retrieval"
    assert live["rows"] and {row["reason_code"] for row in live["rows"]} <= {"audit.unjudged", "audit.no_evidence"}
    assert all("context" not in row for row in live["rows"])  # what went to the model is not sent back
    assert (nothing.status_code, nothing.json()["code"]) == (400, "audit.draft_empty")


def test_a_sample_whose_source_text_has_moved_says_so_by_name(tmp_path):
    room = tmp_path / "data_room"
    (room / "docs").mkdir(parents=True)
    (room / "docs" / "starlit-practice-book.txt").write_text("Nothing of the sample is here any more.\n", encoding="utf-8")
    with pytest.raises(CodedError) as raised:
        preview.replay(room, {}, None, "reading")
    assert raised.value.code == "audit.sample_changed"


def test_the_reading_sample_is_a_wiki_that_lints():
    from kwiki import lint
    files = lint.load_wiki(EXAMPLES / "reading_workspace/wiki")
    types = {page["entity_type"] for page in browse.tree(files)["groups"][1]["pages"]}
    assert types == {"work", "person", "topic", "note"}  # the personal domain's types, and no other
    assert not lint.blocking_findings(lint.wiki_lint(files, allowed_entity_types=frozenset(types)))
    assert browse.conflicts(files, {})["count"] == 2  # the one disagreement, on its page and in the escalations


# --- the phrase that says the wiki holds nothing ---------------------------------------------------


@pytest.mark.parametrize("answer, holds_nothing", [
    ("知识库中未收录：这份知识库里没有提到它。", True),
    ("**知识库中未收录（Not in the wiki）**。需要补充接口文档。", True),
    ("Not in the wiki: the notes do not say how long a session should be.", True),
    ("**Not in the wiki.** Bring the interview next time.", True),
    ("not in the wiki", True),
    ("The wiki holds no figure for daily practice.", False),
    ("Not in the least: the book says fifteen minutes.", False),
    ("The book says 15 minutes. Not in the wiki is how an answer to another question begins.", False),
    ("", False),
])
def test_the_fixed_phrase_that_says_the_wiki_holds_nothing(answer, holds_nothing):
    assert unanswered(answer) is holds_nothing


def test_the_mcp_tools_call_an_answer_in_either_language_unanswered():
    from kwiki.mcp import Questions

    async def answer(question, history):
        yield {"type": "answer", "status": "ok",
               "text": "Not in the wiki: nothing here says who reviewed the book."}

    async def main():
        questions = Questions(answer)
        ticket = questions.ask("q", [])
        shown = await questions.get(ticket.id, wait=5)
        assert (shown["state"], shown["unanswered"]) == ("done", True)

    asyncio.run(main())
