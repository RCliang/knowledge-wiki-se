"""Local administrative API. Run with python -m uvicorn kwiki.server:app --port 8080."""
import asyncio
import contextlib
import hmac
import json
import os
import re
import shutil
import secrets
import tempfile
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import httpx
import yaml
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from filelock import FileLock
from pydantic import BaseModel, Field, ValidationError

from . import audit, browse, discovery, lint, preprocess, preview, prompts, publication, setup, worktree
from .profiles import ProfileSpec, catalog, display_of, language_of, load_profile
from .answer_service import AnswerService, Gate
from .bot import FeishuBot
from . import notify
from .channels import ChannelManager, ConversationHub, adapter_for
from .channels import settings as channel_settings
from .channels.base import AdapterStatus, DeliveryError
from .channels.formatting import cleaned
from .builds import Builds, recency
from .config import load_config
from .errors import CodedError, Refused, refused
from .incremental import doc_changes
from .mcp import Base, Endpoint
from .pipeline import default_client_factory
from .query import clip_history
from .readings import Readings, rule_candidates, rule_standing
from .storage import read_json, write_text
from .sync.base import recover, synchronize
from .sync.feishu import FeishuConnector
from .sync.scheduler import Scheduler
from .sync.settings import SyncSettings, credential
from .vision import Vision


class HistoryTurn(BaseModel):
    question: str = Field(min_length=1, max_length=50000)
    answer: str = Field(max_length=200000)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=50000)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=100)  # earlier turns, oldest first


class Build(BaseModel):
    mode: Literal["full", "incremental"] = "full"


class Revision(BaseModel):
    sha: str


class Decision(BaseModel):
    revision: str
    evidence_hash: str
    seq: int = Field(ge=0)
    status: Literal["open", "acknowledged", "resolved"]
    conclusion: str = Field("", max_length=800)
    reason: str = Field("", max_length=1200)
    scope: str = Field("", max_length=300)
    related_issue: str | None = Field(None, max_length=24)


class Draft(BaseModel):
    text: str = Field(min_length=1, max_length=30000)
    replay: bool = False
    retrieve_only: bool = False


def audit_actor(request):
    # Separate from configuration editable through the web UI. Never trust a submitted actor.
    tokens = os.environ.get("KW_AUDIT_TOKENS")
    if tokens:
        supplied = request.headers.get("authorization", "")
        try:
            credentials = json.loads(tokens)
            if not isinstance(credentials, dict):
                raise ValueError
        except ValueError:
            raise refused(503, "auth.audit_tokens_invalid", "维护者令牌配置无效") from None
        for name, token in credentials.items():
            if name and isinstance(token, str) and token and hmac.compare_digest(supplied.encode(), f"Bearer {token}".encode()):
                return name
    elif request.client and request.client.host in ("127.0.0.1", "::1"):
        if request.url.hostname in ("127.0.0.1", "localhost", "::1") and not request.headers.get("x-forwarded-for"):
            return "本机维护者"
    raise refused(403, "auth.audit_token_required", "需要维护者令牌，远程部署请配置 KW_AUDIT_TOKENS")


def maintainer(request: Request):
    """Who may manage the service: the one holding the deployment's `KW_ADMIN_TOKEN`, or the one
    at the machine itself when no token is named. The token comes from the deployment environment
    alone — the configuration page neither names it nor changes it. A reviewer's token is an
    identity for decisions, but decisions are all it opens: it names no maintainer here.
    Unauthenticated asks are refused outright; an identity without the right is told so."""
    supplied = request.headers.get("authorization", "")
    admin = os.environ.get("KW_ADMIN_TOKEN")
    if admin and hmac.compare_digest(supplied.encode(), f"Bearer {admin}".encode()):
        return "维护者"
    if not admin and request.client and request.client.host in ("127.0.0.1", "::1"):
        if request.url.hostname in ("127.0.0.1", "localhost", "::1") and not request.headers.get("x-forwarded-for"):
            return "本机维护者"  # the machine itself, reached as itself, through no proxy
    tokens = os.environ.get("KW_AUDIT_TOKENS")
    if tokens and supplied.startswith("Bearer "):
        try:
            credentials = json.loads(tokens)
        except ValueError:
            credentials = None
        if isinstance(credentials, dict) and any(
                isinstance(token, str) and token and
                hmac.compare_digest(supplied.encode(), f"Bearer {token}".encode())
                for token in credentials.values()):
            raise refused(403, "auth.token_not_for_admin", "该令牌用于裁决，不用于管理")
    raise refused(401, "auth.maintainer_required", "需要维护者令牌：在部署环境设置 KW_ADMIN_TOKEN，或在本机访问")


