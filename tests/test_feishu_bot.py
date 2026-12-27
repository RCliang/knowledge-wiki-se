"""The Feishu bot: what it takes for a question, the cards it sends and rewrites, what a follow-up
is read with, and the connection it keeps to Feishu. Feishu itself is stood in for; reading its
events and writing its requests is the SDK's own code."""
import asyncio
import contextlib
import json
import re
import time
from types import SimpleNamespace

import httpx
import pytest

import lark_oapi.ws.client as ws_client
from kwiki import bot as bots
from kwiki.server import create_app

from test_pipeline_e2e import ScriptedLLM, _resp
from test_question_answering import Held, frames, service
from test_sync_publication import until

OWN_LOOP = ws_client.loop  # what the SDK's module keeps, to be put back after a test moved it
ANSWER = "存在口径冲突：公司口径 2.24 亿美元 [source: doc-a | as-of: 2024-02-28]，分析师口径 1.98 亿美元 [source: doc-b | as-of: 2024-05-14]。"


class Feishu:
    """Feishu's messaging, stood in for: what was asked of it, and yes to all of it."""

    def __init__(self):
        self.created, self.patched, self.takes = [], [], True
        self.im = SimpleNamespace(v1=SimpleNamespace(message=SimpleNamespace(acreate=self._create, apatch=self._patch)))

    async def _create(self, request):
        self.created.append(request)
        if not self.takes:
            return SimpleNamespace(success=lambda: False, code=230027, msg="no permission", data=None)
        return SimpleNamespace(success=lambda: True, code=0, msg="ok",
                               data=SimpleNamespace(message_id=f"om_{len(self.created)}"))

    async def _patch(self, request):
        self.patched.append(request)
        return SimpleNamespace(success=lambda: self.takes, code=0 if self.takes else 230020, msg="limited", data=None)

    @property
    def cards(self):
        """The cards sent, each once sent and once rewritten."""
        return [json.loads(request.request_body.content) for request in self.created + self.patched]


class Idle(bots.LongConnection):
    """The connection as a test has it: no thread to Feishu, only the dispatcher and what Feishu is asked."""

    def __init__(self, app_id, app_secret):
        super().__init__(app_id, app_secret)
        self.feishu = Feishu()
        self.api = self.feishu
        self.handler = self.stopped = None

    def start(self, receive):
        self.handler = self._handler(receive)

    def stop(self):
        self.stopped, self.handler = True, None

    def state(self):
        return {"state": "connected", "detail": ""}


@pytest.fixture
def no_feishu(monkeypatch):
    monkeypatch.setattr(bots, "LongConnection", Idle)
    yield


class Connection:
    """The SDK's long-connection client, stood in for: as the real one, it takes over the loop its
    module keeps, and can only be stopped from outside that loop."""
    made = []

    def __init__(self, app_id, app_secret, event_handler=None, log_level=None):
        self.handler, self._conn, self.disconnects, self.started = event_handler, None, 0, False
        self.refused = app_secret == "wrong"
        Connection.made.append(self)

    def start(self):
        self.started = True
        try:
            ws_client.loop.run_until_complete(self._connect())
            ws_client.loop.create_task(self._receive())
            ws_client.loop.run_until_complete(asyncio.sleep(3600))
        except RuntimeError:
            pass  # the loop was stopped from outside: how it is put away

    async def _connect(self):
        if self.refused:
            raise bots.ClientException(1, "app secret is not right")
        self._conn = object()

    async def _receive(self):
        await asyncio.Event().wait()  # for as long as the connection stands

    async def _disconnect(self):
        self.disconnects += 1
        self._conn = None


@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.setattr(bots.lark.ws, "Client", Connection)
    Connection.made.clear()
    yield
    ws_client.loop = OWN_LOOP


def event(text="读超时是多少？", chat="oc_1", asker="ou_alice", message="om_1", kind="p2p", sender="user",
          sort="text", content=None):
    """A message-receive event as the SDK hands it to the handler."""
    said = content if content is not None else (json.dumps({"text": text}) if sort == "text" else "{}")
    return SimpleNamespace(event=SimpleNamespace(
        message=SimpleNamespace(chat_id=chat, chat_type=kind, message_type=sort, message_id=message, content=said),
        sender=SimpleNamespace(sender_type=sender, sender_id=SimpleNamespace(open_id=asker))))


