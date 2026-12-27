"""MCP: the knowledge base as tools at /mcp. Who gets in with which token, what the tools give, a
question asked and its answer taken, and the SDK's own client answered over HTTP."""
import asyncio
import contextlib
import json
import logging
import threading
import time

import httpx
import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from kwiki.mcp import Questions
from kwiki.server import MASK

from test_pipeline_e2e import ScriptedLLM, _resp, the_question
from test_question_answering import Held, Recorder, service

READ, OPERATE = "read-token-0123456789", "operate-token-0123456789"
TOOLS = ["ask_question", "get_answer", "search_wiki", "read_wiki_page", "list_conflicts", "get_rule_context",
         "get_wiki_status", "list_runs", "get_run", "start_build", "sync_feishu"]
MODERN = "2026-07-28"  # the protocol where each request carries what it is itself
RPC = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


def auth(token):
    return {"Authorization": f"Bearer {token}"}


@contextlib.asynccontextmanager
async def serving(tmp_path, model, built=True, tokens=(READ, OPERATE), **options):
    """A running service with `/mcp` open to `tokens`, its workspace holding a wiki built from one
    uploaded document unless `built` says otherwise."""
    options.update({name: token for name, token in zip(("mcp_token", "mcp_operate_token"), tokens or ())})
    app = service(tmp_path, model, **options)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        if built:
            assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
            run_id = (await api.post("/api/runs/build", json={"mode": "full"})).json()["run_id"]
            assert "event: done" in (await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)).text
        yield api


