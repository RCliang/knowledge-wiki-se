"""Questions: the answer streamed as it is written, earlier turns read in context, and a line when the
model is busy."""
import asyncio
import contextlib
import json
import re
import shutil
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

from kwiki import audit, query
from kwiki.config import Config, ModelConfig, RunnerLimits
from kwiki.query import ask
from kwiki.runner import AgentRunner, STREAM_UNSUPPORTED
from kwiki.server import Gate, clip_history, create_app
from kwiki.tools import Mount, Sandbox

from test_pipeline_e2e import ScriptedLLM, _resp, _tc, the_question

USAGE = SimpleNamespace(prompt_tokens=20, completion_tokens=10, prompt_tokens_details=None)


@pytest.fixture(autouse=True)
def endpoints_not_yet_tried():
    """The runner remembers per endpoint whether it can stream; every test starts without that memory."""
    STREAM_UNSUPPORTED.clear()


def chunk(content=None, calls=(), usage=None):
    """One streamed piece of a response: a bit of text, bits of tool calls, and (on the last one) usage."""
    parts = [SimpleNamespace(index=index, id=call_id, function=SimpleNamespace(name=name, arguments=arguments))
             for index, call_id, name, arguments in calls]
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content, tool_calls=parts))],
                           usage=usage)


def final(content=None, calls=()):
    return chunk(content, calls, usage=USAGE)


class Rejected(Exception):
    """An HTTP error the client library would raise, as far as the runner can tell."""
    status_code = 400


class StreamClient:
    """Answers each request with the next item of `plans`: a list of chunks (a stream), a whole
    response, or an exception to raise."""

    def __init__(self, *plans):
        self.plans, self.requests = list(plans), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, messages, tools=None, **kwargs):
        # A copy: the runner keeps adding to the conversation after the request.
        self.requests.append({"messages": [dict(message) for message in messages], "tools": tools, **kwargs})
        plan = self.plans.pop(0)
        if isinstance(plan, Exception):
            raise plan
        if not isinstance(plan, list):
            return plan  # a whole response, as a client that cannot stream gives

        async def pieces():
            for piece in plan:
                yield piece
        return pieces()


class StiffClient:
    """A client whose create() takes no streaming options at all."""

    def __init__(self, response):
        self.response = response
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, messages, tools=None, **kwargs):
        if "stream" in kwargs or "stream_options" in kwargs:
            raise TypeError("create() got an unexpected keyword argument 'stream'")
        return self.response


def run(client, tmp_path, history=None, stream=True, **limits):
    """One streamed task against a sandbox holding docs/a.txt. Gives the result, the text the page was
    shown while it ran, and every event in order."""
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "a.txt").write_text("hello\n", encoding="utf-8")
    events = []
    runner = AgentRunner(client, ModelConfig(base_url="http://streaming.test/v1"), RunnerLimits(**limits))

    async def main():
        result = await runner.run("sys", "question", Sandbox.of(Mount("docs", tmp_path / "docs")), name="t",
                                  on_event=events.append, history=history, stream=stream)
        return result, "".join(e["text"] for e in events if e["type"] == "answer_delta")
    result, shown = asyncio.run(main())
    return result, shown, events


def kinds(events):
    return [(e["type"], e.get("step")) for e in events]


READ = [(0, "call_1", "read_file", '{"path": "docs/a.txt"}')]


# --- streaming -------------------------------------------------------------------------------------


def test_text_is_streamed_without_reasoning_and_tool_calls_are_executed(tmp_path):
    split_call = [(0, "call_1", "read_file", '{"path": '), (0, None, None, '"docs/a.txt"}')]
    client = StreamClient(
        [chunk("<thi"), chunk("nk>reasoning about the question</think>\n\nLet me "), chunk(calls=split_call[:1]),
         chunk(calls=split_call[1:]), final()],
        [chunk("The answer is hel"), final("lo.")])
    result, shown, events = run(client, tmp_path)
    assert result.status == "ok" and result.text == "The answer is hello."
    assert shown == "\n\nLet me The answer is hello."  # the <think> block never left the server
    # "Let me" was narration beside a tool call, so the page is told to take it back.
    assert kinds(events) == [("step_start", 1), ("answer_delta", 1), ("answer_reset", 1), ("tool_call", 1),
                             ("tool_result", 1), ("step_start", 2), ("answer_delta", 2), ("answer_delta", 2),
                             ("answer", None)]  # the answer is the task's, not one step's
    assert events[3]["args"] == {"path": "docs/a.txt"}  # the arguments came back together
    assert (result.usage.prompt_tokens, result.usage.completion_tokens, result.usage.requests) == (40, 20, 2)
    assert client.requests[0]["stream"] is True and client.requests[0]["stream_options"] == {"include_usage": True}


