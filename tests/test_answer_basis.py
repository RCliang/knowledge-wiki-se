"""What an answer was said from, kept with it: the snapshot of knowledge and decisions, and the
issues on the pages the answer names. The page's event and an agent's ticket carry the same basis,
so one can be checked against the other; a ticket read again tells the same, whatever was decided
since; and a decision gone stale is never among those in force. The model here is scripted: what a
real model makes of the prompt is not measured by this file."""
import asyncio
import contextlib
import shutil
from pathlib import Path

import httpx
import pytest
import yaml

from kwiki import audit, lint, prompts
from kwiki.config import Config, load_config
from kwiki.mcp import Questions, told
from kwiki.server import create_app
from test_mcp import OPERATE, READ, Caller
from test_question_answering import Linked, Recorder, frames

DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"
THE_PAGE = "entities/order-service.md"
TOKEN = "reviewer-token-0123456789"
SCOPE = "普通订单"


def library(tmp_path, model):
    """A service on a copy of the demo library, `/mcp` open, its two documented conflicts undecided."""
    for name in ("wiki", "data_room"):
        shutil.copytree(DEMO / name, tmp_path / "kb" / name, ignore=shutil.ignore_patterns(".git"))
    settings = tmp_path / "cfg.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "kb"), "mcp_token": READ,
                                        "mcp_operate_token": OPERATE}), encoding="utf-8", newline="\n")
    return create_app(settings, client_factory=lambda _: model), Config(workspace=tmp_path / "kb")


@contextlib.asynccontextmanager
async def running(app):
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        yield api


@pytest.fixture
def reviewer(monkeypatch):
    monkeypatch.setenv("KW_AUDIT_TOKENS", '{"reviewer": "%s"}' % TOKEN)


async def decide(api, conclusion="采用30分钟"):
    """A ruling on the first issue, sent the way the review page sends it."""
    found = (await api.get("/api/wiki/search", params={"q": "order.close_timeout_sec"})).json()
    issue, = {ref["issue_ids"][0] for ref in found["rule_refs"]}
    rule = (await api.get(f"/api/wiki/rules/{issue}")).json()
    body = dict(revision=rule["snapshot"]["knowledge_revision"], seq=rule["seq"], evidence_hash=rule["evidence_hash"],
                status="resolved", conclusion=conclusion, reason="评审", scope=SCOPE)
    assert (await api.post(f"/api/wiki/conflicts/{issue}/events", json=body,
                           headers={"Authorization": f"Bearer {TOKEN}"})).status_code == 200
    return issue