def wire(message=None, sender=None):
    """The same event as Feishu puts it on the connection: Alice's question in her private chat,
    unless other parts are given."""
    return {"schema": "2.0",
            "header": {"event_id": "e_1", "event_type": "im.message.receive_v1", "create_time": "1608725989000",
                       "token": "", "app_id": "cli_x", "tenant_key": "2ca1"},
            "event": {"sender": sender or {"sender_id": {"open_id": "ou_alice"}, "sender_type": "user"},
                      "message": message or {"message_id": "om_1", "chat_id": "oc_1", "chat_type": "p2p",
                                             "message_type": "text", "content": json.dumps({"text": "读超时是多少？"})}}}


def said(text, message="om_1", chat="oc_1"):
    """The message part of an event for a text sent in a private chat."""
    return {"message_id": message, "chat_id": chat, "chat_type": "p2p", "message_type": "text",
            "content": json.dumps({"text": text})}


async def switched_on(api, more=""):
    """Turns the bot on through the configuration, as it is done on the page."""
    text = (await api.get("/api/config")).json()["text"]
    added = ("feishu_bot: true\npublic_url: https://kb.example.com\n"
             "sync:\n  feishu:\n    app_id: cli_x\n    app_secret: s3cret\n" + more)
    assert (await api.put("/api/config", json={"text": f"{text.rstrip()}\n{added}"})).is_success


@contextlib.asynccontextmanager
async def serving(tmp_path, model, built=True, **options):
    """A running service, with a wiki built from one uploaded document unless `built` says not to."""
    app = service(tmp_path, model, **options)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        if built:
            assert (await api.post("/api/docs/upload", files={"file": ("doc-a.md", b"design")})).is_success
            run_id = (await api.post("/api/runs/build", json={"mode": "full"})).json()["run_id"]
            assert "event: done" in (await asyncio.wait_for(api.get(f"/api/runs/{run_id}/events"), 90)).text
        yield app, api


async def feishu_sends(app, what):
    """Feishu hands over one message event through the SDK's dispatcher; returns when the bot is done
    with it. What is waited for is that one more message has been dealt with since, not that the
    count passed through exactly one more value: a message waiting behind this one is dealt with in
    the same breath, and a check that pauses can miss the value in between."""
    bot = app.state.bot
    dealt = bot.dealt
    bot.transport.handler._do_without_validation(json.dumps(what).encode("utf-8"))
    await until(lambda: bot.dealt > dealt)


class Recording(ScriptedLLM):
    """ScriptedLLM that keeps each question the analyst was asked, with what it was sent along with."""

    def __init__(self, answer=ANSWER):
        super().__init__()
        self.questions, self.answer = [], answer

    async def _create(self, messages, tools=None, **kwargs):
        if "只读问答的技术分析师 Agent" in messages[0]["content"]:
            self.questions.append([dict(m) for m in messages])  # a copy: the runner goes on adding to its own
            if any(m["role"] == "tool" for m in messages):
                return _resp(self.answer)
        return await super()._create(messages, tools, **kwargs)


def turned_on(*events, public_url="https://kb.example.com"):
    """A bot connected to Feishu stood in for, whose questions are answered with `events`."""
    async def answer(question, history):
        for item in events:
            yield item
    bot = bots.FeishuBot(answer)
    bot.configure(True, "cli_x", "s3cret", public_url=public_url, turns=2, chars=1000)
    return bot


# What is taken for a question -----------------------------------------------------------------------

def test_only_a_person_s_text_in_a_private_chat_is_a_question():
    asked = bots.asked_of(event())
    assert (asked.question, asked.chat, asked.asker, asked.message) == ("读超时是多少？", "oc_1", "ou_alice", "om_1")
    assert bots.asked_of(event(text="  写超时呢？ \n")).question == "写超时呢？"
    assert bots.asked_of(event(kind="group")) is None  # a group chat is not answered this time
    assert bots.asked_of(event(sort="image", content='{"image_key": "img_x"}')) is None
    assert bots.asked_of(event(sender="bot")) is None
    assert bots.asked_of(event(text="   ")) is None
    assert bots.asked_of(event(content="not json")) is None
    assert bots.asked_of(SimpleNamespace(event=None)) is None  # nothing in it to read