def admin_log(cfg, actor, action, target, outcome):
    """What a maintainer did, for whoever runs the service: who, when, to what, and how it went.
    Names and outcomes alone — never a credential, never what was written."""
    folder = cfg.workspace / "audit"
    folder.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action,
             "target": target, "result": outcome}
    with (folder / "admin.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry, ensure_ascii=False) + "\n")


class Prompt(BaseModel):
    content: str


class ConfigFile(BaseModel):
    """The configuration file as the page shows it: written out as it is, secrets replaced by the mask."""
    text: str


def frame(event, seq=None):
    prefix = f"id: {seq}\n" if seq is not None else ""
    return prefix + f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def stream(iterator):
    return StreamingResponse(iterator, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def create_app(config_path=None, client_factory=default_client_factory, connector_factory=FeishuConnector):
    path = Path(config_path or os.environ.get("KW_CONFIG") or "config.yaml")

    def raw_text():
        """The configuration file as written, line endings included. The page edits exactly this,
        so that comments and layout survive a save."""
        if not path.exists():
            return ""
        with path.open(encoding="utf-8", newline="") as stream:
            text = stream.read()
        try:
            yaml.compose(text)
        except yaml.YAMLError as exc:
            raise refused(409, "yaml.invalid", f"{path.name} on the server is not valid YAML, fix it there: {_yaml_error(exc)}",
                           error=_yaml_error(exc)) from exc
        return text

    def config():
        cfg = load_config(path, allow_invalid_profile=True)
        return replace(cfg, prompts_dir=cfg.prompts_dir or cfg.workspace / "prompts")

    def settings():
        return SyncSettings.model_validate(config().sync)

    def notify_standing() -> tuple:
        """The notification targets as they stand, and the version of their configuration — one
        call, one truth, for the making of tellings and the checking of them alike. The packaged
        demo tells no one: it has nothing real to tell and nowhere to tell it."""
        cfg = config()
        if demo(cfg):
            return ([], "demo")
        return (notify.targets(cfg), notify.config_version_of(cfg))

    notify_queue = notify.Queue(config().workspace)
    notifier = notify.Notifier(notify_queue, notify_standing)
    builds = Builds(client_factory, on_published=notifier.published, on_failed=notifier.failed)
    discovery_tasks: dict[str, asyncio.Task] = {}

    def active_run():
        return builds.run_id if builds.active and not builds.active.done() else None

    async def sync(dry_run=False, stage_only=False):
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        await builds.writer.acquire()
        handed_off = False
        try:
            cfg, options = config(), settings().feishu
            if not options.sources:
                raise CodedError("sync.no_sources", "configure at least one Feishu source")
            async with httpx.AsyncClient(base_url="https://open.feishu.cn/open-apis/", timeout=60) as http:
                changes = await synchronize(cfg.docs_dir.parent, connector_factory(options, http), dry_run)
            result = {"dry_run": dry_run, **changes}
            if not dry_run and not stage_only:
                handed_off = True
                result.update(builds.start_locked(cfg, "incremental", label="sync: feishu"))
            return result
        finally:
            if not handed_off:
                builds.writer.release()

    async def scheduled(mode):
        cfg = config()
        if not (cfg.wiki_dir / "_index.md").exists() and (cfg.profile or setup.latest_draft(cfg, active_run())):
            return
        if mode == "organize":
            await builds.start(config(), mode)
        else:
            await sync()

    scheduler = Scheduler(settings, scheduled)

    def bot_settings():
        """What the Feishu bot is to do under the configuration as it is. It stands down when the
        channel serves Feishu — one app, one connection, never two."""
        cfg = config()
        stands_down = feishu_is_served_by_the_channel()
        app_id, secret = credential(settings().feishu.app_id), credential(settings().feishu.app_secret)
        return {"enabled": cfg.feishu_bot and bool(app_id and secret) and not stands_down,
                "app_id": app_id, "app_secret": secret,
                "public_url": cfg.public_url, "turns": cfg.qa_history_turns, "chars": cfg.qa_history_chars,
                "detail": "" if (not cfg.feishu_bot or stands_down) else
                "feishu_bot is on, but the Feishu app is not named: set sync.feishu.app_id and app_secret"}

    def feishu_app() -> tuple:
        """The app that notifies, as the answering bot answers with: the sync settings' own."""
        pair = settings().feishu
        return credential(pair.app_id), credential(pair.app_secret)

    async def send_a_telling(target, message):
        """One telling, to one target, by its own sender — the card or the signed POST, each
        with the public address the configuration names. The same path a test telling takes."""
        base = cleaned(config().public_url)
        if target.type == "feishu":
            await notify.FeishuSender(feishu_app).send(target, message, base)
        else:
            await notify.WebhookSender().send(target, message, base)

    def refreshed(message):
        """A message's decisions to review, checked as they stand now: one settled while
        the message waited is dropped from it — the rest of the telling stands as made."""
        if not message.stale:
            return message
        try:
            cfg = config()
            standing = audit.view(audit.current(cfg), audit.events(cfg))
        except Exception:  # cannot say what stands: the telling stands as it was made
            return message
        still = {issue["issue_id"] for issue in standing["issues"] if issue["stale"]}
        return notify.stale_pruned(message, still)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        cfg = config()
        cfg.workspace.mkdir(parents=True, exist_ok=True)
        with FileLock(str(cfg.workspace / ".kwiki-server.lock"), timeout=0):
            recover(cfg.docs_dir.parent)
            settings()
            bot.configure(**bot_settings())
            apply_channels()
            await asyncio.to_thread(builds.prune, cfg)
            task = asyncio.create_task(scheduler.run())
            telling = notify.Worker(notify_queue, send=send_a_telling, standings=notify_standing,
                                    refresh=refreshed)
            api.state.notify_worker = telling  # for whoever watches the telling at work
            telling_task = asyncio.create_task(telling.run())
            try:
                async with mcp.open():
                    yield
            finally:
                # Recommendation jobs are local to the service; a canceled job never changes the draft.
                tasks = list(discovery_tasks.values())
                for pending in tasks:
                    pending.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                channels.stop()  # no question comes in while the rest is put away
                telling.stop()  # and nothing is told while the service goes down
                with contextlib.suppress(asyncio.CancelledError):
                    await telling_task
                bot.stop()
                await mcp.questions.close()
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                if builds.active:
                    await builds.active

    api = FastAPI(title="kwiki", lifespan=lifespan)

    @api.exception_handler(CodedError)
    async def named_refusal(request, exc):
        """A refusal the service names: its message as before, and beside it the name and what the
        message was filled with, for a page that says it in the reader's language."""
        return JSONResponse(status_code=exc.status, content=exc.payload())

    @api.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @api.exception_handler(httpx.HTTPError)
    async def upstream(request, exc):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    def manifest(cfg):
        return read_json(cfg.docs_dir.parent / "manifest.json", {})

    references = audit.references
    sessions = {}

    def demo(cfg):
        return cfg.workspace.resolve() == Path(__file__).resolve().parent.parent / "examples/demo_workspace"

    def decisions(cfg, request=None):
        if demo(cfg):
            return sessions.get(request.cookies.get("kwiki_demo"), []) if request else []
        return audit.events(cfg)

    def decision_seq(cfg, request=None):
        """The newest decision's number for whoever is asking, read without the log: what a page
        polls to learn that a decision moved while the wiki did not."""
        if demo(cfg):
            return len(sessions.get(request.cookies.get("kwiki_demo"), [])) if request else 0
        return audit.latest_seq(cfg)

    def reader_of(cfg, request=None):
        """Who a reading is kept apart for: on the demo each browser session decides on its own, and
        MCP — which carries no browser cookie — reads the decisions of no session."""
        return request.cookies.get("kwiki_demo") if demo(cfg) and request else None

    def published_room(cfg):
        if (cfg.wiki_dir / ".git").exists():
            try:
                rid = worktree.corpus_id(cfg.wiki_dir)
            except ValueError:  # repository with no commits yet
                rid = None
            if rid:
                return cfg.runs_dir / rid / "stage/data_room"
        return cfg.docs_dir.parent

    # What the REST routes and the MCP tools both read through: one way of reading, fixed under the
    # view lock, with no model and nothing written.
    readings = Readings(config=config, builds=builds, decisions=decisions, decision_seq=decision_seq,
                        reader=reader_of, room_of=published_room, references=references, demo=demo,
                        token_required=lambda: bool(os.environ.get("KW_AUDIT_TOKENS")),
                        sample=lambda: preview.SAMPLE if demo(config()) else "")

    class DraftCreate(BaseModel):
        profile_id: str = "general"
        version: int = 1
        base_commit: str | None = None

    class DraftRevision(BaseModel):
        revision: int = Field(ge=1)

    class DraftEdit(DraftRevision):
        profile: ProfileSpec

    class DiscoveryRequest(DraftRevision):
        selected_docs: list[str] | None = Field(default=None, max_length=1000)

    class DraftApply(DraftRevision):
        preview_id: str
        idempotency_key: str = Field(min_length=1, max_length=100)
        archive_removed_types: bool = False

    def get_draft(cfg, draft_id, revision=None):
        try:
            draft = setup.get_draft(cfg, draft_id)
        except LookupError as exc:
            raise refused(404, "draft.not_found", str(exc)) from exc
        if draft.get("discovery", {}).get("status") == "running" and draft_id not in discovery_tasks:
            draft["discovery"]["status"] = "interrupted"
            draft["discovery"]["error"] = "服务已重启，请重新推荐"
            draft["discovery"]["code"] = "discovery.interrupted"
            setup.save_draft(cfg, draft)
        if revision is not None and draft["revision"] != revision:
            raise refused(409, "draft.revision_changed", "draft revision changed; reload")
        return draft

    def shown(payload, lang):
        """A profile as saved, with what a reader of `lang` is shown of its built-in defaults."""
        shown = display_of(ProfileSpec.model_validate(payload), lang) if payload else None
        return {**payload, "display": shown} if shown is not None else payload

    @api.get("/api/profiles")
    def profiles(lang: str | None = None):
        return catalog(language_of(lang))

    @api.get("/api/profile")
    def profile_status(lang: str | None = None):
        cfg = config()
        language = language_of(lang)
        with builds.view_lock:
            state = publication.active_state(cfg.wiki_dir)
            return {"built": (cfg.wiki_dir / "_index.md").exists(),
                    "active": shown(state["profile"], language) if state else None,
                    "configured": shown(cfg.profile_spec.payload(), language) if cfg.profile_spec else None,
                    "configuration_error": cfg.profile_error or None,
                    "draft": setup.latest_draft(cfg, active_run()), "revision": browse.revision(cfg.wiki_dir),
                    "read_only_config": path.exists() and not os.access(path, os.W_OK),
                    "demo": demo(cfg)}

    class SetupModel(BaseModel):
        base_url: str = Field(min_length=1, max_length=2000)
        model: str = Field(min_length=1, max_length=200)
        api_key: str | None = Field(default=None, max_length=4000)

    def model_settings():
        model = config().model_for("extract")
        return {"base_url": model.base_url, "model": model.model}

    @api.get("/api/setup/model")
    def get_setup_model(actor=Depends(maintainer)):
        return model_settings()

    @api.post("/api/setup/model")
    async def save_setup_model(body: SetupModel, actor=Depends(maintainer)):
        from urllib.parse import urlsplit
        url = urlsplit(body.base_url)
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
            raise refused(422, "model.endpoint_invalid", "model endpoint must be an HTTP(S) URL without credentials")
        values = body.model_dump(exclude_none=True)
        try:
            text = setup.edit_model_yaml(raw_text(), values)
            save_edited(text, actor, None, "save", "config")
        except OSError as exc:
            raise refused(409, "config.read_only", "configuration is read-only; modify it at deployment") from exc
        return model_settings()

    @api.post("/api/setup/check")
    async def check_setup():
        try:
            return await asyncio.wait_for(setup.check_model(config(), client_factory), timeout=45)
        except asyncio.TimeoutError:
            return {"text": "failed", "tools": "unknown", "error": "模型检测超时", "error_code": "model.timeout"}

    @api.post("/api/profile/drafts")
    async def create_profile_draft(body: DraftCreate):
        cfg = config()
        if body.base_commit and body.base_commit != browse.revision(cfg.wiki_dir):
            raise refused(409, "draft.base_changed", "knowledge base changed; reload")
        return setup.create_draft(cfg, body.profile_id, body.version)

    @api.get("/api/profile/drafts/{draft_id}")
    def profile_draft(draft_id: str):
        return get_draft(config(), draft_id)

    @api.put("/api/profile/drafts/{draft_id}")
    async def edit_profile_draft(draft_id: str, body: DraftEdit):
        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        if setup.draft_in_use(cfg, draft, active_run()):
            raise refused(409, "draft.applied", "draft already applied")
        return setup.update_draft(cfg, draft, body.profile.payload())

    @api.post("/api/profile/drafts/{draft_id}/discover", status_code=202)
    async def discover_profile(draft_id: str, body: DiscoveryRequest):
        import uuid

        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        if setup.draft_in_use(cfg, draft, active_run()):
            raise refused(409, "draft.applied", "draft already applied")
        if draft_id in discovery_tasks or builds.writer.locked():
            raise refused(409, "write.busy", "another operation is running")
        async with builds.writer:
            corpus = publication.corpus_digest(cfg)
            base = browse.revision(cfg.wiki_dir)
            runtime = publication.runtime_digest(cfg)
            sample = await asyncio.to_thread(discovery.sample_documents, cfg.docs_dir, body.selected_docs)
            if not sample:
                raise refused(422, "discovery.no_documents", "no readable documents selected")
            draft = get_draft(cfg, draft_id, body.revision)
            original = setup.without_suggestions(draft)
            job_id = uuid.uuid4().hex
            draft["discovery"] = {"job_id": job_id, "status": "running"}

        def current():
            latest = setup.get_draft(cfg, draft_id)
            if latest["revision"] == body.revision and latest.get("discovery", {}).get("job_id") == job_id:
                return latest
            return None

        def finish(status, error=None, code=None, **params):
            latest = current()
            if latest is not None:
                latest["discovery"] = {"job_id": job_id, "status": status}
                if error:
                    latest["discovery"]["error"] = error
                if code:
                    # What the page says, in the reader's language, beside the message.
                    latest["discovery"]["code"] = code
                    if params:
                        latest["discovery"]["params"] = params
                setup.save_draft(cfg, latest)

        async def run():
            try:
                proposal = await asyncio.wait_for(discovery.propose(cfg, original, sample, client_factory), timeout=180)
                latest = current()
                if latest is None:
                    return
                if (setup.draft_in_use(cfg, latest, active_run()) or corpus != publication.corpus_digest(cfg)
                        or base != browse.revision(cfg.wiki_dir) or runtime != publication.runtime_digest(config())):
                    finish("stale", "资料或配置已变化，请重新推荐", "discovery.stale")
                    return
                updated = setup.revised_draft(cfg, latest, proposal["profile"])
                updated["proposal"] = {"evidence": proposal["evidence"], "usage": proposal["usage"],
                                       "sampled": [doc.doc_slug for doc in sample], "corpus_digest": corpus,
                                       "base": base, "runtime_digest": runtime,
                                       "base_profile": original.payload(), "recommended_profile": proposal["profile"]}
                updated["discovery"] = {"job_id": job_id, "status": "completed"}
                setup.save_draft(cfg, updated)
            except asyncio.CancelledError:
                finish("cancelled")
                raise
            except discovery.DiscoveryResponseError as exc:
                finish("failed", f"结构推荐失败：{exc}。可重试或使用领域配置", exc.code)
            except Exception as exc:
                finish("failed", f"结构推荐失败（{type(exc).__name__}），可重试或使用领域配置",
                       "discovery.failed", type=type(exc).__name__)
            finally:
                discovery_tasks.pop(draft_id, None)

        discovery_tasks[draft_id] = asyncio.create_task(run(), name=f"discovery-{job_id}")
        setup.save_draft(cfg, draft)
        return {"job_id": job_id, "draft_id": draft_id, "status": "running"}

    @api.post("/api/profile/drafts/{draft_id}/discover/cancel")
    async def cancel_discovery(draft_id: str, body: DraftRevision):
        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        pending = discovery_tasks.get(draft_id)
        if pending:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
            discovery_tasks.pop(draft_id, None)
            draft = setup.get_draft(cfg, draft_id)
            if draft.get("discovery", {}).get("status") == "running":
                draft["discovery"]["status"] = "cancelled"
                setup.save_draft(cfg, draft)
        return draft

    @api.post("/api/profile/drafts/{draft_id}/discover/reset")
    async def reset_discovery(draft_id: str, body: DraftRevision):
        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        if setup.draft_in_use(cfg, draft, active_run()) or draft_id in discovery_tasks:
            raise refused(409, "write.busy", "another operation is running")
        return setup.reset_suggestions(cfg, draft)

    @api.post("/api/profile/drafts/{draft_id}/preview")
    async def preview_profile(draft_id: str, body: DraftRevision):
        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        return setup.preview_draft(cfg, draft)

    @api.post("/api/profile/drafts/{draft_id}/apply", status_code=202)
    async def apply_profile(draft_id: str, body: DraftApply):
        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        applied = draft.get("applied")
        if applied:
            if applied["key"] == body.idempotency_key and applied["preview_id"] != body.preview_id:
                raise refused(409, "draft.idempotency_mismatch", "idempotency key belongs to another preview")
            if (applied["key"] == body.idempotency_key and applied["preview_id"] == body.preview_id
                    and (cfg.runs_dir / applied["run_id"] / "job.json").is_file()):
                return {"run_id": applied["run_id"]}
            if setup.draft_in_use(cfg, draft, active_run()):
                raise refused(409, "draft.applied", "draft already applied")
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        await builds.writer.acquire()
        handed_off = False
        try:
            current = setup.preview_draft(cfg, draft)
            if current["preview_id"] != body.preview_id:
                raise refused(409, "preview.stale", "inputs changed; preview again")
            if current["blockers"]:
                raise refused(422, "preview.blocked", "; ".join(current["blockers"]),
                               blockers=[item["code"] for item in current.get("blocker_codes", [])])
            if current["removed_types"] and not body.archive_removed_types:
                raise refused(422, "preview.confirm_archive", "confirm archiving removed types in the previous Git revision")
            spec = ProfileSpec.model_validate(draft["profile"])
            mode = "full" if current["mode"] == "full" else "incremental"
            run_id, approval = setup.prepare_application(cfg, draft, current, body.idempotency_key)
            handed_off = True
            return builds.start_locked(cfg, mode, label=f"profile: {spec.id}", profile=spec,
                                       approval=approval, requested_run_id=run_id)
        finally:
            if not handed_off:
                builds.writer.release()

    @api.get("/api/overview")
    def get_overview():
        cfg = config()
        with builds.view_lock:
            return setup.overview(cfg)

    # The pre-built samples a reader can browse without a model, each a workspace of its own: the
    # engineering sample is the service's demo workspace, the reading sample a set of English reading
    # notes. A sample is read through its own address, so that nothing of one is ever served as
    # another's.
    examples = Path(__file__).resolve().parent.parent / "examples"
    SAMPLES = {"engineering": examples / "demo_workspace", "reading": examples / "reading_workspace"}
    # The built-in domain each sample was organized by: what names its types for a reader.
    SAMPLE_PROFILES = {"engineering": "engineering", "reading": "personal"}
    demo_room = SAMPLES["engineering"]

    def sample_room(sample):
        room = SAMPLES.get(sample)
        if room is None:
            raise refused(404, "sample.unknown", "no such sample")
        return room

    def sample_tree(room):
        return {**browse.tree(lint.load_wiki(room / "wiki")), "revision": browse.revision(room / "wiki")}

    def sample_page(room, path):
        files = lint.load_wiki(room / "wiki")
        if path not in files:
            raise refused(404, "wiki.page_not_found", "demo page not found")
        return browse.page(files, path, references(room / "data_room"))

    def sample_graph(room, entity_type, center, hops):
        return browse.graph(lint.load_wiki(room / "wiki"), center, hops, entity_type)

    def sample_search(room, q):
        return browse.search(lint.load_wiki(room / "wiki"), q)

    def sample_overview(room, sample, lang):
        """The knowledge space of a sample, read from the sample's own wiki, with its types named as
        the domain they come from names them for a reader of `lang`."""
        space = setup.overview(replace(config(), workspace=room))  # the wiki of the room is what is read
        shown = display_of(load_profile(SAMPLE_PROFILES[sample]), language_of(lang) or "zh")  # as written, for no language
        return {**space, "type_names": shown["entity_types"]}

    def sample_source(room, slug):
        if not lint.SLUG_RULE.fullmatch(slug):
            raise HTTPException(404)
        source = room / "data_room/docs" / f"{slug}.txt"
        if not source.is_file():
            raise HTTPException(404)
        return {"doc_slug": slug, "text": source.read_text(encoding="utf-8")}

    # The addresses the page always read, for the engineering sample; they come first, so that a
    # request to one of them is not taken for a sample named "wiki" or "docs".
    @api.get("/api/demo/wiki/tree")
    def demo_tree():
        return sample_tree(demo_room)

    @api.get("/api/demo/wiki/revision")
    def demo_revision():
        return {"revision": browse.revision(demo_room / "wiki")}

    @api.get("/api/demo/wiki/page/{path:path}")
    def demo_page(path: str):
        return sample_page(demo_room, path)

    @api.get("/api/demo/wiki/graph")
    def demo_graph(entity_type: str | None = None, center: str | None = None, hops: int = Query(1, ge=0, le=10)):
        return sample_graph(demo_room, entity_type, center, hops)

    @api.get("/api/demo/wiki/search")
    def demo_search(q: str = Query(min_length=1)):
        return sample_search(demo_room, q)

    @api.get("/api/demo/docs/{slug}")
    def demo_source(slug: str):
        return sample_source(demo_room, slug)

    @api.get("/api/demo/overview")
    def demo_overview(lang: str | None = None):
        return sample_overview(demo_room, "engineering", lang)

    # The same by the sample's name.
    @api.get("/api/demo/{sample}/wiki/tree")
    def named_tree(sample: str):
        return sample_tree(sample_room(sample))

    @api.get("/api/demo/{sample}/wiki/revision")
    def named_revision(sample: str):
        return {"revision": browse.revision(sample_room(sample) / "wiki")}

    @api.get("/api/demo/{sample}/wiki/page/{path:path}")
    def named_page(sample: str, path: str):
        return sample_page(sample_room(sample), path)

    @api.get("/api/demo/{sample}/wiki/graph")
    def named_graph(sample: str, entity_type: str | None = None, center: str | None = None,
                    hops: int = Query(1, ge=0, le=10)):
        return sample_graph(sample_room(sample), entity_type, center, hops)

    @api.get("/api/demo/{sample}/wiki/search")
    def named_search(sample: str, q: str = Query(min_length=1)):
        return sample_search(sample_room(sample), q)

    @api.get("/api/demo/{sample}/docs/{slug}")
    def named_source(sample: str, slug: str):
        return sample_source(sample_room(sample), slug)

    @api.get("/api/demo/{sample}/overview")
    def named_overview(sample: str, lang: str | None = None):
        return sample_overview(sample_room(sample), sample, lang)

    @api.get("/api/demo/{sample}/audits/replay")
    def named_replay(sample: str):
        """The fixed report on a sample's own draft, its evidence read from that sample's documents
        as they are now. It rests on neither the knowledge base the service runs nor on any decision
        made about one, so it is available whichever sample the service runs."""
        room = sample_room(sample)
        rows = preview.replay(room / "data_room", references(room / "data_room"), None, sample)
        return dict(revision=browse.revision(room / "wiki"), decision_version=0, mode="replay",
                    sample=preview.REPLAYS[sample][0], rows=rows,
                    checked=sum(row["kind"] != "unknown" for row in rows), unchecked=0, skipped=0)

    @api.get("/api/wiki/tree")
    def tree():
        cfg = config()
        with builds.view_lock:
            return {**browse.tree(lint.load_wiki(cfg.wiki_dir)), "revision": browse.revision(cfg.wiki_dir)}

    @api.get("/api/wiki/revision")
    def wiki_revision(request: Request):
        """Lets the browser tell whether the wiki it shows is still the published one, and whether
        a decision moved under it since. The request is the real one: on the demo the decisions a
        reader sees are their session's own."""
        return readings.revision(request)

    @api.get("/api/wiki/conflicts")
    def conflicts_api(request: Request, revision: str | None = None):
        return readings.conflicts(request, revision)

    @api.post("/api/wiki/conflicts/{key}/events")
    def decide(key: str, body: Decision, request: Request, response: Response):
        cfg = config()
        actor = "演示用户" if demo(cfg) else audit_actor(request)
        with builds.view_lock:
            try:
                event = audit.decision(audit.current(cfg), key, body, actor)
                if demo(cfg):
                    sid = request.cookies.get("kwiki_demo")
                    if sid not in sessions:
                        sid = secrets.token_urlsafe()
                        if len(sessions) >= 128:
                            sessions.pop(next(iter(sessions)))
                        sessions[sid] = []
                        response.set_cookie("kwiki_demo", sid, httponly=True, samesite="strict")
                    log = sessions[sid]
                    if len(log) >= 200:
                        raise refused(429, "audit.session_limit", "本次演示会话已达到记录上限")
                    if next((e["seq"] for e in reversed(log) if e["issue_id"] == key), 0) != body.seq:
                        raise audit.StaleDecision("演示记录已更新，请刷新")
                    log.append(dict(event, seq=len(log) + 1))
                else:
                    audit.save(cfg, event, body.seq)
            except audit.StaleDecision as exc:
                raise HTTPException(409, str(exc)) from exc
        return {"saved": True}

    @api.post("/api/audits/preview")
    async def check_draft(body: Draft, request: Request):
        cfg = config()

        def collect():
            with builds.view_lock:
                # The draft is checked against what is published and decided as of one read: the
                # snapshot the passages are matched to is the one the candidates are named from.
                standing = readings.standing(request)
                room, rid, pages, state = standing.room, standing.rid, standing.files, standing.read
                refs = references(room)
                if body.replay:
                    if not demo(cfg) or body.text != preview.SAMPLE or rid or state["decision_version"]:
                        raise CodedError("audit.replay_only_demo", "回放仅适用于未修改的内置示例和初始裁决状态")
                    rows, skipped = preview.replay(room, refs, rid), 0
                else:
                    rows, skipped = preview.candidates(body.text, audit.annotate(pages, state), room, refs, rid)
                    for row in rows:
                        row["rule_candidates"] = rule_candidates(standing, row.pop("wiki", []))
                return standing, rows, skipped

        standing, rows, skipped = await asyncio.to_thread(collect)
        mode = "replay" if body.replay else "retrieval"
        if not body.replay and not body.retrieve_only:
            ticket = answers.gate.enter(cfg.qa_concurrency)
            if ticket is not None:
                answers.gate.drop(ticket)
                raise refused(429, "audit.busy", "模型繁忙，请稍后重试或先仅检索证据")
            try:
                mode = await preview.classify(rows, cfg, client_factory)
            finally:
                answers.gate.release()
        for row in rows:
            row.pop("context", None)
        checked = sum(r["kind"] != "unknown" for r in rows)
        # What the candidate issues stand at, from the same read: a comparison in the preview shows
        # the decision in force on the issue the reviewer names, never one read later — and a ruling
        # that no longer holds only as history.
        asked = {candidate["issue_id"] for row in rows for candidate in row.get("rule_candidates", [])}
        rules = {issue["issue_id"]: rule_standing(issue) for issue in standing.live if issue["issue_id"] in asked}
        return dict(revision=standing.revision, decision_version=standing.read["decision_version"],
                    snapshot=standing.snapshot, rules=rules, mode=mode,
                    rows=rows, checked=checked, unchecked=len(rows) - checked + skipped, skipped=skipped)

    @api.get("/api/wiki/page/{path:path}")
    def page(path: str, request: Request):
        return readings.page(path, request)

    @api.get("/api/wiki/rules/{issue_id}")
    def rule(issue_id: str, request: Request, scope: str | None = None):
        """One issue asked about as a rule: the decision in force, whether it covers `scope`, the
        evidence and the version — read alone, with no model. Invalid arguments are refused as 422,
        an id nothing on record answers to as 404; an issue gone from the wiki is answered, inactive."""
        return readings.rule(issue_id, scope, request)

    @api.get("/api/wiki/graph")
    def graph(entity_type: str | None = None, center: str | None = None, hops: int = Query(1, ge=0, le=10)):
        with builds.view_lock:
            return browse.graph(lint.load_wiki(config().wiki_dir), center, hops, entity_type)

    @api.get("/api/wiki/search")
    def search(request: Request, q: str = Query(min_length=1)):
        return readings.search(q, request)

    @api.get("/api/wiki/history")
    def history(limit: int = Query(100, ge=1, le=1000)):
        wiki = config().wiki_dir
        with builds.view_lock:
            if not (wiki / ".git").exists() or not worktree.git(wiki, "rev-list", "--all", "--max-count=1"):
                return []
            lines = worktree.git(wiki, "log", "-n", str(limit), "--format=%H%x09%cI%x09%s")
            return [dict(zip(("sha", "date", "message"), line.split("\t", 2))) for line in lines.splitlines()]

    @api.get("/api/wiki/diff/{sha}")
    def diff(sha: str):
        wiki = config().wiki_dir
        commit = worktree.revision(wiki, sha)
        return {"sha": commit, "diff": worktree.git(wiki, "show", "--format=", "--no-ext-diff", commit)}

    @api.post("/api/wiki/rollback")
    async def rollback(body: Revision):
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        with builds.view_lock:
            cfg = config()
            target = worktree.revision(cfg.wiki_dir, body.sha)
            before = audit.current(cfg)
            result = {"sha": worktree.rollback(cfg.wiki_dir, body.sha)}
            previous = worktree.corpus_id(cfg.wiki_dir, target)
            snap = audit.prepare(cfg, before, "git:" + result["sha"], cfg.wiki_dir,
                                 audit.room_for(cfg, previous), previous, rollback=True)
            history = audit.events(cfg)  # fixed at the switch, read after
            went_back_to = read_json(audit.index_path(cfg, "git:" + target)) or before
        # outside the lock, by the rules a publication is told by: what the rollback moved —
        # against the terms of the evidence as they stood at the version it went back to
        with contextlib.suppress(Exception):
            notifier.rolled_back(cfg, went_back_to, audit.current(cfg), history, result["sha"])
            if previous and not (cfg.runs_dir / previous / "stage/data_room/docs").is_dir():
                result["warning"] = ("the corpus snapshot of this version was cleaned up: citations cannot open "
                                     "their source until a full build is started by hand")
            return result

    answers = AnswerService(config=config, client_factory=client_factory, builds=builds,
                             decisions=decisions, published_room=published_room, references=references)
    answer = answers.ask  # what the page, the MCP tools and the Feishu bot hand questions to
    api.state.retrieval = answers.retrieval

    bot = FeishuBot(answer)
    api.state.bot = bot

    # The chat channels: every adapter plugged into one hub, which hands its questions to the same
    # answer service the page and the MCP tools use. Feishu is the channel's to serve when a switch
    # of its own is named — the environment's, or a channels.feishu section, however small; until
    # then the old `feishu_bot` switch feeds the compatibility bot, as it always has.
    def channel_allows(question) -> bool:
        """Who may ask over a chat channel: a private chat is anyone the platform brought in; a
        channel is Slack's to allow — the receiving scope opened, the workspace and the channel
        named. What cannot be confirmed is not answered in a channel, by anyone."""
        if question.chat_type == "dm":
            return True
        if question.channel != "slack":
            return False
        wanted = channel_settings.of("slack", config())
        return (wanted.get("reply_scope") == "dm_and_mention"
                and question.tenant_id in (wanted.get("allowed_workspaces") or [])
                and question.chat_id in (wanted.get("allowed_channels") or []))

    hub = ConversationHub(answer, authorize=channel_allows,
                          limits=lambda: (config().qa_history_turns, config().qa_history_chars))
    channels = ChannelManager(hub, {name: adapter_for(name)() for name in ("feishu", "slack")})
    api.state.hub, api.state.channels = hub, channels
    api.state.builds = builds  # what a write must wait for, or refuse beside
    api.state.notify_queue, api.state.notifier = notify_queue, notifier  # what is told, and how

    def feishu_is_served_by_the_channel() -> bool:
        cfg = config()
        return (os.environ.get("KW_FEISHU_BOT") is not None
                or bool((cfg.channels or {}).get("feishu")))

    def channel_settings_of(name: str) -> dict:
        if name == "feishu" and not feishu_is_served_by_the_channel():
            return {"enabled": False}  # the compatibility bot holds Feishu while no switch names the channel
        return channel_settings.of(name, config())

    def apply_channels() -> None:
        for name in channels.channels():
            channels.apply(name, channel_settings_of(name))

    @api.post("/api/query")
    async def ask(body: Question, request: Request):
        if not config().wiki_dir.is_dir():
            raise refused(404, "answer.not_built", "wiki has not been built")
        history = clip_history([turn.model_dump() for turn in body.history],
                               config().qa_history_turns, config().qa_history_chars)

        async def events():
            async for event in answer(body.question, history, request):
                yield frame(event)

        return stream(events())

    @api.get("/api/bot")
    def bot_state():
        """How the Feishu bot is, for the page to show. When the channel serves Feishu, this is the
        channel's own standing, in the fields the page has always read."""
        if feishu_is_served_by_the_channel():
            standing = channels.status_of("feishu")
            state = {"disabled": "off", "connecting": "connecting", "connected": "connected",
                     "error": "refused", "missing_dependency": "off"}[standing.state]
            return {"enabled": standing.enabled, "state": state, "detail": standing.detail,
                    "answering": hub.in_flight("feishu")}
        return bot.state()

    @api.get("/api/integrations/summary")
    def integrations_summary():
        """Which entrances there are, and whether they stand: for anyone who may ask a question —
        the page says which chats a question can come by, nothing more."""
        return [{"name": standing.name, "state": standing.state} for standing in channels.status()]

    @api.get("/api/integrations")
    def integrations(actor=Depends(maintainer)):
        """How every channel stands and what it runs on, for whoever keeps the service: the
        settings as they take effect — secrets masked — and what the channel did, as numbers."""
        effective = {name: channel_settings_of(name) for name in channels.channels()}
        shown = []
        for standing in channels.status():
            name = standing.name
            wanted = effective[name]
            shown.append({"name": name, "enabled": standing.enabled, "installed": standing.installed,
                          "state": standing.state, "detail": standing.detail,
                          "sdk": standing.installed,
                          "settings": _shown_settings(name, wanted),
                          "metrics": hub.tally(name).report() | {"answering": hub.in_flight(name)}})
        return {"version": version_of(raw_text()), "channels": shown, "mcp": _mcp_standing()}

    def _shown_settings(name: str, wanted: dict) -> dict:
        """A channel's settings as a maintainer may read them: no secret, ever — a mask in its
        place, and what the channel is to do in plain fields."""
        masked = {key: value for key, value in wanted.items()
                  if key not in ("app_secret", "bot_token", "app_token")}
        for key in ("app_secret", "bot_token", "app_token"):
            if wanted.get(key):
                masked[key] = MASK
        return masked

    def _mcp_standing() -> dict:
        """How the MCP tools stand: which of their tokens is named, and where the tools are."""
        cfg = config()
        return {"read": bool(cfg.mcp_token), "operate": bool(cfg.mcp_operate_token),
                "public_url": cfg.public_url, "endpoint": "/mcp"}

    DECLARED = {"feishu": ("enabled", "app_id", "app_secret", "reply_scope"),
                "slack": ("enabled", "bot_token", "app_token", "reply_scope",
                          "allowed_workspaces", "allowed_channels")}

    class TargetForm(BaseModel):
        """One registered target as a form brings it: only what the page may choose — the events
        it takes, how much it shows, whether it stands — never its id, type or credentials, which
        the deployment holds."""
        id: str
        enabled: bool | None = None
        events: list[str] | None = None
        detail: str | None = None

    class NotificationsForm(BaseModel):
        """The notification settings as a form brings them: which of the registered targets
        stand, what they take and show, against the version of the configuration as it was
        shown."""
        version: str = ""
        enabled: bool | None = None
        targets: list[TargetForm] = Field(default_factory=list)

    @api.get("/api/notifications")
    def notifications_standing(actor=Depends(maintainer)):
        """The notification targets as they stand — their aliases, what they take, their problems
        in words — and how their tellings have gone of late: statuses, tries, sanitized errors.
        What a target is reached with is not the page's to see."""
        cfg = config()
        by_target: dict = {}
        for record in notify_queue.recent(200):
            by_target.setdefault(record.target, []).append(
                {"event_id": record.event_id, "kind": record.kind, "status": record.status,
                 "attempts": record.attempts, "error": (record.last_error or "")[:160],
                 "at": record.updated_at})
        targets = []
        for target in notify.targets(cfg):
            shown = target.as_shown()
            shown["deliveries"] = by_target.get(target.id, [])[:5]
            targets.append(shown)
        return {"version": version_of(raw_text()),
                "enabled": bool((cfg.notifications or {}).get("enabled")), "targets": targets}

    @api.put("/api/notifications")
    async def save_notifications(body: NotificationsForm, actor=Depends(maintainer)):
        """Chooses among the targets the deployment registered: which stand, what they take, how
        much they show. The targets themselves — their ids, types and credentials — are not the
        page's to write; a form that names one it does not know is refused."""
        raw = (config().notifications or {})
        registered = [item for item in (raw.get("targets") or []) if isinstance(item, dict)]
        if not registered:
            raise refused(422, "notification.no_targets", "没有已登记的通知目标：请在部署侧的配置里登记后再来选择")
        index_of = {str(item.get("id")): place for place, item in enumerate(registered)}
        changes = {}
        if body.enabled is not None:
            changes["notifications.enabled"] = body.enabled
        for form in body.targets:
            if form.id not in index_of:
                raise refused(422, "notification.unknown_target", f"目标 {form.id} 未在部署侧登记", id=form.id)
            place = f"notifications.targets.{index_of[form.id]}"
            if form.events is not None:
                unknown = [name for name in form.events if name not in notify.EVENTS]
                if unknown:
                    raise refused(422, "notification.unknown_event", f"未知的事件类型：{'、'.join(unknown)}",
                                   events="、".join(unknown))
                changes[f"{place}.events"] = form.events
            if form.detail is not None:
                if form.detail not in ("summary", "detailed"):
                    raise refused(422, "notification.invalid_detail", "detail 只能是 summary 或 detailed")
                changes[f"{place}.detail"] = form.detail
            if form.enabled is not None:
                changes[f"{place}.enabled"] = form.enabled
        content = save_edited(set_fields(raw_text(), changes), actor, body.version or None,
                              "save", "notifications")
        return {"saved": True, "version": version_of(content)}

    @api.post("/api/notifications/{target_id}/test")
    async def test_notification(target_id: str, actor=Depends(maintainer)):
        """Sends one fictional telling, marked as a test, to a registered target: the same
        sender, the same restrictions, no knowledge read and no model asked. What came of it is
        the answer — sent, or why not."""
        cfg = config()
        if demo(cfg):
            raise refused(403, "notification.demo", "演示工作区不向外投递：请在部署侧复制一份自己的工作区")
        stood = [target for target in notify.targets(cfg) if target.id == target_id]
        if not stood:
            raise refused(404, "notification.missing_target", f"没有名为 {target_id} 的通知目标", id=target_id)
        target = stood[0]
        if target.problem:
            raise refused(422, "notification.undeliverable", f"该目标当前无法投递：{target.problem}", problem=target.problem)
        message = notify.sample_for(target, at=datetime.now(timezone.utc).isoformat(),
                                    token=secrets.token_hex(8))
        try:
            await send_a_telling(target, message)
        except DeliveryError as exc:
            admin_log(cfg, actor, "test", f"notification:{target_id}", f"refused: {exc.reason}")
            return {"sent": False, "error": exc.reason, "permanent": exc.permanent}
        admin_log(cfg, actor, "test", f"notification:{target_id}", "sent")
        return {"sent": True}

    class ChannelForm(BaseModel):
        """A channel's settings as a form brings them: the fields the channel has declared, each one
        optional — absent means untouched, the mask means kept, and null takes the key out."""
        version: str = ""
        enabled: bool | None = None
        app_id: str | None = None
        app_secret: str | None = None
        reply_scope: str | None = None
        bot_token: str | None = None
        app_token: str | None = None
        allowed_workspaces: list[str] | None = None
        allowed_channels: list[str] | None = None

    @api.put("/api/integrations/channels/{name}")
    async def save_channel(name: str, body: ChannelForm, actor=Depends(maintainer)):
        """Saves a channel's declared fields as the form says them — into the file as it is written,
        comments and all — and applies them, answering with what stands after: saved, applied,
        connected or not. A field the form leaves out is untouched; the mask keeps what is there;
        null takes the key out."""
        if name not in DECLARED:
            raise refused(404, "channel.unknown", f"no channel named {name}", name=name)
        named = set(body.model_fields_set) - {"version"}
        unknown = named - set(DECLARED[name])
        if unknown:
            raise refused(422, "channel.field_not_declared", f"{'、'.join(sorted(unknown))} 不是 {name} 渠道声明的字段",
                           fields="、".join(sorted(unknown)), name=name)
        changes = {}
        for field in DECLARED[name]:
            if field not in body.model_fields_set:
                continue
            value = getattr(body, field)
            if value == MASK:
                continue  # the mask stands for what is there
            changes[f"channels.{name}.{field}"] = value  # None takes the key out
        content = save_edited(set_fields(raw_text(), changes), actor, body.version or None,
                              "save", f"channel:{name}")
        standing = channels.status_of(name)
        return {"saved": True, "applied": True, "state": standing.state,
                "connected": standing.state == "connected", "detail": standing.detail,
                "version": version_of(content)}

    class McpForm(BaseModel):
        """The MCP tools' settings as a form brings them: a token set by hand, made anew, or taken
        out — by the role it serves — and the address the tools are reached at."""
        version: str = ""
        public_url: str | None = None
        role: Literal["read", "operate"] | None = None
        value: str | None = None
        generate: bool = False
        clear: bool = False

    def _field_source(name: str, env_name: str) -> dict:
        """How one named field takes its value — the environment above the file above the default —
        and whether the page may write it: a field the environment holds is read-only here, for a
        page's writing it could never take effect."""
        if os.environ.get(env_name) is not None:
            return {"source": "env", "editable": False}
        written = yaml.safe_load(raw_text())
        written = written if isinstance(written, dict) else {}
        return {"source": "file" if name in written else "default", "editable": True}

    def _mcp_examples(base: str) -> dict:
        """The copy-and-paste examples for a caller, with the token a stand-in: the page fills the
        real one only when it has just been made. `rule` is the way an agent checks a rule with no
        model: find, read, then ask about the rule by its issue."""
        url = f"{base}/mcp" if base else "/mcp"
        return {
            "cursor": json.dumps({"mcpServers": {"kwiki": {
                "url": url, "headers": {"Authorization": "Bearer <TOKEN>"}}}}, ensure_ascii=False, indent=2),
            "claude": f'claude mcp add --transport http kwiki {url} --header "Authorization: Bearer <TOKEN>"',
            "python": ('import requests\n\nreply = requests.post(' + json.dumps(url) + ',\n'
                       '    headers={"Authorization": "Bearer <TOKEN>"},\n'
                       '    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})'),
            "rule": ('import requests\n\n'
                     'def call(name, **arguments):\n'
                     '    reply = requests.post(' + json.dumps(url) + ',\n'
                     '        headers={"Authorization": "Bearer <TOKEN>", "Accept": "application/json"},\n'
                     '        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",\n'
                     '              "params": {"name": name, "arguments": arguments}})\n'
                     '    result = reply.json()["result"]\n'
                     '    return result["structuredContent"] if "structuredContent" in result else result["content"][0]["text"]\n\n'
                     '# 1. Find the page and the lines a rule stands at; no hit: change the words, or list_conflicts.\n'
                     'found = call("search_wiki", query="<QUERY>")\n'
                     '# 2. Read the page and confirm which issue is meant before going on.\n'
                     'page = call("read_wiki_page", path="<PATH>")\n'
                     '# 3. The rule as the team settled it, for the scope asked about. applicable_decision is null\n'
                     '#    when it does not apply: then do not apply it, and read review_reasons.\n'
                     'rule = call("get_rule_context", issue_id="<ISSUE_ID>", scope="<SCOPE>")'),
        }

    @api.get("/api/integrations/mcp")
    def get_mcp(actor=Depends(maintainer)):
        """How the MCP tools stand, field by field: which value each takes, from where, and whether
        the page may write it. A field the environment holds is shown as read-only; the examples
        carry the token as a stand-in, never a real one."""
        cfg = config()
        return {
            "version": version_of(raw_text()),
            "endpoint": "/mcp",
            "public_url": {"value": cfg.public_url, **_field_source("public_url", "KW_PUBLIC_URL")},
            "read": {"configured": bool(cfg.mcp_token), **_field_source("mcp_token", "KW_MCP_TOKEN")},
            "operate": {"configured": bool(cfg.mcp_operate_token),
                        **_field_source("mcp_operate_token", "KW_MCP_OPERATE_TOKEN")},
            "examples": _mcp_examples(cleaned(cfg.public_url)),
        }

    @api.put("/api/integrations/mcp")
    async def save_mcp(body: McpForm, response: Response, actor=Depends(maintainer)):
        """Sets, makes, turns or takes out an MCP token, and names where the tools are reached. A
        token made here is said once, in this answer alone — never cached, never shown again; the
        version the form was shown is required, so one submission cannot become two."""
        if body.role is None and body.public_url is None:
            raise refused(422, "mcp.role_or_url", "named a role or a public_url")
        made = None
        if body.role is not None:
            key = "mcp_token" if body.role == "read" else "mcp_operate_token"
            if body.generate:
                if not body.version:
                    raise refused(422, "mcp.version_required", "生成令牌需带上表单的配置版本")
                made = secrets.token_hex(32)
                changes = {key: made}
            elif body.clear:
                changes = {key: None}
            elif body.value is not None:
                changes = {key: body.value}
            else:
                raise refused(422, "mcp.one_action", "set, generate or clear — one of them")
        else:
            changes = {}
        if body.public_url is not None:
            changes["public_url"] = body.public_url
        held = {"mcp_token": "KW_MCP_TOKEN", "mcp_operate_token": "KW_MCP_OPERATE_TOKEN",
                "public_url": "KW_PUBLIC_URL"}
        for field, env_name in held.items():
            if field in changes and os.environ.get(env_name) is not None:
                raise refused(422, "mcp.field_from_env", f"{field} 由环境变量 {env_name} 提供，页面不可修改；请在部署侧调整",
                               field=field, env=env_name)
        content = save_edited(set_fields(raw_text(), changes), actor, body.version or None,
                              "save", "mcp")
        if made is not None:
            response.headers["Cache-Control"] = "no-store"  # the token is said once, here alone
            return {"role": body.role, "token": made, "saved": True}
        standing = _mcp_standing()
        return {"saved": True, "read": standing["read"], "operate": standing["operate"],
                "public_url": standing["public_url"], "version": version_of(content)}

    @api.post("/api/integrations/channels/{name}/test")
    async def test_channel(name: str, actor=Depends(maintainer)):
        """Checks the channel's configuration against its platform, as the configuration stands:
        nothing is started, nothing is sent, nothing is changed."""
        if name not in channels.channels():
            raise refused(404, "channel.unknown", f"no channel named {name}", name=name)
        wanted = channel_settings_of(name)
        return vars(await asyncio.to_thread(channels.test, name, wanted))

    @api.post("/api/integrations/channels/{name}/reconnect")
    def reconnect_channel(name: str, actor=Depends(maintainer)):
        """Asks for the channel to be connected again as it is configured. Asked for twice before
        it is done, the two are one; a channel that is not running has nothing to reconnect."""
        if name not in channels.channels():
            raise refused(404, "channel.unknown", f"no channel named {name}", name=name)
        outcome = channels.reconnect(name)
        if outcome == "disabled":
            raise refused(409, "channel.not_enabled", "该渠道未启用，无从重连")
        return {"reconnected": outcome}

    @api.get("/api/docs")
    def docs():
        cfg = config()
        records = {m["doc_slug"]: m for m in manifest(cfg).values()}
        # A document converted from an uploaded file goes by the file's name in the lists: its slug may
        # be no more than a code.
        sources = preprocess.local_sources(cfg.docs_dir)
        for f in cfg.docs_dir.glob("*.txt"):
            records.setdefault(f.stem, {"doc_slug": f.stem, "title": sources.get(f.stem), "provider": "local",
                                        "status": "active", "updated_at": f.stat().st_mtime})
        for slug, record in records.items():
            try:
                with (cfg.docs_dir / f"{slug}.txt").open(encoding="utf-8") as stream:
                    counted = preprocess.picture_counts(stream.readline())
            except OSError:  # a document that is deleted, or was never fetched
                counted = None
            if counted:
                record["pictures"] = counted
        return [records[k] for k in sorted(records)]

    @api.get("/api/corpus/changes")
    def corpus_changes():
        """How the documents on hand differ from those behind the published wiki: what the next
        incremental build would take in, change, or clear. Before anything is published every document
        is one still to be taken in."""
        cfg = config()
        with builds.view_lock:
            room = published_room(cfg)
            snapshot = room / "docs"
            previous = snapshot if room != cfg.docs_dir.parent and snapshot.is_dir() else None
            changes = doc_changes(cfg.docs_dir, previous)
            # A deleted document is gone from hand, so its file is read off the published snapshot.
            named = {**(preprocess.local_sources(previous) if previous else {}), **preprocess.local_sources(cfg.docs_dir)}
            titles = {m["doc_slug"]: m.get("title") for m in manifest(cfg).values()}
            named = {**named, **{slug: title for slug, title in titles.items() if title}}
            mentioned = [slug for group in ("added", "modified", "deleted") for slug in changes[group]]
            return {**changes, "titles": {slug: named.get(slug, slug) for slug in mentioned}}

    @api.post("/api/docs/upload")
    async def upload(file: UploadFile):
        cfg = config()
        name = file.filename or ""
        if (Path(name).name != name or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.startswith(".")
                or Path(name).is_reserved() or Path(name).suffix.lower() not in preprocess.SUPPORTED):
            raise refused(422, "doc.unsupported", "unsupported filename or document type")
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        async with builds.writer:
            target = cfg.raw / name
            # A file converted before keeps the name its document was given, whatever the rule for new
            # names is: uploading it again replaces that document instead of adding one beside it.
            slug = {source: s for s, source in preprocess.local_sources(cfg.docs_dir).items()}.get(name)
            if slug is None:
                slug = preprocess.doc_slug(Path(name).stem + ".txt")
                if any(v["doc_slug"] == slug for v in manifest(cfg).values()):
                    raise refused(409, "doc.slug_synced", "slug belongs to a synced document")
                for f in cfg.raw.rglob("*"):
                    if f.is_file() and f != target and preprocess.doc_slug(f.stem + ".txt") == slug:
                        raise refused(409, "doc.slug_taken", "another source has the same slug")
                if (cfg.docs_dir / (slug + ".txt")).exists() and not target.exists():
                    raise refused(409, "doc.exists", "slug already exists")
            dest = cfg.docs_dir / (slug + ".txt")
            cfg.raw.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=cfg.workspace) as tmp:
                source = Path(tmp) / name
                with source.open("wb") as out:
                    await asyncio.to_thread(shutil.copyfileobj, file.file, out)
                try:
                    # The writer is held, so nothing else is using the model endpoint right now.
                    if not (cfg.wiki_dir / "_index.md").exists() and setup.latest_draft(cfg, active_run()):
                        from .profiles import effective_config, load_profile
                        vision_cfg = effective_config(cfg, load_profile("general"))
                    else:
                        vision_cfg = publication.published_config(cfg)
                    vision = Vision.from_config(vision_cfg, client_factory, cfg.prompts_dir)
                    text = (await asyncio.to_thread(preprocess.stamped, source, vision)).strip()
                except Exception as exc:
                    raise refused(422, "doc.conversion_failed", f"conversion failed: {exc}", error=str(exc)) from exc
                shutil.copyfile(source, target)
                write_text(dest, text + "\n")
            return {"doc_slug": slug}

    @api.delete("/api/docs/{slug}")
    async def delete_doc(slug: str):
        cfg = config()
        if not lint.SLUG_RULE.fullmatch(slug):
            raise HTTPException(404)
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        async with builds.writer:
            if any(m["doc_slug"] == slug for m in manifest(cfg).values()):
                raise refused(409, "doc.synced", "this document is synced: delete it at its source, or take it out of the synced sources")
            doc = cfg.docs_dir / f"{slug}.txt"
            if not doc.is_file():
                raise HTTPException(404, "unknown document")
            # What it was converted from goes with it, or the next preprocess would bring it back. The
            # wiki keeps what it drew from the document until the next incremental build clears it.
            source = preprocess.local_sources(cfg.docs_dir).get(slug)
            if source:
                for f in cfg.raw.rglob("*"):
                    if f.is_file() and f.name == source:
                        f.unlink()
            doc.unlink()
        return {"doc_slug": slug}

    @api.get("/api/docs/{slug}")
    def source_doc(slug: str, run_id: str | None = None):
        if not lint.SLUG_RULE.fullmatch(slug):
            raise HTTPException(404)
        with builds.view_lock:
            if run_id:
                folder = run_folder(run_id)
                if not read_json(folder / "job.json", {}).get("commit"):
                    raise HTTPException(404, "unknown published snapshot")
                room = folder / "stage/data_room"
            else:
                room = published_room(config())
            f = room / "docs" / (slug + ".txt")
            if not f.is_file():
                raise refused(404, "doc.unknown", "unknown document")
            return {"doc_slug": slug, "text": f.read_text(encoding="utf-8")}

    @api.post("/api/sync/feishu")
    async def sync_feishu(dry_run: bool = False, stage_only: bool = False):
        return await sync(dry_run, stage_only)

    @api.post("/api/webhooks/feishu")
    async def webhook(payload: dict):
        options = settings()
        token = credential(options.feishu.verification_token)
        header = payload.get("header") or {}
        received = header.get("token") or payload.get("token")
        if not token or not isinstance(received, str) or not hmac.compare_digest(received.encode(), token.encode()):
            raise HTTPException(403, "invalid verification token")
        if payload.get("type") == "url_verification":
            return {"challenge": payload.get("challenge")}
        if options.enabled and header.get("event_type") in ("drive.file.edit_v1", "drive.file.deleted_v1"):
            event = payload.get("event") or {}
            if event.get("file_token"):
                scheduler.edited(event["file_token"])
        return {"code": 0}

    def run_folder(run_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
            raise HTTPException(404)
        folder = config().runs_dir / run_id
        if not folder.is_dir():
            raise HTTPException(404, "unknown run")
        return folder

    def info(folder):
        job = read_json(folder / "job.json")
        if job:
            if job["status"] == "running" and (not builds.active or builds.active.done()
                    or builds.active.get_name() != job["run_id"]):
                job["status"] = "interrupted"
            return job
        return {"run_id": folder.name, "status": "completed" if (folder / "report.json").exists() else "interrupted"}

    @api.get("/api/runs")
    def runs(limit: int = Query(50, ge=1, le=1000)):
        """The most recent runs first, by when each was last started."""
        folders = (p for p in config().runs_dir.glob("*") if p.is_dir())
        recent = sorted(folders, key=lambda p: recency(p, read_json(p / "job.json", {})), reverse=True)
        return [info(p) for p in recent[:limit]]

    @api.post("/api/runs/build", status_code=202)
    async def build(body: Build):
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        return await builds.start(config(), body.mode)

    @api.get("/api/runs/{run_id}")
    def detail(run_id: str):
        folder = run_folder(run_id)
        return {**info(folder), **{key: read_json(folder / (key+".json")) for key in ("metrics", "report", "checkpoint")},
                "transcripts": [f.name for f in sorted((folder / "transcripts").glob("*.jsonl"))]}

    @api.get("/api/runs/{run_id}/transcripts/{name}")
    def transcript(run_id: str, name: str):
        if not re.fullmatch(r"[\w-]+\.jsonl", name):
            raise HTTPException(404)
        file = run_folder(run_id) / "transcripts" / name
        if not file.is_file():
            raise HTTPException(404)
        return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]

    @api.post("/api/runs/{run_id}/resume", status_code=202)
    async def resume(run_id: str):
        run_folder(run_id)
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        return await builds.start(config(), None, resume=run_id)

    @api.post("/api/runs/{run_id}/cancel", status_code=202)
    async def cancel(run_id: str):
        run_folder(run_id)
        try:
            builds.cancel(run_id)
        except CodedError as exc:
            raise exc.with_status(409)
        return {"run_id": run_id}

    @api.delete("/api/runs/{run_id}")
    async def discard(run_id: str):
        folder = run_folder(run_id)
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        async with builds.writer:
            cfg = config()
            room = published_room(cfg)
            published = None if room == cfg.docs_dir.parent else room.parent.parent.name
            if run_id == published:
                raise refused(409, "build.published", "this run's corpus snapshot is the published one")
            await asyncio.to_thread(builds.discard, cfg, folder)
        return {"run_id": run_id}

    @api.get("/api/runs/{run_id}/events")
    async def run_events(run_id: str, after: int = Query(0, ge=0)):
        folder = run_folder(run_id)
        async def events():
            offset = seq = 0
            while True:
                job = info(folder)
                log = folder / "events.jsonl"
                if log.exists():
                    with log.open("rb") as f:
                        f.seek(offset)
                        lines = f.readlines()
                    for line in lines:
                        if not line.endswith(b"\n"):
                            break
                        offset += len(line)
                        seq += 1
                        if seq > after:
                            yield frame(json.loads(line), seq)
                if job["status"] not in ("running", "queued"):
                    yield frame({"type": "done", **job}, seq+1)
                    return
                await asyncio.sleep(0.2)
        return stream(events())

    def prompt_names():
        return sorted(p.stem for p in prompts.PROMPTS_DIR.glob("*.md"))

    @api.get("/api/prompts")
    def list_prompts():
        return prompt_names()

    @api.get("/api/prompts/{name}")
    def get_prompt(name: str):
        if name not in prompt_names():
            raise HTTPException(404)
        directory = config().prompts_dir
        cfg = config()
        active = publication.active_state(cfg.wiki_dir)
        # Editing follows the domain in use until a different profile is explicitly published.
        effective = publication.published_config(cfg) if active else cfg
        editable = replace(effective, prompt_snapshot=None)
        resolved = prompts.resolve_prompts(editable, names={name})
        builtin = prompts.resolve_prompts(replace(editable, prompts_dir=None), names={name})
        published = active["prompts"].get(name) if active else None
        from .profiles import digest
        return {"name": name, "content": resolved.load(name), "builtin": builtin.load(name),
                "overridden": (directory / (name+".md")).exists(), "origin": resolved.origins[name],
                "pending": bool(published and published["digest"] != digest(resolved.load(name)))}

    @api.put("/api/prompts/{name}")
    async def save_prompt(name: str, body: Prompt, actor=Depends(maintainer)):
        if name not in prompt_names():
            raise HTTPException(404)
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        directory = config().prompts_dir
        if directory.resolve() == prompts.PROMPTS_DIR.resolve():
            raise refused(409, "config.prompts_dir", "configure a separate prompts_dir for overrides")
        write_text(directory / (name+".md"), body.content)
        admin_log(config(), actor, "save", f"prompt:{name}", "saved")
        return get_prompt(name)

    def version_of(text: str) -> str:
        """The version a form is checked against: what the file as it stands says, digested. It moves
        with every save, so a stale form is refused rather than writing over what another saved."""
        import hashlib
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]

    def channel_problems(cfg) -> dict:
        """What would keep a channel from running as the candidate configuration says — checked as
        the candidate stands, with the routing rule as it runs: the compatibility bot holds Feishu
        until a switch of the channel's own names it."""
        problems = {}
        for name in ("feishu", "slack"):
            if name == "feishu" and (os.environ.get("KW_FEISHU_BOT") is None
                                     and not (cfg.channels or {}).get("feishu")):
                continue
            wanted = channel_settings.of(name, cfg)
            if wanted.get("problem"):
                problems[name] = wanted["problem"]
        return problems

    def save_edited(content: str, actor, version: str | None, action: str, target: str) -> str:
        """One configuration change, seen through: the version the form was shown is checked, the
        candidate as a whole is validated, the file is written with a backup and an atomic replace,
        and the running service is set on the new configuration — rolled back, file and all, when
        applying fails, and the affected channels stood down when even the rollback fails. The raw
        text and the channel forms come through here alike."""
        if demo(config()):
            raise refused(403, "config.demo_read_only", "演示工作区不可修改配置：请在部署侧复制一份自己的工作区")
        if builds.writer.locked():
            raise refused(409, "write.in_progress", "another write operation is running")
        previous = raw_text()
        if version is not None and version != version_of(previous):
            raise refused(409, "config.version_conflict", "配置已被其它修改抢先，请刷新后重试")
        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise refused(422, "yaml.invalid", f"invalid YAML: {_yaml_error(exc)}", error=_yaml_error(exc)) from exc
        if not isinstance(data, dict):
            raise refused(422, "yaml.not_mapping", "the configuration must be a mapping, one `name: value` a line")
        old = yaml.safe_load(previous)
        old = old if isinstance(old, dict) else {}
        for key in ("workspace", "raw_dir", "prompts_dir"):
            if data.get(key) != old.get(key):
                raise refused(422, "yaml.startup_only", f"set {key} in the startup configuration", key=key)
        try:
            SyncSettings.model_validate(data.get("sync", {}))
        except ValidationError as exc:
            raise HTTPException(422, str(exc)) from exc
        with tempfile.TemporaryDirectory() as tmp:
            candidate = Path(tmp) / "config.yaml"
            write_text(candidate, content)
            try:
                as_candidate = load_config(candidate)
                validate_config(as_candidate)
            except (TypeError, ValueError, AttributeError) as exc:
                raise HTTPException(422, str(exc)) from exc
            for name, problem in channel_problems(as_candidate).items():
                raise HTTPException(422, f"channels.{name}: {problem}")
        if content == previous:
            return content  # nothing changed: nothing is written, nothing is reconnected
        try:
            if path.exists():  # the version being replaced is kept, and only the latest one
                write_text(path.with_name(path.name + ".bak"), previous)  # as closed as the file, secrets included
            write_text(path, content)
        except OSError as exc:
            raise HTTPException(422, f"the configuration cannot be written here: {exc}") from exc
        try:
            scheduler.reconfigure()
            bot.configure(**bot_settings())
            apply_channels()
        except Exception as exc:
            outcome = "saved, applying failed, rolled back"
            try:
                write_text(path, previous)
                scheduler.reconfigure()
                bot.configure(**bot_settings())
                apply_channels()
            except Exception:
                outcome = "saved, applying failed, channels stood down"  # the rollback itself would not take
                for name in channels.channels():
                    with contextlib.suppress(Exception):
                        channels.apply(name, {"enabled": False})
                log.exception("the saved configuration could not be applied, and the rollback failed")
            admin_log(config(), actor, action, target, outcome)
            raise refused(503, "config.apply_failed", f"配置已保存但未能应用（{exc}），已回滚并保持原运行状态",
                           error=str(exc)) from exc
        admin_log(config(), actor, action, target, "saved")
        return content

    @api.get("/api/config")
    def get_config(actor=Depends(maintainer)):
        return {"text": masked(raw_text())}

    @api.get("/api/config/example")
    def get_config_example(actor=Depends(maintainer)):
        example_path = Path(__file__).resolve().parent.parent / "config.example.yaml"
        if not example_path.is_file():
            raise refused(404, "config.example_missing", "the default configuration example is not installed")

        example = example_path.read_text(encoding="utf-8")
        current = yaml.safe_load(raw_text()) or {}
        # These paths belong to deployment startup. Keep the values the active config has,
        # including omitting a key when the active config relies on its default.
        for key in ("workspace", "raw_dir", "prompts_dir"):
            sample_value = current.get(key)
            lines = example.splitlines()
            key_line = re.compile(rf"^{re.escape(key)}\s*:")
            replacement = None
            if key in current:
                replacement = yaml.safe_dump(
                    {key: sample_value}, allow_unicode=True, sort_keys=False
                ).rstrip()
            if any(key_line.match(line) for line in lines):
                example = "\n".join(
                    replacement if key_line.match(line) and replacement is not None else line
                    for line in lines
                    if not (key_line.match(line) and replacement is None)
                ) + ("\n" if example.endswith("\n") else "")
            elif replacement is not None:
                example = example.rstrip() + "\n\n" + replacement + "\n"

        return {"text": example}

    @api.put("/api/config")
    async def save_config(body: ConfigFile, request: Request, actor=Depends(maintainer)):
        if UNQUOTED_MASK.search(body.text):
            raise refused(422, "yaml.mask_unquoted", f"write the mask as '{MASK}', or type the secret over it",
                           mask=MASK)
        try:
            content = with_secrets(body.text, raw_text())
        except yaml.YAMLError as exc:
            raise refused(422, "yaml.invalid", f"invalid YAML: {_yaml_error(exc)}", error=_yaml_error(exc)) from exc
        except CodedError as exc:
            if isinstance(exc, Refused):
                raise  # already refused with its status: the file on the server, not the text sent
            raise refused(422, exc.code, str(exc), **exc.params) from exc
        content = save_edited(content, actor, request.headers.get("if-match"), "save", "config")
        return {"text": masked(content)}

    def mcp_tokens():
        cfg = config()
        return cfg.mcp_token, cfg.mcp_operate_token

    async def start_build(mode):
        return await build(Build(mode=mode))

    # The knowledge base as MCP tools, behind the tokens. The route goes before the ones that take
    # every path; the tokens are read for each request, so saving them on the configuration page is
    # enough for them to take effect.
    mcp = Endpoint(
        Base(built=lambda: config().wiki_dir.is_dir(),
             history=lambda turns: clip_history(turns, config().qa_history_turns, config().qa_history_chars),
             ask=answer, search=readings.search, page=readings.page, conflicts=readings.conflicts,
             rule=readings.rule, revision=readings.revision,
             changes=corpus_changes, runs=runs, run=detail,
             building=lambda: builds.active is not None and not builds.active.done(),
             start=start_build, sync=sync_feishu),
        tokens=mcp_tokens)
    api.state.mcp = mcp
    api.router.routes.append(mcp.route())

    # Serve built frontend (web/dist) when available for single-command deployment.
    web_dist = Path(__file__).resolve().parent.parent / "web" / "dist"
    if (web_dist / "index.html").is_file():
        if (web_dist / "assets").is_dir():
            api.mount("/assets", StaticFiles(directory=str(web_dist / "assets")), name="assets")

        @api.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(404)
            candidate = (web_dist / full_path).resolve()
            if full_path and candidate.is_file() and web_dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(web_dist / "index.html")

    return api