@pytest.mark.asyncio
async def test_the_event_and_the_ticket_carry_the_same_basis_and_a_ticket_never_moves(tmp_path, reviewer):
    model = Linked(f"见 [[{THE_PAGE}]]")
    app, cfg = library(tmp_path, model)
    async with running(app) as api:
        caller = Caller(api, READ)
        issue = await decide(api)
        # An answer from now on is said from the view with that ruling in force.
        _, asked = await caller.tool("ask_question", question="first")
        refused, first = await caller.tool("get_answer", question_id=asked["question_id"])
        assert not refused and first["state"] == "done"
        assert set(first["snapshot"]) == {"knowledge_revision", "decision_seq", "effective_decision_digest", "verification_status"}
        assert (first["snapshot"]["decision_seq"], first["pages"]) == (1, [THE_PAGE])
        settled, = first["decisions"]
        assert settled["issue_id"] == issue and settled["current_decision"]["conclusion"] == "采用30分钟"
        assert (settled["status"], settled["active"], settled["stale"], settled["evidence_status"]) == (
            "resolved", True, False, "pending")
        assert settled["decision"].get("historical") is None
        assert first["conflicts"] == []  # the other issue is not on the page the answer names
        assert (first["knowledge_revision"], first["decision_version"], first["verification_status"]) == (
            first["snapshot"]["knowledge_revision"], first["snapshot"]["effective_decision_digest"], "pending")
        assert first["build_run_id"] is None  # a library with no run behind it
        # The page's own reading of the rule, asked now, names the same basis.
        rule = (await api.get(f"/api/wiki/rules/{issue}", params={"scope": SCOPE})).json()
        assert rule["snapshot"] == first["snapshot"]
        web = frames((await api.post("/api/query", json={"question": "by the page"})).text)[-1]
        assert web["snapshot"] == first["snapshot"] and web["decisions"] == first["decisions"]
        assert all(web[key] == first[key] for key in ("knowledge_revision", "decision_version", "verification_status",
                                                     "conflicts", "pages", "build_run_id"))
        # `sources` stays the short list it always was; where the evidence is written is told apart.
        assert all(set(source) == {"doc_slug", "title", "url"} for source in first["sources"])
        assert [(s["doc_slug"], s["source_line"], s["approximate"]) for s in first["source_details"]] == [
            ("prd-order-v2", 9, True), ("design-order-v2", 15, True)]
        assert "30 分钟" in first["source_details"][0]["quote"] and "order.close_timeout_sec=900" in first["source_details"][1]["quote"]
        # A ruling replaced while the ticket is kept: read again, the ticket says what it said.
        assert (await decide(api, conclusion="采用25分钟")) == issue
        refused, again = await caller.tool("get_answer", question_id=asked["question_id"])
        assert not refused and again == first
        _, later = await caller.tool("ask_question", question="second")
        refused, second = await caller.tool("get_answer", question_id=later["question_id"])
        assert second["snapshot"]["decision_seq"] == 2 and second["snapshot"]["effective_decision_digest"] != first["snapshot"]["effective_decision_digest"]
        assert second["decisions"][0]["current_decision"]["conclusion"] == "采用25分钟"
        assert second["snapshot"]["knowledge_revision"] == first["snapshot"]["knowledge_revision"]


@pytest.mark.asyncio
async def test_an_answer_going_on_keeps_its_basis_while_a_decision_lands(tmp_path, reviewer):
    model = Linked(f"见 [[{THE_PAGE}]]")
    app, cfg = library(tmp_path, model)
    async with running(app) as api:
        caller = Caller(api, READ)
        _, asked = await caller.tool("ask_question", question="slow one")
        await asyncio.wait_for(model.entered.wait(), 30)
        issue = await decide(api)
        model.release.set()
        refused, slow = await caller.tool("get_answer", question_id=asked["question_id"])
        assert not refused and slow["state"] == "done"
        # Said from the view it was pinned to: nothing decided, the issue among the conflicts.
        assert slow["snapshot"]["decision_seq"] == 0 and slow["decisions"] == []
        pending, = slow["conflicts"]
        assert (pending["issue_id"], pending["status"], pending["current_decision"], pending["stale"]) == (
            issue, "open", None, False)
        assert "decision" not in pending  # nothing on record for it at that time
        _, asked = await caller.tool("ask_question", question="next")
        refused, after = await caller.tool("get_answer", question_id=asked["question_id"])
        assert after["snapshot"]["decision_seq"] == 1 and [d["issue_id"] for d in after["decisions"]] == [issue]