def test_an_answer_is_made_what_a_card_can_show():
    answer = "## 两种口径\n\n公司口径 2.24 亿美元。\n\n| 口径 | 金额 |\n|---|---|\n| 公司 | 2.24 |\n\n```\n# 不是标题\n| a | b |\n```\n尾注"
    assert bots.for_card(answer) == (
        "**两种口径**\n\n公司口径 2.24 亿美元。\n\n```\n| 口径 | 金额 |\n|---|---|\n| 公司 | 2.24 |\n```\n\n"
        "```\n# 不是标题\n| a | b |\n```\n尾注")
    assert bots.for_card("一行里没有可以改的。") == "一行里没有可以改的。"
    # A page an answer links to goes by its name: the card links such pages further down.
    assert bots.for_card("详见 [[acme]] 和 [[acme|艾克米]]。") == "详见 acme 和 艾克米。"


# The cards ------------------------------------------------------------------------------------------

def test_the_first_cards_say_that_the_question_is_being_seen_to():
    looking = bots.looking("读超时是多少？")
    assert looking["header"] == {"title": {"tag": "plain_text", "content": "读超时是多少？"}, "template": "blue"}
    assert looking["body"]["elements"] == [{"tag": "markdown", "content": "正在查…"}]
    assert bots.waiting("读超时是多少？", 1)["body"]["elements"][0]["content"] == "排队中，前面还有 1 个问题。"
    assert "正在等前面的问题答完" in bots.waiting("读超时是多少？", 0)["body"]["elements"][0]["content"]
    question = "很长的" * 40 + "问题"
    assert bots.looking(question)["header"]["title"]["content"] == "很长的" * 19 + "很长…"
    assert bots.looking("换\n行的 问题")["header"]["title"]["content"] == "换 行的 问题"


def test_the_card_of_an_answer_numbers_its_citations_and_links_what_can_be_opened():
    sources = [{"doc_slug": "doc-a", "title": "支付网关方案.md", "url": "https://feishu.cn/docx/a"},
               {"doc_slug": "doc-b", "title": "库存说明.md", "url": None}]
    card = bots.answered("读超时是多少？", ANSWER, sources, ["entities/acme.md"], "https://kb.example.com/", 75, 4)
    assert card["header"]["template"] == "green"
    assert card["body"]["elements"] == [
        {"tag": "markdown", "content": "存在口径冲突：公司口径 2.24 亿美元 [1]，分析师口径 1.98 亿美元 [2]。"},
        {"tag": "hr"},
        {"tag": "markdown", "content": "**出处**\n[1] [支付网关方案.md](https://feishu.cn/docx/a)\n[2] 库存说明.md"},
        {"tag": "hr"},
        {"tag": "markdown", "content": "**提到的页面**\n[acme](https://kb.example.com/#/wiki/entities/acme.md)"},
        {"tag": "markdown", "content": "<font color='grey'>用时 1 分 15 秒 · 4 步 · [在网页里提问](https://kb.example.com/#/query)</font>"},
    ]
    # Without an address for the pages there is nothing to open, and without pages nothing to name.
    bare = bots.answered("读超时是多少？", ANSWER, sources, [], "", 12)["body"]["elements"]
    assert len(bare) == 4 and "<font color='grey'>用时 12 秒</font>" in bare[-1]["content"]


def test_a_part_of_a_document_cited_counts_as_the_document_and_an_unknown_citation_is_marked():
    sources = [{"doc_slug": "doc-b", "title": "b", "url": None}]
    card = bots.answered("q", "甲 [source: doc-b-part2] 乙 [source: doc-zz]", sources, [])
    assert card["body"]["elements"][0]["content"] == "甲 [1] 乙 [?]"


def test_an_answer_that_the_wiki_does_not_hold_says_so_and_is_not_dressed_up_as_one():
    card = bots.answered("q", "**知识库中未收录（Not in the wiki）**。需要补充接口文档。", [], [])
    assert card["header"]["template"] == "grey"
    assert bots.answered("q", "有答案。", [], [])["header"]["template"] == "green"


