"""The configuration page works on the file as written: comments and layout survive a save, secrets
are shown masked and kept while the mask is left alone, and the version a save replaces is kept as
one backup."""
import contextlib
import re

import httpx
import pytest

from kwiki.config import load_config
from kwiki.server import MASK, create_app, masked, with_secrets

from test_pipeline_e2e import ScriptedLLM

FILE = """\
# 服务的配置：这些注释在保存后要还在
workspace: {workspace}      # 工作区
batch_tokens: 60            # 每批的 token 数
chars_per_token: 1.0
default_model: {base_url: 'http://127.0.0.1:1/v1', api_key: "sk-live-123", model: fake}  # 一行写完
models:
  qa:
    api_key: sk-qa-456            # 问答用的密钥
sync:
  feishu:
    app_id: cli_x
    app_secret: "${FEISHU_APP_SECRET}"
"""
# What the page is sent instead: the same file, each secret replaced by the mask, quoted as it has
# to be to stay valid YAML.
HIDDEN = f"'{MASK}'"
SHOWN = (FILE.replace('"sk-live-123"', HIDDEN).replace("sk-qa-456", HIDDEN)
         .replace('"${FEISHU_APP_SECRET}"', HIDDEN))


def filled(text, tmp_path):
    return text.replace("{workspace}", str(tmp_path / "ws"))


def written(tmp_path, text=FILE, newline="\n"):
    """A service whose configuration file is `text`, and the path of that file."""
    settings = tmp_path / "config.yaml"
    settings.write_bytes(filled(text, tmp_path).replace("\n", newline).encode("utf-8"))
    return create_app(settings, client_factory=lambda _: ScriptedLLM()), settings


@contextlib.asynccontextmanager
async def running(app):
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        yield api


def test_the_page_is_shown_the_file_as_written_with_its_secrets_masked():
    assert masked(FILE) == SHOWN


def test_secrets_are_found_wherever_they_are_written():
    text = "a: {api_key: \"s1\", app_secret: 's2'}  # two on a line\nb:\n  - verification_token: s3\n"
    shown = f"a: {{api_key: {HIDDEN}, app_secret: {HIDDEN}}}  # two on a line\nb:\n  - verification_token: {HIDDEN}\n"
    assert masked(text) == shown
    assert with_secrets(shown, text) == text  # spelled as the file spelled them, 's2' quotes included


def test_a_secret_that_holds_nothing_is_not_masked():
    empty = "models:\n  vision:\n    api_key:\nsync:\n  feishu:\n    verification_token: null\n"
    assert masked(empty) == empty


def test_a_mask_that_was_left_alone_stands_for_the_secret_there_before():
    assert with_secrets(SHOWN, FILE) == FILE
    typed = SHOWN.replace(f"api_key: {HIDDEN}", "api_key: sk-new", 1)
    assert with_secrets(typed, FILE) == FILE.replace('"sk-live-123"', "sk-new")


def test_a_mask_where_no_secret_was_before_is_refused():
    added = SHOWN.replace("models:\n", f"models:\n  extract:\n    api_key: {HIDDEN}\n")
    with pytest.raises(ValueError, match="models.extract.api_key is still"):
        with_secrets(added, FILE)


@pytest.mark.asyncio
async def test_the_page_reads_the_file_and_a_save_writes_it_back_as_edited(tmp_path):
    app, settings = written(tmp_path)
    async with running(app) as api:
        shown = (await api.get("/api/config")).json()["text"]
        assert shown == filled(SHOWN, tmp_path)
        edited = shown.replace("batch_tokens: 60", "batch_tokens: 90")
        saved = await api.put("/api/config", json={"text": edited})
        assert saved.json() == {"text": edited}
    before = filled(FILE, tmp_path)
    assert settings.read_bytes() == before.replace("batch_tokens: 60", "batch_tokens: 90").encode("utf-8")
    # The version the save replaced, secrets included.
    backup = settings.with_name("config.yaml.bak")
    assert backup.read_bytes() == before.encode("utf-8")
    # Written for its owner alone, as the file is: a hand-written file is often readable by everyone.
    assert [f.stat().st_mode & 0o777 for f in (settings, backup)] == [0o600, 0o600]
    cfg = load_config(settings)
    assert (cfg.batch_tokens, cfg.models["qa"].api_key, cfg.models["extract"].api_key) == (90, "sk-qa-456", "sk-live-123")