@pytest.mark.asyncio
async def test_once_the_evidence_moves_no_ruling_is_in_force_and_the_copy_says_review(tmp_path, reviewer):
    model = Linked(f"见 [[{THE_PAGE}]]")
    app, cfg = library(tmp_path, model)
    async with running(app) as api:
        caller = Caller(api, READ)
        issue = await decide(api)
        page = cfg.wiki_dir / THE_PAGE
        page.write_text(page.read_text(encoding="utf-8").replace("=900", "=1200"), encoding="utf-8", newline="\n")
        _, asked = await caller.tool("ask_question", question="after the change")
        refused, after = await caller.tool("get_answer", question_id=asked["question_id"])
        assert after["decisions"] == [] and after["snapshot"]["effective_decision_digest"] == audit.digest([])
        stale, = after["conflicts"]
        assert (stale["issue_id"], stale["stale"], stale["current_decision"], stale["status"]) == (issue, True, None, "open")
        assert stale["decision"]["historical"] is True and stale["decision"]["conclusion"] == "采用30分钟"  # as history
        assert (stale["decision"]["scope"], stale["evidence_status"]) == (SCOPE, "pending")
        # The copy the model reads marks the line for review by its state alone: no old value to adopt.
        pinned = audit.pin_view(cfg, tmp_path / "pinned", audit.events(cfg))
        line = next(text for text in pinned.pages[THE_PAGE].splitlines() if "CONFLICT:" in text)
        assert "[裁决待复核]" in line and '"status": "stale"' in line and "采用30分钟" not in line and "[人工裁决]" not in line
        assert pinned.decisions == [] and [c["issue_id"] for c in pinned.conflicts if c["stale"]] == [issue]
        assert "[裁决待复核]" not in page.read_text(encoding="utf-8")  # the published page is as it was written
        # An issue gone altogether is not told as a conflict of the page any more.
        for name in (THE_PAGE, "escalations.md"):
            path = cfg.wiki_dir / name
            path.write_text("\n".join(l for l in path.read_text(encoding="utf-8").split("\n")
                                      if "order.close_timeout_sec" not in l), encoding="utf-8", newline="\n")
        _, asked = await caller.tool("ask_question", question="after it is gone")
        refused, gone = await caller.tool("get_answer", question_id=asked["question_id"])
        assert gone["pages"] == [THE_PAGE] and gone["decisions"] == [] and gone["conflicts"] == []


def test_a_ticket_from_an_event_without_a_basis_tells_nothing_it_does_not_know():
    async def answer(question, history):
        yield {"type": "answer", "status": "ok", "text": "an answer", "pages": ["entities/a.md"],
               "sources": [{"doc_slug": "a", "title": "A", "url": None}], "usage": {"seconds": 1}}

    async def main():
        questions = Questions(answer)
        ticket = questions.ask("q", [])
        await ticket.settled.wait()
        shown = await questions.get(ticket.id)
        assert shown["state"] == "done" and shown["sources"] == [{"doc_slug": "a", "title": "A", "url": None}]
        assert shown["source_details"] == [] and "snapshot" not in shown and "conflicts" not in shown
        assert told(ticket) == shown

    asyncio.run(main())


def test_the_prompt_asks_for_what_is_missing_in_the_three_cases(tmp_path):
    """The model is told to say what is missing when the scope is unclear, the evidence moved, or
    the question is about production — under a domain profile as without one."""
    plain = prompts.load("qa_system")
    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: personal\n", encoding="utf-8")
    profiled = prompts.resolve_prompts(load_config(path, env={})).load("qa_system")
    for body in (plain, profiled):
        for word in ("scope", "[裁决待复核]", "生产"):
            assert word in body
        assert "不要采用旧值" in body or "不采用旧值" in body
    assert "研发技术知识库" in plain and "研发技术知识库" not in profiled


@pytest.mark.asyncio
async def test_the_scripted_analyst_is_shown_that_prompt_and_never_a_stale_ruling(tmp_path, reviewer):
    model = Recorder()
    app, cfg = library(tmp_path, model)
    async with running(app) as api:
        issue = await decide(api)
        page = cfg.wiki_dir / THE_PAGE
        page.write_text(page.read_text(encoding="utf-8").replace("=900", "=1200"), encoding="utf-8", newline="\n")
        response = await api.post("/api/query", json={"question": "the timeout?"})
        answer = frames(response.text)[-1]
        assert answer["status"] == "failed"  # the scripted endpoint is unreachable: nothing was answered
        system, = [message["content"] for message in model.questions[0] if message["role"] == "system"]
        assert "[裁决待复核]" in system and "生产" in system and "scope" in system