def test_narration_beside_a_tool_call_is_taken_back(tmp_path):
    client = StreamClient([chunk("I will look that up."), chunk(calls=READ), final()], [final("Found it.")])
    result, shown, events = run(client, tmp_path)
    assert result.text == "Found it."
    assert kinds(events)[1:4] == [("answer_delta", 1), ("answer_reset", 1), ("tool_call", 1)]


def test_inline_tool_calls_in_content_are_not_shown(tmp_path):
    inline = '<tool_call>{"name": "read_file", "arguments": {"path": "docs/a.txt"}}</tool_call>'
    client = StreamClient([chunk(inline[:5]), chunk(inline[5:40]), chunk(inline[40:]), final()], [final("Done.")])
    result, shown, events = run(client, tmp_path)
    assert result.text == "Done." and result.usage.tool_calls == 1
    assert shown == "Done." and ("answer_reset", 1) not in kinds(events)


def test_the_wrap_up_is_streamed_too(tmp_path):
    client = StreamClient([chunk(calls=READ), final()], [chunk("wrap"), final("ped")])
    result, shown, events = run(client, tmp_path, max_steps=1)
    assert result.status == "max_steps" and result.stop_reason == "budget"
    assert shown == "wrapped"


def test_a_never_closed_think_block_stays_in_the_answer(tmp_path):
    result, shown, events = run(StreamClient([chunk("<think>still thinking")]), tmp_path)
    assert result.text == "<think>still thinking" == shown  # the whole-text rule keeps it, so the page saw it too


def test_a_tag_split_across_pieces_does_not_flash_on_the_page(tmp_path):
    result, shown, events = run(StreamClient([chunk("a <"), chunk("b"), final()]), tmp_path)
    assert (result.text, shown) == ("a <b", "a <b")


def test_a_stream_without_usage_counts_the_requests_and_no_tokens(tmp_path):
    result, shown, events = run(StreamClient([chunk("no usage here")]), tmp_path)
    assert (result.usage.requests, result.usage.prompt_tokens) == (1, 0)


# --- falling back to plain requests ----------------------------------------------------------------


def test_an_endpoint_that_rejects_streaming_is_asked_plainly_from_then_on(tmp_path):
    client = StreamClient(Rejected("stream is not supported"), _resp(content="first"), _resp(content="second"))
    result, shown, events = run(client, tmp_path)
    assert result.text == "first" and shown == ""
    assert client.requests[0]["stream"] is True and "stream" not in client.requests[1]
    assert "http://streaming.test/v1" in STREAM_UNSUPPORTED
    result, shown, events = run(client, tmp_path)
    assert result.text == "second" and "stream" not in client.requests[2]  # and no failed attempt first


def test_an_endpoint_that_sends_nothing_is_not_read_as_an_empty_answer(tmp_path):
    client = StreamClient([], _resp(tool_calls=[_tc("read_file", '{"path": "docs/a.txt"}')]), _resp(content="here"))
    result, shown, events = run(client, tmp_path)
    assert result.text == "here" and result.usage.tool_calls == 1
    assert "http://streaming.test/v1" in STREAM_UNSUPPORTED


def test_nothing_is_remembered_when_the_plain_request_fails_too(tmp_path):
    client = StreamClient(Rejected("context length exceeded"), Rejected("context length exceeded"))
    result, shown, events = run(client, tmp_path)
    assert result.status == "failed" and "context length exceeded" in result.error
    assert "http://streaming.test/v1" not in STREAM_UNSUPPORTED