def validate_config(cfg):
    from pydantic import TypeAdapter
    from .config import Config
    from dataclasses import asdict
    validated = TypeAdapter(Config).validate_python(asdict(cfg))
    if asdict(validated) != asdict(cfg):
        raise ValueError("incorrect YAML value type")
    if min(cfg.batch_chars, cfg.batch_tokens, cfg.max_concurrency, cfg.limits.max_steps, cfg.max_images_per_doc,
           cfg.qa_concurrency, cfg.qa_history_chars) <= 0 or cfg.retries < 0:
        raise ValueError("batch size, concurrency, image and step limits must be positive")
    if cfg.qa_history_turns < 0:
        raise ValueError("qa_history_turns cannot be negative")
    if cfg.runs_retention < 0:
        raise ValueError("runs_retention cannot be negative")
    if cfg.public_url and not re.match(r"^https?://\S+$", cfg.public_url):
        raise ValueError("public_url must be the address the web pages are reached at, like https://kb.example.com")
    for name in ("mcp_token", "mcp_operate_token"):
        if getattr(cfg, name) and not re.fullmatch(r"[!-~]{8,}", getattr(cfg, name)):
            raise ValueError(f"{name} must be at least 8 characters of letters, digits or symbols, without spaces")
    if cfg.mcp_token and cfg.mcp_token == cfg.mcp_operate_token:
        raise ValueError("mcp_token and mcp_operate_token must differ: the second may do what the first may not")