def test_an_answer_too_long_for_its_card_is_cut_and_a_failure_says_why():
    cut = bots.answered("q", "字" * 7000, [], [])["body"]["elements"][0]["content"]
    assert len(cut) < 6100 and cut.endswith("（回答太长，卡片里只放得下前面这一部分。）")
    failed = bots.failed("q", "model endpoint unreachable\n\nTraceback …")
    assert failed["header"]["template"] == "red"
    assert failed["body"]["elements"][0]["content"] == "没有答上来：model endpoint unreachable Traceback …"
    assert "还没有构建" in bots.unbuilt("q")["body"]["elements"][0]["content"]


# What a follow-up is read with ----------------------------------------------------------------------

def test_a_chat_keeps_what_was_asked_for_a_follow_up_and_lets_go_of_it_when_quiet():
    now = [1000.0]
    chats = bots.Conversations(idle=60, clock=lambda: now[0])
    assert chats.history("oc_1", 5, 1000) == []
    chats.remember("oc_1", "读超时呢？", "3 秒。" + "长" * 900, keep=2)
    chats.remember("oc_1", "那写超时呢？", "5 秒。", keep=2)
    # The latest turn stays even when it is long on its own; an older one goes when the two do not fit.
    assert chats.history("oc_1", 5, 1000) == [{"question": "读超时呢？", "answer": "3 秒。" + "长" * 900},
                                              {"question": "那写超时呢？", "answer": "5 秒。"}]
    assert chats.history("oc_1", 5, 900) == [{"question": "那写超时呢？", "answer": "5 秒。"}]
    assert chats.history("oc_2", 5, 1000) == []  # another chat has asked nothing
    now[0] += 61
    assert chats.history("oc_1", 5, 1000) == []


def test_a_message_feishu_sends_again_is_taken_once():
    seen = bots.Seen(room=2)
    assert seen.take("om_1") and not seen.take("om_1") and seen.take("om_2") and seen.take("om_3")
    assert seen.take("om_1")  # the first has fallen out of what is remembered
    seen.take("om_4")
    seen.give_back("om_3")
    assert seen.take("om_3")


# The bot with Feishu stood in for -------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_question_sent_to_the_bot_is_answered_in_one_card(tmp_path, no_feishu):
    model = Recording()
    async with serving(tmp_path, model) as (app, api):
        await switched_on(api)
        connection = app.state.bot.transport
        await feishu_sends(app, wire())
        asked, = connection.feishu.created
        assert asked.receive_id_type == "open_id" and asked.request_body.receive_id == "ou_alice"
        assert asked.request_body.uuid == "om_1" and asked.request_body.msg_type == "interactive"
        cards = connection.feishu.cards
        assert cards[0]["header"]["template"] == "blue" and cards[0]["body"]["elements"][0]["content"] == "正在查…"
        assert [request.message_id for request in connection.feishu.patched] == ["om_1"] * (len(cards) - 1)
        final = cards[-1]
        assert final["header"] == {"title": {"tag": "plain_text", "content": "读超时是多少？"}, "template": "green"}
        assert final["body"]["elements"][0]["content"] == "存在口径冲突：公司口径 2.24 亿美元 [1]，分析师口径 1.98 亿美元 [2]。"
        assert final["body"]["elements"][2]["content"] == "**出处**\n[1] doc-a.md\n[2] doc-b"
        assert re.search(r"用时不到 1 秒 · 2 步 · \[在网页里提问\]", final["body"]["elements"][-1]["content"])
        assert (await api.get("/api/bot")).json() == {"enabled": True, "state": "connected", "detail": "", "answering": 0}


@pytest.mark.asyncio
async def test_a_message_sent_again_and_a_group_chat_cost_no_answer(tmp_path, no_feishu):
    async with serving(tmp_path, Recording()) as (app, api):
        await switched_on(api)
        connection = app.state.bot.transport
        await feishu_sends(app, wire())
        await feishu_sends(app, wire())  # Feishu was not sure the first was taken care of
        group = wire(message={"message_id": "om_2", "chat_id": "oc_group", "chat_type": "group", "message_type": "text",
                              "content": json.dumps({"text": "@_user_1 读超时呢"})},
                     sender={"sender_id": {"open_id": "ou_bob"}, "sender_type": "user"})
        connection.handler._do_without_validation(json.dumps(group).encode("utf-8"))
        await asyncio.sleep(0.05)
        assert len(connection.feishu.created) == 1