def test_other_failures_while_streaming_are_not_retried(tmp_path):
    client = StreamClient(ConnectionError("connection reset"), _resp(content="never asked"))
    result, shown, events = run(client, tmp_path)
    assert result.status == "failed" and "connection reset" in result.error
    assert len(client.requests) == 1 and "http://streaming.test/v1" not in STREAM_UNSUPPORTED


def test_a_client_without_streaming_options_gets_plain_requests(tmp_path):
    client = StiffClient(_resp(content="plain"))
    result, shown, events = run(client, tmp_path)
    assert result.text == "plain" and shown == ""
    assert "http://streaming.test/v1" in STREAM_UNSUPPORTED


# --- earlier turns ---------------------------------------------------------------------------------


def test_earlier_turns_precede_the_question_and_reach_the_model(tmp_path):
    history = [{"question": "first?", "answer": "first answer"}, {"question": "second?", "answer": "second answer"}]
    client = StreamClient([final("again")])
    result, shown, events = run(client, tmp_path, history=history)
    assert result.text == "again"
    assert [(m["role"], m["content"]) for m in client.requests[0]["messages"]] == [
        ("system", "sys"), ("user", "first?"), ("assistant", "first answer"),
        ("user", "second?"), ("assistant", "second answer"), ("user", "question")]


def test_history_is_dropped_oldest_first_within_both_limits():
    turns = [{"question": f"q{n}", "answer": "a" * 47} for n in range(1, 6)]  # 50 characters each
    assert clip_history(turns, 5, 10_000) == turns
    assert clip_history(turns, 5, 160) == turns[2:]  # the three oldest do not fit
    assert clip_history(turns, 2, 10_000) == turns[3:]
    assert clip_history(turns, 2, 60) == turns[4:]  # the latest turn stays even when the limit is smaller
    assert clip_history(turns, 0, 10_000) == []
    long = [{"question": "q", "answer": "x" * 500}]
    assert clip_history(long, 5, 20) == long


def test_the_history_note_joins_the_system_prompt_only_when_there_is_history(tmp_path):
    seen = []

    class Whole:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        async def _create(self, messages, tools=None, **kwargs):
            seen.append([dict(message) for message in messages])
            return _resp(content="ok")

    client = Whole()
    cfg = Config(workspace=tmp_path / "ws", models={"qa": ModelConfig()})
    cfg.wiki_dir.mkdir(parents=True)
    history = [{"question": "q", "answer": "a"}]
    asyncio.run(ask("alone", cfg, client_factory=lambda _: client))
    asyncio.run(ask("follow-up", cfg, client_factory=lambda _: client, history=history))
    assert "多轮追问" not in seen[0][0]["content"] and "多轮追问" in seen[1][0]["content"]
    assert seen[1][1:-1] == [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]

    # A prompt directory of one's own that has no qa_history.md: the question still works, and the
    # built-in note stands in. An empty qa_history.md of one's own switches the note off.
    mine = tmp_path / "prompts"
    mine.mkdir()
    (mine / "qa_system.md").write_text("my system prompt\n", encoding="utf-8")
    own = Config(workspace=cfg.workspace, prompts_dir=mine, models=cfg.models)
    asyncio.run(ask("follow-up", own, client_factory=lambda _: client, history=history))
    assert seen[2][0]["content"].startswith("my system prompt\n\n### 多轮追问")
    (mine / "qa_history.md").write_text("\n", encoding="utf-8")
    asyncio.run(ask("follow-up", own, client_factory=lambda _: client, history=history))
    assert seen[3][0]["content"] == "my system prompt\n"  # left exactly as written


# --- waiting for the model -------------------------------------------------------------------------