SECRET_FIELDS = ("api_key", "app_secret", "verification_token", "mcp_token", "mcp_operate_token")
MASK = "********"
# The mask as it may be typed by hand, without the quotes that keep YAML from reading it as an alias.
UNQUOTED_MASK = re.compile(rf"(?<!['\"]){re.escape(MASK)}(?!['\"])")


def _yaml_error(exc):
    """What is wrong with a file that does not parse, in one line: where the parser gave up and,
    for a construct left open, where that construct starts."""
    def where(mark):
        return "" if mark is None else f"line {mark.line + 1}, column {mark.column + 1}"

    said = ": ".join(part for part in (where(getattr(exc, "problem_mark", None)), getattr(exc, "problem", None)) if part)
    context = getattr(exc, "context", None)
    if context:
        started = where(getattr(exc, "context_mark", None))
        said += f" ({context}{f', started at {started}' if started else ''})"
    return said or str(exc)


def _secrets(node, place=()):
    """Every secret of a parsed YAML document: the keys and list positions that lead to it, and its
    node. A secret is what a key of SECRET_FIELDS holds, when it holds something."""
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            if key.value in SECRET_FIELDS:
                if isinstance(value, yaml.ScalarNode) and value.value and value.tag != "tag:yaml.org,2002:null":
                    yield (*place, key.value), value
            else:
                yield from _secrets(value, (*place, key.value))
    elif isinstance(node, yaml.SequenceNode):
        for index, item in enumerate(node.value):
            yield from _secrets(item, (*place, index))