@pytest.mark.asyncio
async def test_a_follow_up_is_read_with_what_was_asked_before_in_that_chat(tmp_path, no_feishu):
    model = Recording()
    async with serving(tmp_path, model) as (app, api):
        await switched_on(api)
        await feishu_sends(app, wire())
        await feishu_sends(app, wire(message=said("那另一个口径呢？", "om_2")))
        follow_up, = [m for m in model.questions if m[-1]["content"] == "那另一个口径呢？"]
        assert [(m["role"], m["content"]) for m in follow_up[1:]] == [
            ("user", "读超时是多少？"), ("assistant", ANSWER), ("user", "那另一个口径呢？")]
        await feishu_sends(app, wire(message=said("读超时是多少？", "om_3", "oc_2"),
                                     sender={"sender_id": {"open_id": "ou_bob"}, "sender_type": "user"}))
        fresh = [m for m in model.questions if m[-1]["content"] == "读超时是多少？"]
        assert [len(m) for m in fresh] == [2, 2]  # the second was asked in another chat: nothing goes with it


@pytest.mark.asyncio
async def test_a_question_waiting_its_turn_says_so_on_its_card(tmp_path, no_feishu):
    model = Held()
    async with serving(tmp_path, model, qa_concurrency=1) as (app, api):
        await switched_on(api)
        connection = app.state.bot.transport
        first = asyncio.create_task(feishu_sends(app, wire(message=said("slow 读超时是多少？"))))
        try:
            await asyncio.wait_for(model.entered.wait(), 30)
            connection.handler._do_without_validation(json.dumps(wire(message=said("写超时呢？", "om_2", "oc_2"))).encode("utf-8"))
            await until(lambda: len(connection.feishu.patched) == 1)
        finally:
            model.release.set()
        await first
        await until(lambda: app.state.bot.dealt == 2)  # the second has had its answer too
        cards = connection.feishu.cards
        # Two cards were sent, then the second was told its place in line, then each got its answer.
        assert cards[2]["header"]["template"] == "orange" and cards[2]["body"]["elements"][0]["content"] == "正在等前面的问题答完…"
        assert "answer to slow 读超时是多少？" in cards[3]["body"]["elements"][0]["content"]
        assert "answer to 写超时呢？" in cards[4]["body"]["elements"][0]["content"]


@pytest.mark.asyncio
async def test_the_page_the_tools_and_the_bot_wait_in_one_queue(tmp_path, no_feishu):
    """One answer at a time for every entrance: a question asked on the page holds the only place,
    and one asked over the MCP tools and one sent to the bot are told they wait, behind it."""
    from test_mcp import READ, Caller

    model = Held()
    async with serving(tmp_path, model, mcp_token=READ, qa_concurrency=1) as (app, api):
        await switched_on(api)
        caller, bot = Caller(api, READ), app.state.bot
        connection = bot.transport
        page = asyncio.create_task(api.post("/api/query", json={"question": "slow one"}))
        await asyncio.wait_for(model.entered.wait(), 30)
        _, asked = await caller.tool("ask_question", question="second")
        connection.handler._do_without_validation(
            json.dumps(wire(message=said("third", message="om_2"))).encode("utf-8"))
        try:
            await until(lambda: len(connection.feishu.patched) == 1)  # the bot has said where its question stands
            _, waiting = await caller.tool("get_answer", question_id=asked["question_id"], wait_seconds=0)
            assert (waiting["state"], waiting["ahead"]) == ("queued", 0)
            said_on_card = connection.feishu.cards[1]["body"]["elements"][0]["content"]
            assert said_on_card == "排队中，前面还有 1 个问题。"
            assert model.started == ["slow one"]  # the only question the model has begun
        finally:
            model.release.set()
        assert "answer to slow one" in (await page).text
        _, taken = await caller.tool("get_answer", question_id=asked["question_id"])
        assert (taken["state"], taken["answer"]) == ("done", "answer to second")
        await until(lambda: bot.dealt == 1)
        assert "answer to third" in connection.feishu.cards[-1]["body"]["elements"][0]["content"]
        assert model.started == ["slow one", "second", "third"]