def test_gate_serves_the_limit_and_keeps_the_rest_in_order():
    async def scenario():
        gate = Gate()
        assert gate.enter(2) is None and gate.enter(2) is None  # two slots, taken at once
        third, fourth = gate.enter(2), gate.enter(2)
        assert (gate.ahead(third), gate.ahead(fourth)) == (0, 1)
        waiting = [asyncio.create_task(gate.wait(ticket)) for ticket in (third, fourth)]
        await asyncio.sleep(0)
        gate.release()
        await asyncio.sleep(0)
        assert third.done() and not fourth.done()  # one slot freed went to the earlier waiter
        gate.release()
        await asyncio.sleep(0)
        assert [task.done() for task in waiting] == [True, True]
        for _ in range(2):
            gate.release()
        assert (gate.active, gate.waiters) == (0, [])

        line = Gate()
        assert line.enter(1) is None

        # A question given up while it waits leaves the line, and takes no slot with it.
        ticket = line.enter(1)
        task = asyncio.create_task(line.wait(ticket))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (line.active, line.waiters) == (1, [])

        # ...and one given up after its slot came hands the slot back.
        ticket = line.enter(1)
        task = asyncio.create_task(line.wait(ticket))
        await asyncio.sleep(0)
        line.release()  # the slot goes to the waiting task...
        task.cancel()  # ...whose question is given up before the task can take it
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (line.active, line.waiters) == (0, [])

        # A ticket that is never waited for, or was cancelled outright, is skipped when its turn comes.
        assert line.enter(1) is None
        gone = line.enter(1)
        line.drop(gone)
        cancelled = line.enter(1)
        cancelled.cancel()
        last = line.enter(1)
        assert line.ahead(last) == 1  # behind the cancelled one, which is still listed
        line.release()
        assert (cancelled.done(), last.done(), line.active) == (True, True, 1)
        line.release()
        assert (line.active, line.waiters) == (0, [])
    asyncio.run(scenario())


def service(tmp_path, model, **options):
    settings = tmp_path / "config.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "ws"), "batch_tokens": 60, "chars_per_token": 1,
                                        "default_model": {"api_key": "test-key"}, **options}), encoding="utf-8")
    return create_app(settings, client_factory=lambda _: model)


@contextlib.asynccontextmanager
async def session(tmp_path, model, **options):
    """A running service whose workspace holds a wiki built from one uploaded document."""
    app = service(tmp_path, model, **options)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        api.app = app  # what only the service itself can tell
        assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
        run_id = (await api.post("/api/runs/build", json={"mode": "full"})).json()["run_id"]
        assert "event: done" in (await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)).text
        yield api


def frames(text):
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


class Held(ScriptedLLM):
    """ScriptedLLM whose analyst takes its time on questions starting with "slow", and notes when it
    starts on any question. It runs on the test's own loop, so plain asyncio objects will do."""

    def __init__(self):
        super().__init__()
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.started = []

    async def _create(self, messages, tools=None, **kwargs):
        if "只读问答的技术分析师 Agent" in messages[0]["content"]:
            question = the_question(messages[-1]["content"])
            self.started.append(question)
            if question.startswith("slow"):
                self.entered.set()
                while not self.release.is_set():
                    await asyncio.sleep(0.02)
            return _resp(f"answer to {question}")
        return await super()._create(messages, tools, **kwargs)


@pytest.mark.asyncio
async def test_questions_wait_their_turn_and_are_told_how_many_are_ahead(tmp_path):
    model = Held()
    async with session(tmp_path, model, qa_concurrency=1) as api:
        first = asyncio.create_task(api.post("/api/query", json={"question": "slow one"}))
        waiting = []
        try:
            await asyncio.wait_for(model.entered.wait(), 30)
            waiting = [asyncio.create_task(api.post("/api/query", json={"question": name}))
                       for name in ("fast one", "last one")]
            await asyncio.sleep(0.1)
            assert model.started == ["slow one"]  # one at a time: the others have not reached the model
        finally:
            model.release.set()
        texts = [(await task).text for task in (first, *waiting)]
        assert frames(texts[0])[-1]["text"] == "answer to slow one" and "event: queued" not in texts[0]
        # Each later question was told its place in line, and got its own answer.
        assert all(frames(text)[0]["type"] == "queued" for text in texts[1:])
        assert sorted(frames(text)[0]["ahead"] for text in texts[1:]) == [0, 1]
        assert frames(texts[1])[-1]["text"] == "answer to fast one" and frames(texts[2])[-1]["text"] == "answer to last one"
        assert model.started[0] == "slow one" and sorted(model.started[1:]) == ["fast one", "last one"]

        later = await api.post("/api/query", json={"question": "after"})
        assert "event: queued" not in later.text and model.started[-1] == "after"  # nothing was left waiting