class Caller:
    """Speaks MCP to the service as a bot written by hand does: one JSON-RPC request to a POST, one
    JSON reply. `modern` speaks the protocol of 2026-07-28."""

    def __init__(self, api, token=None, modern=False):
        self.api, self.modern, self.number = api, modern, 0
        self.headers = {"Accept": "application/json", **(auth(token) if token else {})}
        if modern:
            self.headers["MCP-Protocol-Version"] = MODERN

    async def call(self, method, params=None):
        self.number += 1
        message = {"jsonrpc": "2.0", "id": self.number, "method": method, "params": params or {}}
        headers = dict(self.headers)
        if self.modern:
            # What the request is, it says itself: in `_meta` and in headers that must agree with the body.
            message["params"] = {**message["params"], "_meta": {
                "io.modelcontextprotocol/protocolVersion": MODERN,
                "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
                "io.modelcontextprotocol/clientCapabilities": {}}}
            headers["Mcp-Method"] = method
            if "name" in message["params"]:
                headers["Mcp-Name"] = message["params"]["name"]
        response = await self.api.post("/mcp", json=message, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    async def tool(self, name, **arguments):
        """What a tool gives, or why it would not: (refused, data)."""
        reply = await self.call("tools/call", {"name": name, "arguments": arguments})
        assert "result" in reply, reply  # a tool that refuses answers too, with `isError`
        result = reply["result"]
        return (True, result["content"][0]["text"]) if result.get("isError") else (False, result["structuredContent"])


class Asked(ScriptedLLM):
    """ScriptedLLM whose analyst keeps each conversation it is given, and answers at once."""

    def __init__(self):
        super().__init__()
        self.questions = []

    async def _create(self, messages, tools=None, **kwargs):
        if "只读问答的技术分析师 Agent" in messages[0]["content"]:
            self.questions.append([dict(message) for message in messages])
            return _resp(f"answer to {the_question(messages[-1]['content'])}")
        return await super()._create(messages, tools, **kwargs)


# --- the gate --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_one_of_the_tokens_the_endpoint_refuses(tmp_path):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        missing = await api.post("/mcp", json=RPC, headers={"Accept": "application/json"})
        assert missing.status_code == 401 and missing.json()["detail"].startswith("send the token")
        assert missing.headers["WWW-Authenticate"] == 'Bearer realm="kwiki"'
        wrong = await api.post("/mcp", json=RPC, headers={"Accept": "application/json", "Authorization": "Bearer wrong-token-000000"})
        assert wrong.status_code == 401 and wrong.json() == {"detail": "unknown token"}
        assert 'error="invalid_token"' in wrong.headers["WWW-Authenticate"]
        other = await api.post("/mcp", json=RPC, headers={"Accept": "application/json", "Authorization": "Basic abc"})
        assert other.status_code == 401 and other.json()["detail"].startswith("send the token")
        spaced = Caller(api)
        spaced.headers["Authorization"] = f"Bearer {READ} "  # what is around the token is not part of it
        assert (await spaced.call("tools/list"))["result"]["tools"]
        # The rest of the service is as open, or as closed, as it was.
        assert (await api.get("/api/wiki/revision")).is_success
        assert (await api.get("/api/config")).status_code == 200


@pytest.mark.asyncio
async def test_mcp_stays_closed_until_a_token_is_configured(tmp_path):
    async with serving(tmp_path, ScriptedLLM(), built=False, tokens=None) as api:
        for token in (None, READ, OPERATE):
            response = await api.post("/mcp", json=RPC, headers={"Accept": "application/json", **(auth(token) if token else {})})
            assert response.status_code == 404 and response.json()["detail"] == "MCP is off: set mcp_token in the configuration"
        text = (await api.get("/api/config")).json()["text"]
        assert "mcp_token" not in text
        # Configured on the page, it opens from the next request on, with no restart.
        assert (await api.put("/api/config", json={"text": f"{text.rstrip()}\nmcp_token: {READ}\n"})).is_success
        assert (await Caller(api, READ).call("tools/list"))["result"]["tools"]
        assert (await api.post("/mcp", json=RPC, headers={"Accept": "application/json"})).status_code == 401


@pytest.mark.asyncio
async def test_the_tokens_are_never_shown_and_one_changed_on_the_page_takes_effect_at_once(tmp_path):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        text = (await api.get("/api/config")).json()["text"]
        assert f"mcp_token: '{MASK}'" in text and f"mcp_operate_token: '{MASK}'" in text
        assert READ not in text and OPERATE not in text
        # Saved as it was shown, the masks stand for the tokens there before.
        assert (await api.put("/api/config", json={"text": text})).is_success
        assert (await Caller(api, OPERATE).call("tools/list"))["result"]["tools"]
        # Typed over the mask, a token replaces the old one.
        new = "another-token-0123456789"
        edited = text.replace(f"mcp_token: '{MASK}'", f"mcp_token: {new}")
        assert (await api.put("/api/config", json={"text": edited})).is_success
        assert (await api.post("/mcp", json=RPC, headers={"Accept": "application/json", **auth(READ)})).status_code == 401
        assert (await Caller(api, new).call("tools/list"))["result"]["tools"]
        # Taken out, it closes what it opened: the other token is all that is left.
        assert (await api.put("/api/config", json={"text": text.replace(f"mcp_token: '{MASK}'\n", "")})).is_success
        assert (await api.post("/mcp", json=RPC, headers={"Accept": "application/json", **auth(new)})).status_code == 401
        assert (await Caller(api, OPERATE).call("tools/list"))["result"]["tools"]


@pytest.mark.asyncio
@pytest.mark.parametrize("line, said", [
    ("mcp_token: short", "at least 8 characters"),
    ('mcp_operate_token: "has spaces in it"', "without spaces"),
    (f"mcp_operate_token: {READ}", "must differ"),
])
async def test_a_token_that_cannot_do_its_work_is_refused_when_saved(tmp_path, line, said):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        text = (await api.get("/api/config")).json()["text"]
        response = await api.put("/api/config", json={"text": f"{text.rstrip()}\n{line}\n"})
        assert response.status_code == 422 and said in response.json()["detail"]
        assert (await api.get("/api/config")).json()["text"] == text  # nothing was written
        assert (await Caller(api, OPERATE).call("tools/list"))["result"]["tools"]


@pytest.mark.asyncio
async def test_the_service_is_reached_under_whatever_name_it_is_called_by(tmp_path):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        caller = Caller(api, READ)
        caller.headers["Host"] = "kb.example.com:8080"
        caller.headers["Origin"] = "https://bot.example.com"
        assert (await caller.call("tools/list"))["result"]["tools"]


@pytest.mark.asyncio
async def test_when_the_configuration_cannot_be_read_mcp_is_not_served(tmp_path):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        settings = tmp_path / "config.yaml"
        kept = settings.read_text(encoding="utf-8")
        settings.write_text("workspace: [unclosed", encoding="utf-8")  # broken by hand while the service runs
        try:
            response = await api.post("/mcp", json=RPC, headers={"Accept": "application/json", **auth(READ)})
            assert response.status_code == 503 and "cannot be read" in response.json()["detail"]
        finally:
            settings.write_text(kept, encoding="utf-8")
        assert (await Caller(api, READ).call("tools/list"))["result"]["tools"]


# --- the tools -------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("modern", [False, True], ids=["handshake", "modern"])
async def test_the_tools_are_listed_and_say_what_they_need(tmp_path, modern):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        caller = Caller(api, READ, modern)
        listed = (await caller.call("tools/list"))["result"]["tools"]
        assert [tool["name"] for tool in listed] == TOOLS
        by_name = {tool["name"]: tool for tool in listed}
        assert by_name["ask_question"]["inputSchema"]["required"] == ["question"]
        assert "get_answer" in by_name["ask_question"]["description"]
        assert set(by_name["start_build"]["inputSchema"]["properties"]) == {"mode", "confirm_full"}
        assert by_name["sync_feishu"]["inputSchema"]["properties"]["dry_run"]["default"] is True
        if not modern:
            told = (await caller.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                     "clientInfo": {"name": "test", "version": "0"}}))["result"]
            assert told["serverInfo"]["name"] == "kwiki" and "get_answer" in told["instructions"]


