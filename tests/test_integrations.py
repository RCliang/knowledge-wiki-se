"""The integrations API and the wiring behind it: which chat channels serve the service, how they
stand, what they run on, and how Feishu is routed between the channel and the compatibility bot."""
import asyncio
from pathlib import Path

import httpx
import pytest

import kwiki.bot as bots
from kwiki.channels import AdapterStatus
from kwiki.channels.feishu import FeishuAdapter
from kwiki.server import MASK, create_app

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
        assert summary[0] == {"name": "feishu", "state": "connected"}  # an entrance, and its standing
        assert summary[1]["name"] == "slack"  # slack too — saying what it needs, when it does
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://away") as away:
            assert (await away.get("/api/integrations/summary")).status_code == 200  # anyone may ask
            detail = await away.get("/api/integrations")
            assert detail.status_code == 401  # but only a maintainer may see how it all runs
        detail = (await api.get("/api/integrations")).json()  # the machine itself is the maintainer
        channel = detail["channels"][0]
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


# --- saving through the forms, safely -----------------------------------------------------------------

from kwiki.config import load_config


@pytest.mark.asyncio
async def test_a_form_saves_its_fields_and_the_comments_and_layout_stay(tmp_path, plugged):
    settings = tmp_path / "config.yaml"
    settings.write_text("# 服务的配置：这些注释在表单保存后要还在\nbatch_tokens: 60  # 每批的 token 数\n"
                        f"workspace: {tmp_path / 'ws'}\n", encoding="utf-8", newline="\n")
    app = create_app(settings, client_factory=lambda _: ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        version = (await api.get("/api/integrations")).json()["version"]
        reply = await api.put("/api/integrations/channels/feishu", json={
            "version": version, "enabled": True, "app_id": "cli_x", "app_secret": "s3cret",
            "reply_scope": "p2p"})
        assert reply.status_code == 200 and reply.json()["state"] == "connected"
        connection, = Plugged.made
        assert (connection.app_id, connection.app_secret) == ("cli_x", "s3cret")
        # the file grew the section as it is written, and the comments and layout of the rest stayed
        raw = settings.read_text(encoding="utf-8")
        assert raw.startswith("# 服务的配置：这些注释在表单保存后要还在\nbatch_tokens: 60  # 每批的 token 数\n")
        assert "channels:\n  feishu:\n    enabled: true\n    app_id: cli_x\n    app_secret: s3cret\n    reply_scope: p2p\n" in raw
        # the form is answered with the file's new version, and an old version is refused
        assert (await api.put("/api/integrations/channels/feishu", json={
            "version": version, "enabled": False})).status_code == 409


@pytest.mark.asyncio
async def test_a_form_leaves_what_it_does_not_name_and_takes_out_what_it_names_null(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                "app_secret": "s3cret"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        version = (await api.get("/api/integrations")).json()["version"]
        reply = await api.put("/api/integrations/channels/feishu", json={
            "version": version, "app_secret": MASK, "reply_scope": "p2p"})
        assert reply.status_code == 200
        raw = (tmp_path / "config.yaml").read_text(encoding="utf-8")
        assert "app_secret: s3cret" in raw  # the mask kept what was there
        assert "reply_scope: p2p" in raw and "enabled: true" in raw  # untouched fields untouched
        # null takes the keys out; a channel still switched on without its credentials is refused
        cleared = await api.put("/api/integrations/channels/feishu", json={
            "version": (await api.get("/api/integrations")).json()["version"], "app_id": None,
            "app_secret": None})
        assert cleared.status_code == 422 and "没有配置" in cleared.json()["detail"]
        # taken out with the switch, they go — and the channel stands down
        reply = await api.put("/api/integrations/channels/feishu", json={
            "version": (await api.get("/api/integrations")).json()["version"], "app_id": None,
            "app_secret": None, "enabled": False})
        assert reply.status_code == 200 and reply.json()["state"] == "disabled"
        raw = (tmp_path / "config.yaml").read_text(encoding="utf-8")
        assert "app_id" not in raw and "app_secret" not in raw
        # a field the channel has not declared is refused outright
        assert (await api.put("/api/integrations/channels/feishu", json={
            "version": (await api.get("/api/integrations")).json()["version"],
            "allowed_workspaces": ["T1"]})).status_code == 422


@pytest.mark.asyncio
async def test_a_form_with_a_stale_version_is_refused_not_written(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        stale = await api.put("/api/integrations/channels/feishu", json={
            "version": "an-old-version", "enabled": True, "app_id": "cli_x", "app_secret": "s"})
        assert stale.status_code == 409 and "刷新" in stale.json()["detail"]
        assert Plugged.made == []  # nothing was written, nothing was connected
        assert "channels" not in (tmp_path / "config.yaml").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_a_candidate_that_cannot_run_is_refused_with_its_reason(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        version = (await api.get("/api/integrations")).json()["version"]
        half = await api.put("/api/integrations/channels/feishu", json={
            "version": version, "enabled": True, "app_id": "cli_x"})  # one of a pair
        assert half.status_code == 422 and "成对" in half.json()["detail"]
        broken = await api.put("/api/integrations/channels/feishu", json={
            "version": version, "enabled": "maybe"})
        assert broken.status_code == 422
        empty_workspaces = await api.put("/api/integrations/channels/slack", json={
            "version": version, "enabled": True, "bot_token": "xoxb-tokens-1",
            "app_token": "xapp-tokens-1"})
        assert empty_workspaces.status_code == 422 and "工作区" in empty_workspaces.json()["detail"]
        assert Plugged.made == []  # nothing started on the strength of what was refused


@pytest.mark.asyncio
async def test_a_token_made_here_is_said_once_and_takes_effect_at_once(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        version = (await api.get("/api/integrations")).json()["version"]
        made = await api.put("/api/integrations/mcp", json={"version": version, "role": "read",
                                                            "generate": True})
        assert made.status_code == 200 and made.headers["cache-control"] == "no-store"
        token = made.json()["token"]
        assert len(token) == 64
        raw = (tmp_path / "config.yaml").read_text(encoding="utf-8")
        assert f"mcp_token: {token}" in raw  # written for the service, spelled as it is
        assert load_config(tmp_path / "config.yaml").mcp_token == token  # and in force at once
        # said once: the integrations never show it, only that it is there
        shown = (await api.get("/api/integrations")).json()["mcp"]
        assert shown["read"] is True and token not in str(shown)
        # one submission cannot become two: the same version again is refused
        again = await api.put("/api/integrations/mcp", json={"version": version, "role": "read",
                                                             "generate": True})
        assert again.status_code == 409
        # taken out, it closes what it opened — and the old token no longer opens it
        out = await api.put("/api/integrations/mcp", json={
            "version": (await api.get("/api/integrations")).json()["version"], "role": "read",
            "clear": True})
        assert out.status_code == 200 and out.json()["read"] is False
        assert load_config(tmp_path / "config.yaml").mcp_token == ""
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        headers = {"Accept": "application/json", "Authorization": f"Bearer {token}"}
        assert (await api.post("/mcp", json=rpc, headers=headers)).status_code == 404  # closed again


@pytest.mark.asyncio
async def test_a_hand_set_token_is_checked_as_the_file_is_saved(tmp_path, plugged):
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        version = (await api.get("/api/integrations")).json()["version"]
        weak = await api.put("/api/integrations/mcp", json={"version": version, "role": "read",
                                                            "value": "short"})
        assert weak.status_code == 422 and "at least 8" in weak.json()["detail"]
        same = await api.put("/api/integrations/mcp", json={"version": version, "role": "operate",
                                                            "value": "one-token-0123456789"})
        assert same.status_code == 200
        clash = await api.put("/api/integrations/mcp", json={
            "version": (await api.get("/api/integrations")).json()["version"], "role": "read",
            "value": "one-token-0123456789"})
        assert clash.status_code == 422 and "must differ" in clash.json()["detail"]


@pytest.mark.asyncio
async def test_a_read_only_mount_refuses_the_save_and_leaves_the_running_state_alone(tmp_path, plugged,
                                                                                    monkeypatch):
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        version = (await api.get("/api/integrations")).json()["version"]
        settings = tmp_path / "config.yaml"
        real = create_app.__globals__["write_text"]

        def refusing(path, content):
            if Path(path) == settings:  # the configuration's own mount is read-only
                raise OSError("read-only file system")
            return real(path, content)

        import kwiki.server as serving
        monkeypatch.setattr(serving, "write_text", refusing)
        refused = await api.put("/api/integrations/channels/feishu", json={
            "version": version, "enabled": True, "app_id": "cli_x", "app_secret": "s"})
        assert refused.status_code == 422 and "cannot be written" in refused.json()["detail"]
        assert Plugged.made == []  # the running state is unchanged
        assert "channels" not in settings.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_without_the_sdk_the_service_starts_and_the_channel_says_so(tmp_path, plugged, monkeypatch):
    """A service without the platform's SDK installed still starts, still serves its pages, and
    the channel says what is missing instead of failing anything."""
    import sys as system
    monkeypatch.setitem(system.modules, "lark_oapi", None)  # as though it were not installed
    app = running(tmp_path, ScriptedLLM(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                "app_secret": "s"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        assert (await api.get("/api/integrations/summary")).status_code == 200  # the service is up
        channel = (await api.get("/api/integrations")).json()["channels"][0]
        assert (channel["installed"], channel["state"]) == (False, "missing_dependency")
        assert Plugged.made == []  # no connection was started without the SDK
        assert (await api.get("/api/bot")).json()["state"] == "off"


@pytest.mark.asyncio
async def test_a_save_beside_a_running_write_is_refused(tmp_path, plugged):
    """A form saved while a build or another write holds the writer is refused with 409, and
    nothing of it reaches the file."""
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        await app.state.builds.writer.acquire()  # as a running build holds it
        version = (await api.get("/api/integrations")).json()["version"]
        beside = await api.put("/api/integrations/channels/feishu", json={
            "version": version, "enabled": True, "app_id": "cli_x", "app_secret": "s"})
        assert beside.status_code == 409
        app.state.builds.writer.release()
        assert "channels" not in (tmp_path / "config.yaml").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_a_saved_configuration_that_cannot_be_applied_is_rolled_back(tmp_path, plugged, monkeypatch):
    """The file is saved, and applying it to the running service fails: the file goes back to what
    it was, the service with it, and the maintainer is told — the save never stands half-applied."""
    app = running(tmp_path, ScriptedLLM(), channels={"feishu": {"enabled": True, "app_id": "cli_x",
                                                                "app_secret": "s"}})
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        was = (tmp_path / "config.yaml").read_text(encoding="utf-8")
        connection, = Plugged.made

        import kwiki.channels.manager as managed
        real = managed.ChannelManager.apply

        def refusing(self, name, config, force=False):
            if config.get("app_secret") == "s2":
                raise RuntimeError("the platform would not take the new credentials")
            return real(self, name, config, force=force)

        monkeypatch.setattr(managed.ChannelManager, "apply", refusing)
        version = (await api.get("/api/integrations")).json()["version"]
        failed = await api.put("/api/integrations/channels/feishu", json={
            "version": version, "app_secret": "s2"})
        assert failed.status_code == 503 and "回滚" in failed.json()["detail"]
        assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == was  # the file as it was
        assert connection.app_secret == "s"  # and the connection still on the old credentials
        assert (await api.get("/api/integrations/summary")).json()[0]["state"] == "connected"


@pytest.mark.asyncio
async def test_the_mcp_standing_is_shown_field_by_field_with_its_sources(tmp_path):
    """Each field says where its value comes from — the environment above the file above the
    default — and whether the page may write it; the examples carry the token as a stand-in."""
    app = running(tmp_path, ScriptedLLM(), public_url="https://kb.example.com",
                  mcp_token="read-token-0123456789")
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        standing = (await api.get("/api/integrations/mcp")).json()
        assert standing["endpoint"] == "/mcp" and standing["version"]
        assert standing["read"] == {"configured": True, "source": "file", "editable": True}
        assert standing["operate"] == {"configured": False, "source": "default", "editable": True}
        assert standing["public_url"] == {"value": "https://kb.example.com", "source": "file",
                                          "editable": True}
        assert "Bearer <TOKEN>" in standing["examples"]["claude"]  # a stand-in, never a real one
        assert standing["examples"]["cursor"].startswith("{")
        assert "https://kb.example.com/mcp" in standing["examples"]["python"]


@pytest.mark.asyncio
async def test_a_field_the_environment_holds_is_read_only_on_the_page(tmp_path, monkeypatch):
    """The environment overrides the file, so the page cannot write the field — it is shown as
    held by the environment, and a form that names it is refused with 422."""
    monkeypatch.setenv("KW_MCP_TOKEN", "from-the-environment")
    monkeypatch.setenv("KW_PUBLIC_URL", "https://env.example.com")
    app = running(tmp_path, ScriptedLLM())
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        standing = (await api.get("/api/integrations/mcp")).json()
        assert standing["read"] == {"configured": True, "source": "env", "editable": False}
        assert standing["public_url"]["source"] == "env" and not standing["public_url"]["editable"]
        version = (await api.get("/api/config")).json()  # hmm — the version is not shown here
        refused = await api.put("/api/integrations/mcp", json={"role": "read",
                                                               "value": "typed-over-012345678"})
        assert refused.status_code == 422 and "环境变量" in refused.json()["detail"]
        address = await api.put("/api/integrations/mcp", json={"public_url": "https://typed.example.com"})
        assert address.status_code == 422 and "KW_PUBLIC_URL" in address.json()["detail"]
        # an untouched field still writes as before: the operate token is the file's to hold
        made = await api.put("/api/integrations/mcp", json={"version": standing["version"],
                                                            "role": "operate", "generate": True})
        assert made.status_code == 200