@pytest.mark.asyncio
async def test_when_feishu_will_not_take_a_card_it_is_not_held_against_the_question(tmp_path, no_feishu):
    async with serving(tmp_path, Recording()) as (app, api):
        await switched_on(api)
        connection = app.state.bot.transport
        connection.feishu.takes = False
        await feishu_sends(app, wire())
        assert connection.feishu.created and not connection.feishu.patched  # nothing to rewrite
        connection.feishu.takes = True
        await feishu_sends(app, wire())  # sent again, now that Feishu takes it
        assert len(connection.feishu.created) == 2 and connection.feishu.cards[-1]["header"]["template"] == "green"


@pytest.mark.asyncio
async def test_without_a_wiki_the_card_says_so(tmp_path, no_feishu):
    async with serving(tmp_path, Recording(), built=False) as (app, api):
        await switched_on(api)
        await feishu_sends(app, wire())
        cards = app.state.bot.transport.feishu.cards
        assert len(cards) == 2 and "还没有构建" in cards[-1]["body"]["elements"][0]["content"]


@pytest.mark.asyncio
async def test_the_pages_an_answer_names_are_linked_so_they_can_be_opened(tmp_path, no_feishu):
    model = Recording(answer="读超时是 3 秒。[source: doc-a | as-of: 2024-02-28] 详见 [[acme]]，另见 [[not-there]]。")
    async with serving(tmp_path, model) as (app, api):
        await switched_on(api)
        # The page is told the same: which pages the answer names.
        stream = (await api.post("/api/query", json={"question": "读超时是多少？"})).text
        answered = [frame for frame in frames(stream) if frame.get("type") == "answer"][-1]
        assert answered["pages"] == ["entities/acme.md"] and answered["outlinks"] == ["acme", "not-there"]
        await feishu_sends(app, wire())
        cards = app.state.bot.transport.feishu.cards
        assert "**提到的页面**\n[acme](https://kb.example.com/#/wiki/entities/acme.md)" in [part.get("content") for part in cards[-1]["body"]["elements"]]


@pytest.mark.asyncio
async def handed(bot, what):
    """The bot is handed one message event; returns when it is done with it."""
    dealt = bot.dealt
    bot.receive(what)
    await until(lambda: bot.dealt == dealt + 1)


@pytest.mark.asyncio
async def test_an_answer_that_fails_or_never_comes_says_so_on_the_card(no_feishu):
    bot = turned_on({"type": "step_start", "step": 1},
                    {"type": "answer", "status": "failed", "text": "", "error": "模型端点不可达"}, public_url="")
    await handed(bot, event())
    card = bot.transport.feishu.cards[-1]
    assert card["header"]["template"] == "red" and card["body"]["elements"][0]["content"] == "没有答上来：模型端点不可达"
    assert bot.conversations.history("oc_1", 2, 100) == []  # a failed turn is not read in context

    bot = turned_on({"type": "error", "error": "connection reset"})
    await handed(bot, event("q", message="om_2"))
    assert bot.transport.feishu.cards[-1]["body"]["elements"][0]["content"] == "没有答上来：connection reset"

    bot = turned_on({"type": "step_start", "step": 1})
    await handed(bot, event("q", message="om_3"))
    assert "这次没有得到回答" in bot.transport.feishu.cards[-1]["body"]["elements"][0]["content"]


# The bot and the configuration ----------------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_bot_is_off_unless_the_configuration_asks_for_it(tmp_path, no_feishu):
    async with serving(tmp_path, Recording()) as (app, api):
        assert (await api.get("/api/bot")).json() == {"enabled": False, "state": "off", "detail": ""}
        assert "feishu_bot: false" not in (await api.get("/api/config")).json()["text"]  # not named: off by default
        text = (await api.get("/api/config")).json()["text"]
        assert (await api.put("/api/config", json={"text": f"{text.rstrip()}\nfeishu_bot: true\n"})).is_success
        on = (await api.get("/api/bot")).json()
        assert (on["enabled"], on["state"]) == (False, "off") and "sync.feishu.app_id" in on["detail"]
        await switched_on(api)
        connection = app.state.bot.transport
        assert (await api.get("/api/bot")).json()["state"] == "connected" and not connection.stopped
        await switched_on(api)  # saved again with the same app: the connection is left alone
        assert app.state.bot.transport is connection
        connection.refused = ValueError("Feishu would not take it")
        await switched_on(api)  # Feishu having refused it, saving again is a new try
        assert app.state.bot.transport is not connection and connection.stopped
        connection = app.state.bot.transport
        await feishu_sends(app, wire())
        text = (await api.get("/api/config")).json()["text"].replace("feishu_bot: true", "feishu_bot: false")
        assert (await api.put("/api/config", json={"text": text})).is_success
        assert connection.stopped and (await api.get("/api/bot")).json() == {"enabled": False, "state": "off", "detail": ""}