@pytest.mark.asyncio
@pytest.mark.parametrize("modern", [False, True], ids=["handshake", "modern"])
async def test_the_reading_tools_give_what_the_pages_give(tmp_path, modern):
    async with serving(tmp_path, ScriptedLLM()) as api:
        caller = Caller(api, READ, modern)
        refused, found = await caller.tool("search_wiki", query="EBITDA")
        assert not refused and found["pages"] == ["entities/acme.md"] and found["hits"]
        refused, page = await caller.tool("read_wiki_page", path="entities/acme.md")
        assert not refused and "EBITDA" in page["markdown"]
        assert [source["title"] for source in page["sources"]] == ["doc-a.md"]
        refused, conflicts = await caller.tool("list_conflicts")
        assert not refused and {"count", "items", "escalations"} <= set(conflicts)
        refused, status = await caller.tool("get_wiki_status")
        assert not refused and (status["built"], status["building"]) == (True, False)
        assert status["revision"] == (await api.get("/api/wiki/revision")).json()["revision"]
        assert status["run"]["status"] == "completed"
        assert status["changes"] == {"added": [], "modified": [], "deleted": []}
        refused, runs = await caller.tool("list_runs")
        assert not refused and [run["run_id"] for run in runs["runs"]] == [status["run"]["run_id"]]
        refused, run = await caller.tool("get_run", run_id=runs["runs"][0]["run_id"])
        assert not refused and (run["status"], run["failed_tasks"]) == ("completed", [])
        assert run["stages"] and "batches_extracted" in run["report"]
        assert "transcripts" not in run and "metrics" not in run  # what a caller cannot use is left out
        # What is not there is refused by name.
        for name, arguments, said in (("read_wiki_page", {"path": "entities/nowhere.md"}, "page not found"),
                                      ("get_run", {"run_id": "nowhere"}, "unknown run")):
            refused, text = await caller.tool(name, **arguments)
            assert refused and said in text


@pytest.mark.asyncio
async def test_before_anything_is_built_status_says_so_and_nothing_is_asked(tmp_path):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        caller = Caller(api, READ)
        refused, status = await caller.tool("get_wiki_status")
        assert not refused and (status["built"], status["revision"], status["run"]) == (False, None, None)
        assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
        refused, status = await caller.tool("get_wiki_status")
        assert not refused and status["changes"]["added"] == ["doc-a.md"]  # waiting to be taken in
        refused, said = await caller.tool("ask_question", question="what is Acme?")
        assert refused and "还没有构建" in said


@pytest.mark.asyncio
@pytest.mark.parametrize("modern", [False, True], ids=["handshake", "modern"])
async def test_the_reading_token_may_not_change_the_knowledge_base(tmp_path, modern):
    async with serving(tmp_path, ScriptedLLM()) as api:
        reader = Caller(api, READ, modern)
        for name in ("start_build", "sync_feishu"):
            refused, said = await reader.tool(name)
            assert refused and "mcp_operate_token" in said
        _, status = await reader.tool("get_wiki_status")
        assert status["building"] is False
        _, runs = await reader.tool("list_runs")
        assert len(runs["runs"]) == 1  # the one that built the wiki: nothing was started


@pytest.mark.asyncio
async def test_no_stream_is_opened_for_a_caller(tmp_path):
    async with serving(tmp_path, ScriptedLLM(), built=False) as api:
        opened = await api.get("/mcp", headers=auth(READ))
        assert opened.status_code == 405 and opened.headers["Allow"] == "POST, DELETE"
        assert (await api.delete("/mcp", headers=auth(READ))).status_code == 405  # no session to end
        assert (await api.get("/mcp")).status_code == 401  # a caller without a token is told that first


