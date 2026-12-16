"""The integrations API and the wiring behind it: which chat channels serve the service, how they
stand, what they run on, and how Feishu is routed between the channel and the compatibility bot."""
import asyncio

import httpx
import pytest

import kwiki.bot as bots
from kwiki.channels import AdapterStatus
from kwiki.channels.feishu import FeishuAdapter
from kwiki.server import MASK

from test_channels import Plugged, lark_event
from test_feishu_bot import Idle, serving
from test_pipeline_e2e import ScriptedLLM
from test_question_answering import service


@pytest.fixture
def plugged(monkeypatch):
    monkeypatch.setattr(bots, "LongConnection", Plugged)
    Plugged.made.clear()
    yield
    Plugged.made.clear()


def running(tmp_path, model, **options):
    """A service whose configuration file is `options`, and the client and app it runs behind."""
    app = service(tmp_path, model, **options)
    return app


@pytest.mark.asyncio
async def test_a_channel_section_gives_the_channel_feishu_and_stands_the_bot_down(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                "app_secret": "s"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        connection, = Plugged.made  # the channel connected, once, as its own configuration says
        assert (connection.app_id, connection.app_secret) == ("cli_x", "s")
        assert app.state.bot.transport is None  # the compatibility bot stood down: one app, one connection
        shown = (await api.get("/api/bot")).json()  # the client protocol, on the channel's standing
        assert (shown["enabled"], shown["state"], shown["detail"]) == (True, "connected", "")
        assert "answering" in shown


@pytest.mark.asyncio
async def test_without_a_channel_section_the_compatibility_bot_serves_as_it_always_has(tmp_path, monkeypatch):
    monkeypatch.setattr(bots, "LongConnection", Idle)  # the bot's connection, stood in for
    app = running(tmp_path, ScriptedLLM(), feishu_bot=True,
                  sync={"feishu": {"app_id": "cli_x", "app_secret": "s"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        assert app.state.bot.transport is not None  # the bot, as before
        shown = (await api.get("/api/bot")).json()
        assert (shown["enabled"], shown["state"]) == (True, "connected")


@pytest.mark.asyncio
async def test_a_channel_switched_off_by_hand_holds_against_the_old_switch(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM(), feishu_bot=True,
                  channels={"feishu": {"enabled": False}}, sync={"feishu": {"app_id": "cli_x",
                                                                           "app_secret": "s"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        assert Plugged.made == [] and app.state.bot.transport is None  # neither serves Feishu
        assert (await api.get("/api/bot")).json()["state"] == "off"


@pytest.mark.asyncio
async def test_saving_a_configuration_brings_the_channel_up_or_down(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        assert Plugged.made == []
        text = (await api.get("/api/config")).json()["text"]
        added = ("channels:\n  feishu:\n    enabled: true\n    app_id: cli_x\n    app_secret: s3cret\n")
        assert (await api.put("/api/config", json={"text": f"{text.rstrip()}\n{added}"})).is_success
        connection, = Plugged.made  # the channel came up with what the save says
        assert (connection.app_id, connection.app_secret) == ("cli_x", "s3cret")
        away = (await api.put("/api/config", json={"text": text})).is_success  # taken back out again
        assert away and connection.stopped and Plugged.made == [connection]


@pytest.mark.asyncio
async def test_the_summary_is_for_anyone_and_the_detail_for_a_maintainer_alone(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                "app_secret": "s"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        summary = (await api.get("/api/integrations/summary")).json()
        assert [{"name": "feishu", "state": "connected"}] == summary  # an entrance, and its standing
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://away") as away:
            assert (await away.get("/api/integrations/summary")).status_code == 200  # anyone may ask
            detail = await away.get("/api/integrations")
            assert detail.status_code == 401  # but only a maintainer may see how it all runs
        detail = (await api.get("/api/integrations")).json()  # the machine itself is the maintainer
        channel, = detail["channels"]
        assert (channel["name"], channel["state"], channel["installed"]) == ("feishu", "connected", True)
        assert channel["settings"]["app_id"] == "cli_x"
        assert channel["settings"]["app_secret"] == MASK  # the secret never leaves as itself
        assert channel["settings"]["enabled"] is True
        assert {"taken", "answered", "failed", "success_rate", "seconds_median", "started_at",
                "answering"} <= set(channel["metrics"])
        assert detail["mcp"]["endpoint"] == "/mcp" and detail["mcp"]["read"] is False


@pytest.mark.asyncio
async def test_the_configuration_is_tested_against_the_platform_without_being_started(tmp_path, plugged,
                                                                                      monkeypatch):
    asked = []
    monkeypatch.setattr(FeishuAdapter, "test_connection",
                        lambda self, config: asked.append(config) or
                        __import__("kwiki.channels", fromlist=["AdapterStatus"]).AdapterStatus(
                            "feishu", enabled=True, installed=True, state="connected", detail="配置已验证"))
    app = running(tmp_path, ScriptedLLM(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                "app_secret": "s"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        reply = await api.post("/api/integrations/channels/feishu/test")
        assert reply.status_code == 200 and reply.json()["detail"] == "配置已验证"
        asked, = asked
        assert (asked["app_id"], asked["enabled"]) == ("cli_x", True)  # the configuration as it stands
        assert len(Plugged.made) == 1  # the lifespan's connection alone: the test started nothing
        assert (await api.post("/api/integrations/channels/teams/test")).status_code == 404


@pytest.mark.asyncio
async def test_a_reconnect_is_asked_for_once_and_only_what_runs(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        refused = await api.post("/api/integrations/channels/feishu/reconnect")
        assert refused.status_code == 409  # nothing running: nothing to reconnect
        text = (await api.get("/api/config")).json()["text"]
        added = "channels:\n  feishu:\n    enabled: true\n    app_id: cli_x\n    app_secret: s\n"
        assert (await api.put("/api/config", json={"text": f"{text.rstrip()}\n{added}"})).is_success
        first, = Plugged.made
        assert (await api.post("/api/integrations/channels/feishu/reconnect")).json() == {"reconnected": "started"}
        await asyncio.sleep(0.1)
        assert len(Plugged.made) == 2 and first.stopped  # connected again, as it is configured
        # a reconnect in flight takes the next ask into itself
        app.state.channels._reconnecting.add("feishu")
        assert (await api.post("/api/integrations/channels/feishu/reconnect")).json() == {"reconnected": "merged"}
        app.state.channels._reconnecting.discard("feishu")


@pytest.mark.asyncio
async def test_a_question_on_the_channel_is_answered_and_counted(tmp_path, plugged):
    """A question the channel takes is answered by the shared service, on the same concurrency the
    page uses, and counted as the integrations page counts: taken, answered, how long it took."""
    from test_feishu_bot import Recording

    async with serving(tmp_path, Recording(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                  "app_secret": "s"}}) as (app, api):
        connection, = Plugged.made
        connection.delivers(lark_event())
        for _ in range(600):  # the card is rewritten as the answer goes on
            if connection.rewrites:
                break
            await asyncio.sleep(0.05)
        message, cards = connection.rewrites[-1]
        assert cards["header"]["template"] == "green"  # the answer, on the card the channel wrote
        metrics = (await api.get("/api/integrations")).json()["channels"][0]["metrics"]
        assert (metrics["taken"], metrics["answered"], metrics["failed"]) == (1, 1, 0)
        assert metrics["seconds_median"] is not None and metrics["last_delivered_at"] is not None


@pytest.mark.asyncio
async def test_a_question_that_cannot_be_answered_is_counted_as_a_failure(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                "app_secret": "s"}})  # no wiki built
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        connection, = Plugged.made
        connection.delivers(lark_event())
        for _ in range(300):
            if connection.rewrites:
                break
            await asyncio.sleep(0.05)
        message, cards = connection.rewrites[-1]
        assert cards["header"]["template"] == "red" and "知识库还没有构建" in cards["body"]["elements"][0]["content"]
        metrics = (await api.get("/api/integrations")).json()["channels"][0]["metrics"]
        assert (metrics["taken"], metrics["answered"], metrics["failed"]) == (1, 0, 1)
        assert "知识库还没有构建" in metrics["recent_error"]