@pytest.mark.asyncio
async def test_a_question_whose_page_closes_while_it_waits_takes_no_slot_with_it(tmp_path):
    model = Held()
    async with session(tmp_path, model, qa_concurrency=1) as api:
        first = asyncio.create_task(api.post("/api/query", json={"question": "slow one"}))
        await asyncio.wait_for(model.entered.wait(), 30)
        gone = asyncio.create_task(api.post("/api/query", json={"question": "never answered"}))
        kept = asyncio.create_task(api.post("/api/query", json={"question": "kept"}))
        try:
            await asyncio.sleep(0.1)
            gone.cancel()  # the page is closed while its question waits
            with pytest.raises(asyncio.CancelledError):
                await gone
        finally:
            model.release.set()
        assert frames((await kept).text)[-1]["text"] == "answer to kept"
        assert "answer to slow one" in (await first).text
        assert "never answered" not in model.started
        # The given-up question left nobody waiting and no empty slot behind.
        after = await api.post("/api/query", json={"question": "after"})
        assert "event: queued" not in after.text and frames(after.text)[-1]["text"] == "answer to after"


class Recorder(ScriptedLLM):
    """ScriptedLLM that keeps what the analyst was asked, and how the request was made."""

    def __init__(self):
        super().__init__()
        self.questions, self.streamed = [], []

    async def _create(self, messages, tools=None, **kwargs):
        self.streamed.append(kwargs.get("stream", False))
        if "只读问答的技术分析师 Agent" in messages[0]["content"]:
            self.questions.append([dict(message) for message in messages])
            raise ConnectionError("model endpoint unreachable")
        return await super()._create(messages, tools, **kwargs)


@pytest.mark.asyncio
async def test_history_reaches_the_model_trimmed_and_a_failure_is_reported_in_the_answer(tmp_path):
    model = Recorder()
    async with session(tmp_path, model, qa_history_turns=2, qa_history_chars=60) as api:
        history = [{"question": f"q{n}", "answer": "a" * 47} for n in range(1, 6)]  # 50 characters each
        response = await api.post("/api/query", json={"question": "follow-up", "history": history})
        # Two turns are allowed, but only the latest of them fits the character limit.
        assert [(m["role"], m["content"]) for m in model.questions[0][1:]] == [
            ("user", "q5"), ("assistant", "a" * 47), ("user", "follow-up")]
        assert "多轮追问" in model.questions[0][0]["content"]
        answer = frames(response.text)[-1]
        assert (answer["type"], answer["status"], answer["text"]) == ("answer", "failed", "")
        assert "model endpoint unreachable" in answer["error"]
        assert model.streamed[-1] is True  # the analyst's request was streamed, and builds never are
        assert not any(model.streamed[:-1])

        bad = await api.post("/api/query", json={"question": "ok", "history": [{"question": "", "answer": "a"}]})
        assert bad.status_code == 422

        raw = (await api.get("/api/config")).json()["text"]

        async def put(settings):
            return await api.put("/api/config", json={"text": f"{raw.rstrip()}\n{settings}\n"})

        assert (await put("qa_concurrency: 0")).status_code == 422
        assert (await put("qa_history_turns: -1")).status_code == 422
        assert (await put("qa_stream: false\nqa_concurrency: 2")).is_success


class Asked(ScriptedLLM):
    """ScriptedLLM that keeps, for each question, what the analyst was first asked and the tools it was
    offered."""

    def __init__(self):
        super().__init__()
        self.questions = []

    async def _create(self, messages, tools=None, **kwargs):
        if "只读问答的技术分析师 Agent" in messages[0]["content"] and not any(m["role"] == "tool" for m in messages):
            self.questions.append(([dict(m) for m in messages], [tool["function"]["name"] for tool in tools]))
        return await super()._create(messages, tools, **kwargs)