def _rewritten(text, swaps):
    """`text` with what each (node, replacement) of `swaps` covers replaced. The spans do not overlap,
    so they are rewritten from the last one back."""
    lines = text.split("\n")
    for node, replacement in sorted(swaps, key=lambda swap: (swap[0].start_mark.line, swap[0].start_mark.column),
                                    reverse=True):
        first, last = node.start_mark.line, node.end_mark.line
        lines[first] = f"{lines[first][:node.start_mark.column]}{replacement}{lines[last][node.end_mark.column:]}"
        del lines[first + 1:last]
    return "\n".join(lines)


def masked(text):
    """A configuration file as written, each secret replaced by the mask: the form in which the page
    shows the file and sends it back. Comments and layout stay. The mask is quoted, since on its own
    an asterisk starts an alias in YAML."""
    return _rewritten(text, [(node, f"'{MASK}'") for _, node in _secrets(yaml.compose(text))])


def _as_written(text, node):
    """A secret as the file spells it, quotes and all. One written over several lines, which the
    mask's place cannot hold, is put on one line."""
    if node.start_mark.line == node.end_mark.line:
        return text.split("\n")[node.start_mark.line][node.start_mark.column:node.end_mark.column]
    return json.dumps(node.value, ensure_ascii=False)


_PLAIN_SCALAR = re.compile(r"^[A-Za-z0-9_./:@${}<>-]+$")
_AMBIGUOUS = {"true", "false", "null", "yes", "no", "on", "off", "~", ""}