def test_the_sdks_own_logging_setup_stays_out_of_the_services(tmp_path):
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    root.handlers = []  # as when the service is started under a runner that logs as it pleases
    try:
        service(tmp_path, ScriptedLLM())
        assert root.handlers == [] and root.level == level
    finally:
        root.handlers = handlers
    assert logging.getLogger("mcp").level == logging.WARNING


@pytest.mark.asyncio
async def test_a_full_build_is_started_only_when_it_is_said_so(tmp_path):
    async with serving(tmp_path, ScriptedLLM()) as api:
        keeper = Caller(api, OPERATE)
        for arguments in ({"mode": "full"}, {"mode": "full", "confirm_full": False}):
            refused, said = await keeper.tool("start_build", **arguments)
            assert refused and "confirm_full" in said
        _, runs = await keeper.tool("list_runs")
        assert len(runs["runs"]) == 1  # nothing was started


@pytest.mark.asyncio
async def test_the_operate_token_starts_a_build_that_can_be_followed(tmp_path):
    async with serving(tmp_path, ScriptedLLM()) as api:
        keeper = Caller(api, OPERATE)
        refused, started = await keeper.tool("start_build")  # incremental: nothing has changed, so it is soon done
        assert not refused and started["run_id"]
        for _ in range(200):
            refused, run = await keeper.tool("get_run", run_id=started["run_id"])
            assert not refused and run["status"] in ("running", "completed"), run
            if run["status"] == "completed":
                break
            await asyncio.sleep(0.05)
        assert run["status"] == "completed" and run["report"]["skipped"] is True
        _, status = await keeper.tool("get_wiki_status")
        assert (status["run"]["run_id"], status["building"]) == (started["run_id"], False)
        # It goes as far as the service does: no Feishu source is configured here, and that is what is said.
        refused, said = await keeper.tool("sync_feishu")
        assert refused and "at least one Feishu source" in said


# --- asking ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("modern", [False, True], ids=["handshake", "modern"])
async def test_a_question_is_taken_at_once_and_its_answer_taken_by_its_number(tmp_path, modern):
    model = Asked()
    async with serving(tmp_path, model) as api:
        caller = Caller(api, READ, modern)
        refused, asked = await caller.tool("ask_question", question="  what is Acme? ")
        assert not refused and asked["question"] == "what is Acme?"
        assert asked["state"] in ("queued", "answering") and asked["question_id"]
        refused, taken = await caller.tool("get_answer", question_id=asked["question_id"])
        assert not refused
        assert (taken["state"], taken["answer"], taken["unanswered"]) == ("done", "answer to what is Acme?", False)
        assert (taken["steps"], taken["question_id"]) == (1, asked["question_id"])
        assert isinstance(taken["seconds"], (int, float))
        # Taken again, the same answer is there; a number nothing is kept for is refused.
        assert (await caller.tool("get_answer", question_id=asked["question_id"]))[1] == taken
        refused, said = await caller.tool("get_answer", question_id="0" * 32)
        assert refused and "没有这个问题" in said
        for arguments in ({"question": "   "}, {"question": ""}):
            assert (await caller.tool("ask_question", **arguments))[0]


@pytest.mark.asyncio
async def test_earlier_turns_reach_the_model_as_the_page_sends_them(tmp_path):
    model = Asked()
    async with serving(tmp_path, model, qa_history_turns=1) as api:
        caller = Caller(api, READ)
        turns = [{"question": "first", "answer": "an answer"}, {"question": "second", "answer": "another"}]
        _, asked = await caller.tool("ask_question", question="and now?", history=turns)
        assert (await caller.tool("get_answer", question_id=asked["question_id"]))[1]["state"] == "done"
        # One turn is allowed, and it comes before the question.
        assert [(m["role"], m["content"]) for m in model.questions[0][1:]] == [
            ("user", "second"), ("assistant", "another"), ("user", "and now?")]
        refused, said = await caller.tool("ask_question", question="q", history=[{"question": "", "answer": "a"}])
        assert refused  # the same rules as the page's


@pytest.mark.asyncio
async def test_an_answer_that_does_not_come_is_refused_with_its_reason(tmp_path):
    async with serving(tmp_path, Recorder()) as api:
        caller = Caller(api, READ)
        _, asked = await caller.tool("ask_question", question="what is Acme?")
        refused, said = await caller.tool("get_answer", question_id=asked["question_id"])
        assert refused and "model endpoint unreachable" in said