# --- the search before the model -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_wiki_is_searched_first_and_what_it_finds_goes_under_the_question(tmp_path):
    model = Asked()
    async with session(tmp_path, model) as api:
        events = frames((await api.post("/api/query", json={"question": "Acme 的 EBITDA 是多少"})).text)
        # The search is the first thing the page is told of a question...
        assert [(e["type"], e.get("tool"), e.get("step")) for e in events[:2]] == [
            ("tool_call", "wiki_search", 0), ("tool_result", "wiki_search", 0)]
        assert events[0]["args"] == {"query": "Acme 的 EBITDA 是多少"} and events[1]["ok"] is True
        assert re.fullmatch(r"\d+ 条候选，最相关的是 wiki/entities/acme\.md:\d+", events[1]["preview"])
        # The same as facts, for a page that says it in its reader's language.
        found = events[1]["search"]
        assert found["count"] >= 1 and found["best"].startswith("wiki/entities/acme.md:")
        assert events[1]["preview"] == f'{found["count"]} 条候选，最相关的是 {found["best"]}'
        # ...and what it found goes under the question, for the model to read around.
        messages, tools = model.questions[0]
        question, found = messages[-1]["content"].split("\n\n", 1)
        assert question == "Acme 的 EBITDA 是多少"
        assert found.startswith("【按这个问题检索到的候选】") and "1. wiki/entities/acme.md:" in found and "EBITDA" in found
        assert tools == ["list_dir", "read_file", "grep_search"]  # the search is made for the model, not given to it

        # The index is kept from question to question, questions asked together included, and is made
        # again once what is published has changed.
        asked = await asyncio.gather(*(api.post("/api/query", json={"question": f"Acme {n}"}) for n in range(3)))
        assert [frames(response.text)[-1]["status"] for response in asked] == ["ok"] * 3
        assert api.app.state.retrieval.built == 1
        assert (await api.post("/api/docs/upload", files={"file": ("doc-b.md", b"analyst report")})).is_success
        run_id = (await api.post("/api/runs/build", json={"mode": "incremental"})).json()["run_id"]
        assert "event: done" in (await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)).text
        frames((await api.post("/api/query", json={"question": "Acme 的 EBITDA 是多少"})).text)
        assert api.app.state.retrieval.built == 2


@pytest.mark.asyncio
async def test_the_search_can_be_switched_off_and_a_follow_up_is_searched_as_it_stands(tmp_path):
    model = Asked()
    async with session(tmp_path, model, qa_retrieve=False) as api:
        events = frames((await api.post("/api/query", json={"question": "Acme 的 EBITDA 是多少"})).text)
        # Off: the question reaches the model as it stands, and the page is told nothing of a search.
        assert model.questions[0][0][-1]["content"] == "Acme 的 EBITDA 是多少"
        assert "wiki_search" not in [event.get("tool") for event in events] and api.app.state.retrieval.built == 0

        async def put(settings):
            raw = (await api.get("/api/config")).json()["text"]
            return await api.put("/api/config", json={"text": f"{raw.rstrip()}\n{settings}\n"})

        assert (await put("qa_retrieve: true")).is_success
        assert (await put("qa_retrieve: maybe")).status_code == 422
        # On again: a follow-up is searched by its own words. When they are not the wiki's, the search
        # says so, nothing goes under it, and it is still asked in the light of the turns before it.
        history = [{"question": "Acme 的 EBITDA 是多少", "answer": "存在口径冲突。"}]
        events = frames((await api.post("/api/query", json={"question": "那第二个呢", "history": history})).text)
        assert [(e["type"], e.get("tool")) for e in events[:2]] == [("tool_call", "wiki_search"), ("tool_result", "wiki_search")]
        assert events[1]["preview"].startswith("没有匹配") and events[1]["search"] == {"count": 0}
        assert [(m["role"], m["content"]) for m in model.questions[-1][0][-3:]] == [
            ("user", "Acme 的 EBITDA 是多少"), ("assistant", "存在口径冲突。"), ("user", "那第二个呢")]
        assert api.app.state.retrieval.built == 1