def _spelled(value) -> str:
    """A value as YAML writes it: plain when a plain scalar can hold it, quoted when it cannot. A
    list or a mapping is written as the flow form JSON gives, which YAML takes as it is."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str) and _PLAIN_SCALAR.match(value) and value.lower() not in _AMBIGUOUS:
        return value
    return json.dumps(value, ensure_ascii=False)


def _place_to_add(mapping, text) -> tuple[int, int]:
    """Where a missing key of a mapping is added: on the line after the mapping's last, at its
    children's indentation. A document with nothing in it takes its first line; a mapping not in
    block style cannot be added to in place."""
    if mapping is None:
        return len(text.split("\n")), 0
    if not isinstance(mapping, yaml.MappingNode):
        raise ValueError("the place to add it to is not a mapping: edit the file by hand")
    if mapping.flow_style:
        raise ValueError("the place to add it to is written as a flow mapping: edit the file by hand")
    keys = [key for key, _ in mapping.value]
    if not keys:
        raise ValueError("the place to add it to is empty and shaped differently than a block:"
                         " edit the file by hand")
    after = max(value.end_mark.line for _, value in mapping.value)
    return after + 1, keys[0].start_mark.column


def _lines_of(tree: dict, indent: int) -> list[str]:
    """A tree of fields as YAML lines: a parent holds its children under it, a leaf stands as one
    line, and a value that is a list or a mapping is written as the flow form JSON gives."""
    lines = []
    for key, value in tree.items():
        place = "  " * indent
        if isinstance(value, dict) and value:
            lines.append(f"{place}{key}:")
            lines += _lines_of(value, indent + 1)
        else:
            spelled = _spelled(value)
            lines.append(f"{place}{key}:" + (f" {spelled}" if spelled else ""))
    return lines


def set_fields(text, changes):
    """`text`, a configuration as written, with each named field — `channels.feishu.enabled`,
    `mcp_token` — changed in place: an existing key's value replaced where it stands, a missing key
    added under its parents (the parents added with it when they are missing too, several missing
    fields of one place added together), and None taking a key out — a key that is not there is
    left alone. Comments, unknown fields and the layout of the rest are left as they were; a
    structure too intricate to edit in place raises ValueError saying where to edit by hand."""
    windows = "\r\n" in text  # a file written on Windows keeps the endings it was written with
    text = text.replace("\r\n", "\n")
    document = yaml.compose(text)
    lines = text.split("\n")
    edits = []    # one per change, applied from the last place in the file back
    inserts = {}  # (line, column) -> the tree of fields to add there, merged

    def add_missing(mapping, segments, value):
        line, column = _place_to_add(mapping, text)
        tree = inserts.setdefault((line, column), {})
        for segment in segments[:-1]:
            tree = tree.setdefault(segment, {})
        tree[segments[-1]] = value

    for path, change in changes.items():
        segments = path.split(".")
        mapping, at = document, 0
        for step in segments[:-1]:
            found = None
            if isinstance(mapping, yaml.MappingNode):
                for key, value in mapping.value:
                    if isinstance(key, yaml.ScalarNode) and key.value == step:
                        found = value
                        break
            elif isinstance(mapping, yaml.SequenceNode) and step.lstrip("-").isdigit():
                # a step into one item of a list: the registered targets, one at a time
                index = int(step)
                found = mapping.value[index] if 0 <= index < len(mapping.value) else None
            if found is None:
                if change is not None:  # a removal of what is not there is no change at all
                    add_missing(mapping, segments[at:], change)
                break
            mapping, at = found, at + 1
        else:
            for key, value in (mapping.value if isinstance(mapping, yaml.MappingNode) else []):
                if isinstance(key, yaml.ScalarNode) and key.value == segments[-1]:
                    if change is None:
                        edits.append(("remove", key.start_mark.line, value.end_mark.line))
                    elif isinstance(value, yaml.SequenceNode):
                        # a list written in block form becomes the flow form, on its key's line
                        edits.append(("replace", key.start_mark, value.end_mark,
                                      f"{key.value}: {_spelled(change)}"))
                    elif isinstance(value, yaml.ScalarNode):
                        edits.append(("replace", value.start_mark, value.end_mark, _spelled(change)))
                    else:
                        raise ValueError(f"{path} holds a whole section, not one value: edit the file by hand")
                    break
            else:
                if change is not None:
                    add_missing(mapping, [segments[-1]], change)

    for (line, column), tree in inserts.items():
        edits.append(("insert", line, _lines_of(tree, column // 2)))

    for edit in sorted(edits, key=lambda e: e[1] if e[0] != "replace" else e[1].line, reverse=True):
        if edit[0] == "replace":
            _, start, end, spelled = edit
            if end.line == start.line:  # the value stands whole on its own line
                lines[start.line] = f"{lines[start.line][:start.column]}{spelled}{lines[end.line][end.column:]}"
                continue
            # a value written over several lines: the flow form takes its place, and the line
            # the span ends on — the next key's line, in a block file — stays whole, as it was
            lines[start.line] = f"{lines[start.line][:start.column]}{spelled}"
            del lines[start.line + 1:end.line]
        elif edit[0] == "remove":
            _, first, last = edit
            del lines[first:last + 1]
        else:
            _, line, added = edit
            if lines and lines[-1] == "" and line >= len(lines) - 1:
                line = len(lines) - 1  # the file ends with its newline: the addition goes before it
            line = min(line, len(lines))
            lines[line:line] = added
    out = "\n".join(lines)
    return out.replace("\n", "\r\n") if windows else out


def with_secrets(text, previous):
    """`text`, a configuration as the page shows it, with each mask that was left as it is set back
    to what `previous`, the file as it was, holds at the same place. A mask that nothing there
    answers for raises ValueError: saved as it is, the mask would become the secret."""
    kept = {place: _as_written(previous, node) for place, node in _secrets(yaml.compose(previous))}
    swaps = []
    for place, node in _secrets(yaml.compose(text)):
        if node.value != MASK:
            continue
        if place not in kept:
            raise CodedError("yaml.mask_orphan", f"{'.'.join(map(str, place))} is still {MASK} and has no earlier value"
                                                     " to keep: type the secret", place=".".join(map(str, place)), mask=MASK)
        swaps.append((node, kept[place]))
    return _rewritten(text, swaps)


app = create_app()