@pytest.mark.asyncio
async def test_a_secret_typed_over_the_mask_replaces_the_old_one(tmp_path):
    app, settings = written(tmp_path)
    async with running(app) as api:
        shown = (await api.get("/api/config")).json()["text"]
        typed = re.sub(r"^(    api_key: )'\*+'", r"\1sk-new", shown, count=1, flags=re.MULTILINE)
        assert typed != shown
        saved = await api.put("/api/config", json={"text": typed})
        assert saved.is_success and "sk-new" not in saved.json()["text"]
    assert settings.read_bytes() == filled(FILE, tmp_path).replace("sk-qa-456", "sk-new").encode("utf-8")
    assert load_config(settings).models["qa"].api_key == "sk-new"
    assert "sk-qa-456" in settings.with_name("config.yaml.bak").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_only_the_version_before_the_last_save_is_kept(tmp_path):
    app, settings = written(tmp_path)
    async with running(app) as api:
        for tokens in (70, 80):
            shown = (await api.get("/api/config")).json()["text"]
            edited = re.sub(r"^batch_tokens: \d+", f"batch_tokens: {tokens}", shown, flags=re.MULTILINE)
            assert (await api.put("/api/config", json={"text": edited})).is_success
    assert "batch_tokens: 80" in settings.read_text(encoding="utf-8")
    assert "batch_tokens: 70" in settings.with_name("config.yaml.bak").read_text(encoding="utf-8")
    assert [p.name for p in tmp_path.glob("*.bak")] == ["config.yaml.bak"]


@pytest.mark.asyncio
async def test_saving_what_did_not_change_writes_nothing(tmp_path):
    app, settings = written(tmp_path)
    before = settings.read_bytes()
    async with running(app) as api:
        assert (await api.put("/api/config", json={"text": (await api.get("/api/config")).json()["text"]})).is_success
    assert settings.read_bytes() == before
    assert not list(tmp_path.glob("*.bak"))


def appended(text):
    return lambda shown: f"{shown.rstrip()}\n{text}\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("edit, status, said", [
    (appended("batch_tokens: [60"), 422, "invalid YAML: line 14, column 1: expected ',' or ']', but got '<stream end>' (while parsing a flow sequence, started at line 13, column 15)"),
    (appended(f"sync:\n  feishu:\n    verification_token: {MASK}"), 422, "write the mask as"),
    (lambda shown: "", 422, "must be a mapping"),
    (lambda shown: "- one\n- two", 422, "must be a mapping"),
    (appended("workspace: /elsewhere"), 422, "set workspace"),
    (appended("batch_tokens: 0"), 422, "must be positive"),
    (appended("sync:\n  poll_interval_minutes: 0"), 422, "poll_interval_minutes"),
    (lambda shown: shown.replace("models:\n", f"models:\n  extract:\n    api_key: {HIDDEN}\n"), 422, "is still"),
], ids=["not YAML", "the mask typed without quotes", "empty", "a list", "another workspace", "zero", "settings that do not hold", "a new secret left masked"])
async def test_what_cannot_be_saved_leaves_the_file_as_it_is(tmp_path, edit, status, said):
    app, settings = written(tmp_path)
    before = settings.read_bytes()
    async with running(app) as api:
        refused = await api.put("/api/config", json={"text": edit((await api.get("/api/config")).json()["text"])})
        assert refused.status_code == status and said in refused.json()["detail"], refused.text
    assert settings.read_bytes() == before
    assert not list(tmp_path.glob("*.bak"))


@pytest.mark.asyncio
async def test_a_file_broken_by_hand_is_neither_shown_nor_replaced(tmp_path):
    app, settings = written(tmp_path)
    # The file is broken before the scheduler has read it once: it has to wait for a readable one,
    # not stop for good, and the service still stops cleanly at the end.
    async with running(app) as api:
        broken = filled(FILE, tmp_path).replace("batch_tokens: 60", "batch_tokens: [60")
        settings.write_text(broken, encoding="utf-8")
        unreadable = await api.get("/api/config")
        assert unreadable.status_code == 409 and "config.yaml on the server is not valid YAML" in unreadable.json()["detail"]
        refused = await api.put("/api/config", json={"text": "batch_tokens: 60\n"})
        assert refused.status_code == 409
        assert settings.read_bytes() == broken.encode("utf-8")
        assert not list(tmp_path.glob("*.bak"))


@pytest.mark.asyncio
async def test_without_a_file_the_first_save_starts_one(tmp_path, monkeypatch):
    monkeypatch.setenv("KW_WORKSPACE", str(tmp_path / "ws"))
    settings = tmp_path / "config.yaml"
    async with running(create_app(settings, client_factory=lambda _: ScriptedLLM())) as api:
        assert (await api.get("/api/config")).json() == {"text": ""}
        assert (await api.put("/api/config", json={"text": "batch_tokens: 70\n"})).is_success
    assert settings.read_bytes() == b"batch_tokens: 70\n"
    assert not list(tmp_path.glob("*.bak"))


@pytest.mark.asyncio
async def test_the_line_endings_of_the_file_are_kept(tmp_path):
    app, settings = written(tmp_path, newline="\r\n")
    async with running(app) as api:
        shown = (await api.get("/api/config")).json()["text"]
        assert shown == filled(SHOWN, tmp_path).replace("\n", "\r\n")
        assert (await api.put("/api/config", json={"text": shown.replace("batch_tokens: 60", "batch_tokens: 90")})).is_success
    text = settings.read_bytes().decode("utf-8")
    assert "batch_tokens: 90" in text and "\n" not in text.replace("\r\n", "")