class Streaming(ScriptedLLM):
    """ScriptedLLM that streams the analyst's final answer as a chat endpoint would."""

    def __init__(self):
        super().__init__()
        self.streamed = []

    async def _create(self, messages, tools=None, **kwargs):
        self.streamed.append(kwargs.get("stream", False))
        if "只读问答的技术分析师 Agent" not in messages[0]["content"]:
            return await super()._create(messages, tools, **kwargs)
        if not any(m["role"] == "tool" for m in messages):
            return _resp(tool_calls=[_tc("read_file", {"path": "wiki/entities/acme.md"})])

        async def pieces():
            yield chunk("Reading <think>done</think>do")
            yield final("ne. [source: doc-a | as-of: 2024-02-28]")
        return pieces()


@pytest.mark.asyncio
async def test_the_page_receives_the_answer_as_it_is_written(tmp_path):
    model = Streaming()
    async with session(tmp_path, model) as api:
        events = frames((await api.post("/api/query", json={"question": "Acme?"})).text)
        assert model.streamed == [False] * (len(model.streamed) - 2) + [True, True]  # the build plainly, the question streamed
        text = "Reading done. [source: doc-a | as-of: 2024-02-28]"
        # The wiki was searched for the question first, and the line found went under it.
        assert [(e["type"], e.get("tool")) for e in events[:2]] == [("tool_call", "wiki_search"),
                                                                  ("tool_result", "wiki_search")]
        assert [e["type"] for e in events[2:]] == ["step_start", "tool_call", "tool_result", "step_start",
                                                   "answer_delta", "answer_delta", "answer"]
        assert "".join(e["text"] for e in events if e["type"] == "answer_delta") == text
        answer = events[-1]
        assert answer["text"] == text
        assert answer["sources"][0]["doc_slug"] == "doc-a" and answer["outlinks"] == []


class Linked(Held):
    """Held whose answer names the page the demo corpus keeps its conflicts on."""

    def __init__(self, says):
        super().__init__()
        self.says = says

    async def _create(self, messages, tools=None, **kwargs):
        if "只读问答的技术分析师 Agent" in messages[0]["content"]:
            question = the_question(messages[-1]["content"])
            self.started.append(question)
            if question.startswith("slow"):
                self.entered.set()
                while not self.release.is_set():
                    await asyncio.sleep(0.02)
            return _resp(self.says)
        return await super()._create(messages, tools, **kwargs)


DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"
THE_PAGE = "entities/order-service.md"


def demo_library(tmp_path, model):
    """A service on a copy of the packaged demo library, with its two documented conflicts, and the
    configuration that goes with it."""
    for name in ("wiki", "data_room"):
        # This fixture tests a library without Git history, even after a local demo build.
        shutil.copytree(DEMO / name, tmp_path / "kb" / name, ignore=shutil.ignore_patterns(".git"))
    settings = tmp_path / "cfg.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "kb")}), encoding="utf-8", newline="\n")
    return create_app(settings, client_factory=lambda _: model), Config(workspace=tmp_path / "kb")