@pytest.mark.asyncio
async def test_taking_an_answer_waits_for_it_up_to_a_limit(tmp_path, monkeypatch):
    model = Held()
    monkeypatch.setattr("kwiki.mcp.WAIT_ROOM", 0.3)
    async with serving(tmp_path, model) as api:
        caller = Caller(api, READ)
        _, asked = await caller.tool("ask_question", question="slow one")
        await asyncio.wait_for(model.entered.wait(), 30)
        started = time.monotonic()
        refused, waiting = await caller.tool("get_answer", question_id=asked["question_id"], wait_seconds=600)
        # No longer than the service allows, whoever asks for more.
        assert not refused and waiting["state"] == "answering" and time.monotonic() - started >= 0.3
        model.release.set()
        refused, taken = await caller.tool("get_answer", question_id=asked["question_id"])
        assert not refused and taken["answer"] == "answer to slow one"


@pytest.mark.asyncio
async def test_a_question_asked_here_waits_its_turn_behind_the_pages(tmp_path):
    model = Held()
    async with serving(tmp_path, model, qa_concurrency=1) as api:
        page = asyncio.create_task(api.post("/api/query", json={"question": "slow one"}))
        await asyncio.wait_for(model.entered.wait(), 30)
        caller = Caller(api, READ)
        _, asked = await caller.tool("ask_question", question="second")
        await asyncio.sleep(0.05)
        _, waiting = await caller.tool("get_answer", question_id=asked["question_id"], wait_seconds=0)  # not waiting
        assert (waiting["state"], waiting["ahead"]) == ("queued", 0)
        model.release.set()
        page_response = await page
        assert "answer to slow one" in page_response.text
        _, taken = await caller.tool("get_answer", question_id=asked["question_id"])
        assert (taken["state"], taken["answer"]) == ("done", "answer to second")
        assert model.started == ["slow one", "second"]


def test_an_answer_is_kept_for_an_hour_and_no_longer():
    async def answer(question, history):
        yield {"type": "step_start", "step": 1, "max_steps": 40}
        yield {"type": "answer", "status": "ok", "text": f"answer to {question}", "pages": ["entities/a.md"],
               "sources": [{"doc_slug": "a", "title": "A", "url": "https://example.com/a", "revision_id": "r1",
                            "run_id": "run"}], "usage": {"seconds": 1.5}}

    now, clock = [100.0], lambda: now[0]

    async def main():
        questions = Questions(answer, kept=3600, clock=clock)
        ticket = questions.ask("q", [])
        await ticket.settled.wait()
        shown = await questions.get(ticket.id)
        assert (shown["state"], shown["answer"], shown["unanswered"], shown["steps"], shown["seconds"]) == (
            "done", "answer to q", False, 1, 1.5)
        # What a caller cannot use is not sent: the document's name and where it is opened.
        assert shown["sources"] == [{"doc_slug": "a", "title": "A", "url": "https://example.com/a"}]
        now[0] += 3600.5
        with pytest.raises(LookupError, match="没有这个问题"):
            await questions.get(ticket.id)
        assert not questions._tickets

    asyncio.run(main())


def test_while_the_answer_is_being_looked_up_the_steps_are_told():
    entered, release = asyncio.Event(), asyncio.Event()

    async def answer(question, history):
        yield {"type": "step_start", "step": 1}
        entered.set()
        await release.wait()
        yield {"type": "answer", "status": "ok", "text": "知识库中未收录：这份知识库里没有提到它。"}

    async def main():
        questions = Questions(answer)
        ticket = questions.ask("q", [])
        await asyncio.wait_for(entered.wait(), 5)
        assert await questions.get(ticket.id, wait=0.05) == {
            "question_id": ticket.id, "question": "q", "state": "answering", "steps": 1}
        release.set()
        shown = await questions.get(ticket.id, wait=5)
        assert (shown["state"], shown["unanswered"]) == ("done", True)  # the wiki holds nothing on it

    asyncio.run(main())


@pytest.mark.parametrize("events, error", [
    ([{"type": "error", "error": "the model endpoint is gone"}], "the model endpoint is gone"),
    ([{"type": "answer", "status": "failed", "text": "", "error": "simulated GPU OOM"}], "simulated GPU OOM"),
    ([{"type": "step_start", "step": 1}], "这次没有得到回答"),
    ([], "这次没有得到回答"),
])
def test_a_question_that_gets_no_answer_says_why(events, error):
    async def answer(question, history):
        for event in events:
            yield event

    async def main():
        questions = Questions(answer)
        ticket = questions.ask("q", [])
        await ticket.settled.wait()
        assert ticket.state == "failed"
        with pytest.raises(LookupError, match=error):
            await questions.get(ticket.id)

    asyncio.run(main())