@pytest.mark.asyncio
async def test_an_address_that_is_not_one_is_refused(tmp_path):
    async with serving(tmp_path, Recording()) as (app, api):
        text = (await api.get("/api/config")).json()["text"]
        refused = await api.put("/api/config", json={"text": f"{text.rstrip()}\npublic_url: kb.example.com\n"})
        assert refused.status_code == 422 and "public_url" in refused.json()["detail"]
        assert (await api.put("/api/config", json={"text": f"{text.rstrip()}\npublic_url: https://kb.example.com/team/\n"})).is_success


# The connection -------------------------------------------------------------------------------------

def settled(what, seconds=5):
    """Waits for `what` to hold in another thread, and fails when it does not in time."""
    deadline = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.01)


def test_the_connection_runs_on_a_loop_of_its_own_until_it_is_put_away(sdk):
    connection = bots.LongConnection("cli_x", "right")
    connection.start(lambda data: None)
    client = Connection.made[-1]
    settled(lambda: client._conn is not None)
    assert connection.state() == {"state": "connected", "detail": ""}
    assert connection.thread.name == "kwiki-feishu-bot" and connection.loop.is_running()
    thread, loop = connection.thread, connection.loop
    connection.stop()
    assert not thread.is_alive() and loop.is_closed() and client.disconnects == 1 and client._conn is None
    assert connection.state()["state"] == "connecting"  # gone, and not refused
    connection.stop()  # nothing left to put away


def test_a_connection_put_away_at_once_is_put_away_all_the_same(sdk):
    connection = bots.LongConnection("cli_x", "right")
    connection.start(lambda data: None)
    thread, loop = connection.thread, connection.loop
    connection.stop()
    assert not thread.is_alive() and loop.is_closed()


def test_when_feishu_will_not_take_the_app_the_connection_says_why(sdk):
    connection = bots.LongConnection("cli_x", "wrong")
    connection.start(lambda data: None)
    settled(lambda: not connection.thread.is_alive())
    assert connection.state() == {"state": "refused", "detail": "1: app secret is not right"}
    assert connection.loop.is_closed()
    connection.stop()


@pytest.mark.asyncio
async def test_what_reaches_feishu_is_a_card_to_whoever_asked_and_a_rewrite_of_it(no_feishu):
    bot = turned_on({"type": "answer", "status": "ok", "text": "3 秒。", "sources": [], "usage": {}})
    connection = bot.transport
    message = await connection.send(bots.looking("读超时是多少？"), "ou_alice", key="om_1")
    assert message == "om_1"
    sent, = connection.feishu.created
    assert sent.request_body.receive_id == "ou_alice" and sent.request_body.msg_type == "interactive"
    assert json.loads(sent.request_body.content) == bots.looking("读超时是多少？")
    await connection.rewrite("om_1", bots.waiting("读超时是多少？", 2))
    assert connection.feishu.patched[0].message_id == "om_1"
    assert json.loads(connection.feishu.patched[0].request_body.content) == bots.waiting("读超时是多少？", 2)
    connection.feishu.takes = False
    with pytest.raises(RuntimeError, match="230027"):
        await connection.send(bots.looking("q"), "ou_alice")
    with pytest.raises(RuntimeError, match="230020"):
        await connection.rewrite("om_1", bots.looking("q"))


def test_nothing_that_fails_on_the_service_s_side_is_felt_by_feishu(sdk, caplog):
    connection = bots.LongConnection("cli_x", "right")

    def broken(data):
        raise ValueError("went wrong")

    handler = connection._handler(broken)
    # The dispatcher is handed what Feishu puts on the connection, and gives the handler what it read.
    # What fails in there is kept from Feishu, which would otherwise send the message again and again.
    with caplog.at_level("ERROR"):
        assert handler._do_without_validation(json.dumps(wire()).encode("utf-8")) is None
    assert "could not take up a message" in caplog.text