@pytest.mark.asyncio
async def test_an_answer_keeps_the_view_it_was_pinned_to_and_names_its_conflicts(tmp_path, monkeypatch):
    """The answer event says which knowledge, which run's corpus, which decisions and what still
    waits to be checked. A decision made while the answer goes on does not slip into it: the next
    answer is the one said from the new view."""
    monkeypatch.setenv("KW_AUDIT_TOKENS", '{"reviewer":"example-token"}')
    model = Linked(f"见 [[entities/order-service]]")
    app, cfg = demo_library(tmp_path, model)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        before = audit.pin_view(cfg, tmp_path / "pinned")
        assert before.verification_status == "pending" and len(before.conflicts) == 2

        slow = asyncio.create_task(api.post("/api/query", json={"question": "slow one"}))
        try:
            await asyncio.wait_for(model.entered.wait(), 30)
            # A conflict is settled while the answer is being written.
            info = (await api.get("/api/wiki/conflicts")).json()
            issue = info["issues"][0]
            fields = dict(revision=info["revision"], seq=0, evidence_hash=issue["evidence_hash"],
                          status="resolved", reason="评审", conclusion="采用30分钟")
            url = "/api/wiki/conflicts/" + issue["issue_id"] + "/events"
            assert (await api.post(url, json=fields)).status_code == 403  # the answer needs no token
            api.headers["Authorization"] = "Bearer example-token"
            assert (await api.post(url, json=fields)).status_code == 200
            api.headers.pop("Authorization")
        finally:
            model.release.set()

        # The answer that was already going on is said from the view it was pinned to.
        answer = frames((await slow).text)[-1]
        assert answer["knowledge_revision"] == before.knowledge_revision
        assert answer["decision_version"] == before.decision_version
        assert answer["verification_status"] == "pending"
        assert answer["pages"] == [THE_PAGE]
        carried = answer["conflicts"]
        assert len(carried) == 1 and carried[0]["status"] != "resolved"  # the one on the named page alone
        assert carried[0]["paths"] == [THE_PAGE, "escalations.md"]
        assert carried[0]["sources"] and "quote" in carried[0]["sources"][0]
        assert answer["decisions"] == []

        # The next answer is said from the new view: the decision has settled, the digest moved.
        settled = audit.pin_view(cfg, tmp_path / "pinned2")
        assert settled.decision_version != before.decision_version and len(settled.decisions) == 1
        after = frames((await api.post("/api/query", json={"question": "after"})).text)[-1]
        assert after["decision_version"] == settled.decision_version
        assert after["knowledge_revision"] == settled.knowledge_revision
        assert {d["issue_id"] for d in after["decisions"]} == {d["issue_id"] for d in settled.decisions}
        assert all(d["decision"]["conclusion"] == "采用30分钟" for d in after["decisions"])
        assert after["conflicts"] == []  # nothing of it is left unsettled on that page
        assert after["pages"] == [THE_PAGE]


@pytest.mark.asyncio
async def test_a_page_published_underneath_does_not_reach_the_answer_already_going(tmp_path):
    """What is published while an answer goes on arrives too late for it: the answer is said from
    the knowledge it was pinned to, and the next question from the knowledge as it now stands. The
    rewrite moves the revision at once — and, no Git history holding the evidence's lifetime, it
    lets the issues be seen afresh, so an earlier decision no longer applies either."""
    model = Linked("见 [[entities/order-service]]")
    app, cfg = demo_library(tmp_path, model)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        before = audit.pin_view(cfg, tmp_path / "pinned")
        slow = asyncio.create_task(api.post("/api/query", json={"question": "slow one"}))
        try:
            await asyncio.wait_for(model.entered.wait(), 30)
            page = cfg.wiki_dir / "entities/payment-service.md"  # a page the answer is not said from
            page.write_text(page.read_text(encoding="utf-8") + "\n", encoding="utf-8", newline="\n")
        finally:
            model.release.set()

        answer = frames((await slow).text)[-1]
        assert answer["knowledge_revision"] == before.knowledge_revision  # the publish came too late
        now = audit.pin_view(cfg, tmp_path / "pinned2")
        assert now.knowledge_revision != before.knowledge_revision
        after = frames((await api.post("/api/query", json={"question": "after"})).text)[-1]
        assert after["knowledge_revision"] == now.knowledge_revision  # the next one is said from it
        assert after["pages"] == [THE_PAGE]


@pytest.mark.asyncio
async def test_a_question_given_up_mid_answer_frees_its_place(tmp_path):
    """A reader who walks away while the model is writing costs nothing: the answering is cancelled
    and the place it held is the next question's at once."""
    model = Held()
    async with session(tmp_path, model, qa_concurrency=1) as api:
        slow = asyncio.create_task(api.post("/api/query", json={"question": "slow one"}))
        await asyncio.wait_for(model.entered.wait(), 30)
        slow.cancel()  # the page is closed while the answer is being written
        with pytest.raises(asyncio.CancelledError):
            await slow
        model.release.set()  # the model's own wait ends, if it was left running
        after = await asyncio.wait_for(api.post("/api/query", json={"question": "after"}), 30)
        assert "event: queued" not in after.text and frames(after.text)[-1]["text"] == "answer to after"
        assert model.started == ["slow one", "after"]