def test_the_place_in_line_is_told_while_a_question_waits():
    entered, release = asyncio.Event(), asyncio.Event()

    async def answer(question, history):
        yield {"type": "queued", "ahead": 3}
        entered.set()
        await release.wait()
        yield {"type": "step_start", "step": 1}
        yield {"type": "step_start", "step": 2}
        yield {"type": "answer", "status": "ok", "text": "late answer"}

    async def main():
        questions = Questions(answer)
        ticket = questions.ask("q", [])
        await asyncio.wait_for(entered.wait(), 5)
        assert await questions.get(ticket.id, wait=0.05) == {
            "question_id": ticket.id, "question": "q", "state": "queued", "ahead": 3}
        release.set()
        shown = await questions.get(ticket.id, wait=5)
        assert (shown["state"], shown["steps"], shown["answer"]) == ("done", 2, "late answer")

    asyncio.run(main())


def test_stopping_ends_the_questions_being_answered():
    entered = asyncio.Event()

    async def answer(question, history):
        yield {"type": "step_start", "step": 1}
        entered.set()
        await asyncio.sleep(3600)

    async def main():
        questions = Questions(answer)
        ticket = questions.ask("q", [])
        await asyncio.wait_for(entered.wait(), 5)
        await asyncio.wait_for(questions.close(), 5)
        assert ticket.state == "failed" and "服务正在停止" in ticket.error
        with pytest.raises(LookupError, match="服务正在停止"):
            await questions.get(ticket.id)
        assert not questions._tasks

    asyncio.run(main())


# --- the SDK's own client -------------------------------------------------------------------------


@contextlib.contextmanager
def live(tmp_path, model):
    """The service on a port of its own, as a bot would reach it."""
    app = service(tmp_path, model, mcp_token=READ, mcp_operate_token=OPERATE)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(10)


def online(token):
    """The client the SDK's documentation tells a caller to build when it needs a header. `trust_env`
    is off: a proxy set for the machine is not for a service on it."""
    return httpx2.AsyncClient(headers=auth(token), trust_env=False, timeout=httpx2.Timeout(30.0, read=300.0))


@pytest.mark.asyncio
async def test_the_sdks_client_with_the_handshake_is_answered(tmp_path):
    model = Asked()
    with live(tmp_path, model) as url:
        async with online(READ) as http_client:
            async with streamable_http_client(f"{url}/mcp", http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    assert (await session.initialize()).protocol_version == "2025-11-25"
                    assert [tool.name for tool in (await session.list_tools()).tools] == TOOLS
                    status = await session.call_tool("get_wiki_status", {})
                    assert status.is_error is False and json.loads(status.content[0].text)["built"] is False
                    # The token went with every request, so the right it gives is the right the tools go by.
                    refused = await session.call_tool("start_build", {})
                    assert refused.is_error and "mcp_operate_token" in refused.content[0].text


@pytest.mark.asyncio
async def test_the_sdks_client_finds_the_modern_protocol_and_asks_a_question(tmp_path):
    model = Asked()
    with live(tmp_path, model) as url:
        async with httpx.AsyncClient(trust_env=False, base_url=url) as api:
            assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
            run_id = (await api.post("/api/runs/build", json={"mode": "full"})).json()["run_id"]
            while True:
                status = (await api.get(f"/api/runs/{run_id}")).json()["status"]
                assert status in ("running", "queued", "completed"), status
                if status == "completed":
                    break
                await asyncio.sleep(0.05)
        async with online(READ) as http_client:
            async with Client(streamable_http_client(f"{url}/mcp", http_client=http_client),
                              read_timeout_seconds=30) as client:
                assert client.protocol_version == MODERN  # found by asking the service what it speaks
                assert [tool.name for tool in (await client.list_tools()).tools] == TOOLS
                asked = await client.call_tool("ask_question", {"question": "what is Acme?"})
                assert asked.is_error is False
                number = asked.structured_content["question_id"]
                taken = await client.call_tool("get_answer", {"question_id": number})
                assert taken.is_error is False
                assert (taken.structured_content["state"], taken.structured_content["answer"]) == (
                    "done", "answer to what is Acme?")
                found = await client.call_tool("search_wiki", {"query": "EBITDA"})
                assert found.structured_content["pages"] == ["entities/acme.md"]
