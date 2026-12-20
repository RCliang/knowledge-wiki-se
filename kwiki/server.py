"""Local administrative API. Run with python -m uvicorn kwiki.server:app --port 8080."""
import asyncio
import contextlib
import hmac
import json
import os
import re
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Literal

import httpx
import yaml
from fastapi import FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from filelock import FileLock
from pydantic import BaseModel, Field, ValidationError

from . import browse, discovery, lint, preprocess, prompts, publication, query, setup, worktree
from .profiles import ProfileSpec, catalog
from .bot import FeishuBot
from .builds import Builds, recency
from .config import load_config
from .incremental import doc_changes
from .mcp import Base, Endpoint
from .pipeline import default_client_factory
from .query import clip_history
from .search import Retrieval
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


class Gate:
    """Lets a limited number of questions run at once and keeps the others waiting, in order of
    arrival. Each caller names the limit, so a changed setting applies without a restart."""

    def __init__(self):
        self.limit, self.active = 1, 0
        self.waiters: list[asyncio.Future] = []

    def enter(self, limit: int) -> asyncio.Future | None:
        """Take a slot, or get a ticket to wait for one."""
        self.limit = max(1, limit)
        if not self.waiters and self.active < self.limit:
            self.active += 1
            return None
        ticket = asyncio.get_running_loop().create_future()
        self.waiters.append(ticket)
        return ticket

    def ahead(self, ticket: asyncio.Future) -> int:
        return self.waiters.index(ticket)

    async def wait(self, ticket: asyncio.Future) -> None:
        """Return holding a slot, or raise without holding one."""
        try:
            await ticket
        except asyncio.CancelledError:
            # Cancelling the waiter cancels the ticket it waits on, unless the slot had already come to it.
            if ticket.done() and not ticket.cancelled():
                self.release()  # the slot came as the question was given up: pass it on
            else:
                self.drop(ticket)
            raise

    def release(self) -> None:
        self.active -= 1
        while self.waiters and self.active < self.limit:
            ticket = self.waiters.pop(0)
            if not ticket.done():  # one that was given up while waiting needs no slot
                self.active += 1
                ticket.set_result(None)

    def drop(self, ticket: asyncio.Future | None) -> None:
        """A ticket that will not be waited for after all."""
        if ticket is not None and ticket in self.waiters:
            self.waiters.remove(ticket)


class Build(BaseModel):
    mode: Literal["full", "incremental"] = "full"


class Revision(BaseModel):
    sha: str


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
            raise HTTPException(409, f"{path.name} on the server is not valid YAML, fix it there: {_yaml_error(exc)}") from exc
        return text

    def config():
        cfg = load_config(path, allow_invalid_profile=True)
        return replace(cfg, prompts_dir=cfg.prompts_dir or cfg.workspace / "prompts")

    def settings():
        return SyncSettings.model_validate(config().sync)

    builds = Builds(client_factory)
    questions = Gate()
    discovery_tasks: dict[str, asyncio.Task] = {}

    def active_run():
        return builds.run_id if builds.active and not builds.active.done() else None

    async def sync(dry_run=False, stage_only=False):
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        await builds.writer.acquire()
        handed_off = False
        try:
            cfg, options = config(), settings().feishu
            if not options.sources:
                raise ValueError("configure at least one Feishu source")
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
        """What the Feishu bot is to do under the configuration as it is."""
        cfg = config()
        app_id, secret = credential(settings().feishu.app_id), credential(settings().feishu.app_secret)
        return {"enabled": cfg.feishu_bot and bool(app_id and secret), "app_id": app_id, "app_secret": secret,
                "public_url": cfg.public_url, "turns": cfg.qa_history_turns, "chars": cfg.qa_history_chars,
                "detail": "" if not cfg.feishu_bot else
                "feishu_bot is on, but the Feishu app is not named: set sync.feishu.app_id and app_secret"}

    @contextlib.asynccontextmanager
    async def lifespan(app):
        cfg = config()
        cfg.workspace.mkdir(parents=True, exist_ok=True)
        with FileLock(str(cfg.workspace / ".kwiki-server.lock"), timeout=0):
            recover(cfg.docs_dir.parent)
            settings()
            bot.configure(**bot_settings())
            await asyncio.to_thread(builds.prune, cfg)
            task = asyncio.create_task(scheduler.run())
            try:
                async with mcp.open():
                    yield
            finally:
                # Recommendation jobs are local to the service; a canceled job never changes the draft.
                tasks = list(discovery_tasks.values())
                for pending in tasks:
                    pending.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                bot.stop()  # no question comes in while the rest is put away
                await mcp.questions.close()
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                if builds.active:
                    await builds.active

    api = FastAPI(title="kwiki", lifespan=lifespan)

    @api.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @api.exception_handler(httpx.HTTPError)
    async def upstream(request, exc):
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    def manifest(cfg):
        return read_json(cfg.docs_dir.parent / "manifest.json", {})

    def references(room):
        """What a `[source: …]` may name: the synced documents of the manifest, and for a document
        converted from an uploaded file, the file it came from."""
        refs = dict(read_json(room / "manifest.json", {}))
        for slug, source in preprocess.local_sources(room / "docs").items():
            refs.setdefault(slug, {"doc_slug": slug, "title": source, "provider": "local"})
        return refs

    def published_room(cfg):
        if (cfg.wiki_dir / ".git").exists():
            try:
                rid = worktree.corpus_id(cfg.wiki_dir)
            except ValueError:  # repository with no commits yet
                rid = None
            if rid:
                return cfg.runs_dir / rid / "stage/data_room"
        return cfg.docs_dir.parent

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
            raise HTTPException(404, str(exc)) from exc
        if draft.get("discovery", {}).get("status") == "running" and draft_id not in discovery_tasks:
            draft["discovery"]["status"] = "interrupted"
            draft["discovery"]["error"] = "服务已重启，请重新推荐"
            setup.save_draft(cfg, draft)
        if revision is not None and draft["revision"] != revision:
            raise HTTPException(409, "draft revision changed; reload")
        return draft

    @api.get("/api/profiles")
    def profiles():
        return catalog()

    @api.get("/api/profile")
    def profile_status():
        cfg = config()
        with builds.view_lock:
            state = publication.active_state(cfg.wiki_dir)
            return {"built": (cfg.wiki_dir / "_index.md").exists(), "active": state["profile"] if state else None,
                    "configured": cfg.profile_spec.payload() if cfg.profile_spec else None,
                    "configuration_error": cfg.profile_error or None,
                    "draft": setup.latest_draft(cfg, active_run()), "revision": browse.revision(cfg.wiki_dir),
                    "read_only_config": path.exists() and not os.access(path, os.W_OK)}

    class SetupModel(BaseModel):
        base_url: str = Field(min_length=1, max_length=2000)
        model: str = Field(min_length=1, max_length=200)
        api_key: str | None = Field(default=None, max_length=4000)

    def model_settings():
        model = config().model_for("extract")
        return {"base_url": model.base_url, "model": model.model}

    @api.get("/api/setup/model")
    def get_setup_model():
        return model_settings()

    @api.post("/api/setup/model")
    async def save_setup_model(body: SetupModel):
        from urllib.parse import urlsplit
        url = urlsplit(body.base_url)
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
            raise HTTPException(422, "model endpoint must be an HTTP(S) URL without credentials")
        values = body.model_dump(exclude_none=True)
        try:
            text = setup.edit_model_yaml(raw_text(), values)
            await save_config(ConfigFile(text=text))
        except OSError as exc:
            raise HTTPException(409, "configuration is read-only; modify it at deployment") from exc
        return model_settings()

    @api.post("/api/setup/check")
    async def check_setup():
        try:
            return await asyncio.wait_for(setup.check_model(config(), client_factory), timeout=45)
        except asyncio.TimeoutError:
            return {"text": "failed", "tools": "unknown", "error": "模型检测超时"}

    @api.post("/api/profile/drafts")
    async def create_profile_draft(body: DraftCreate):
        cfg = config()
        if body.base_commit and body.base_commit != browse.revision(cfg.wiki_dir):
            raise HTTPException(409, "knowledge base changed; reload")
        return setup.create_draft(cfg, body.profile_id, body.version)

    @api.get("/api/profile/drafts/{draft_id}")
    def profile_draft(draft_id: str):
        return get_draft(config(), draft_id)

    @api.put("/api/profile/drafts/{draft_id}")
    async def edit_profile_draft(draft_id: str, body: DraftEdit):
        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        if setup.draft_in_use(cfg, draft, active_run()):
            raise HTTPException(409, "draft already applied")
        return setup.update_draft(cfg, draft, body.profile.payload())

    @api.post("/api/profile/drafts/{draft_id}/discover", status_code=202)
    async def discover_profile(draft_id: str, body: DiscoveryRequest):
        import uuid

        cfg = config()
        draft = get_draft(cfg, draft_id, body.revision)
        if setup.draft_in_use(cfg, draft, active_run()):
            raise HTTPException(409, "draft already applied")
        if draft_id in discovery_tasks or builds.writer.locked():
            raise HTTPException(409, "another operation is running")
        async with builds.writer:
            corpus = publication.corpus_digest(cfg)
            base = browse.revision(cfg.wiki_dir)
            runtime = publication.runtime_digest(cfg)
            sample = await asyncio.to_thread(discovery.sample_documents, cfg.docs_dir, body.selected_docs)
            if not sample:
                raise HTTPException(422, "no readable documents selected")
            draft = get_draft(cfg, draft_id, body.revision)
            original = setup.without_suggestions(draft)
            job_id = uuid.uuid4().hex
            draft["discovery"] = {"job_id": job_id, "status": "running"}

        def current():
            latest = setup.get_draft(cfg, draft_id)
            if latest["revision"] == body.revision and latest.get("discovery", {}).get("job_id") == job_id:
                return latest
            return None

        def finish(status, error=None):
            latest = current()
            if latest is not None:
                latest["discovery"] = {"job_id": job_id, "status": status}
                if error:
                    latest["discovery"]["error"] = error
                setup.save_draft(cfg, latest)

        async def run():
            try:
                proposal = await asyncio.wait_for(discovery.propose(cfg, original, sample, client_factory), timeout=180)
                latest = current()
                if latest is None:
                    return
                if (setup.draft_in_use(cfg, latest, active_run()) or corpus != publication.corpus_digest(cfg)
                        or base != browse.revision(cfg.wiki_dir) or runtime != publication.runtime_digest(config())):
                    finish("stale", "资料或配置已变化，请重新推荐")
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
                finish("failed", f"结构推荐失败：{exc}。可重试或使用领域配置")
            except Exception as exc:
                finish("failed", f"结构推荐失败（{type(exc).__name__}），可重试或使用领域配置")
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
            raise HTTPException(409, "another operation is running")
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
                raise HTTPException(409, "idempotency key belongs to another preview")
            if (applied["key"] == body.idempotency_key and applied["preview_id"] == body.preview_id
                    and (cfg.runs_dir / applied["run_id"] / "job.json").is_file()):
                return {"run_id": applied["run_id"]}
            if setup.draft_in_use(cfg, draft, active_run()):
                raise HTTPException(409, "draft already applied")
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        await builds.writer.acquire()
        handed_off = False
        try:
            current = setup.preview_draft(cfg, draft)
            if current["preview_id"] != body.preview_id:
                raise HTTPException(409, "inputs changed; preview again")
            if current["blockers"]:
                raise HTTPException(422, "; ".join(current["blockers"]))
            if current["removed_types"] and not body.archive_removed_types:
                raise HTTPException(422, "confirm archiving removed types in the previous Git revision")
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

    demo_room = Path(__file__).resolve().parent.parent / "examples" / "demo_workspace"
    demo_wiki = demo_room / "wiki"

    @api.get("/api/demo/wiki/tree")
    def demo_tree():
        return {**browse.tree(lint.load_wiki(demo_wiki)), "revision": browse.revision(demo_wiki)}

    @api.get("/api/demo/wiki/revision")
    def demo_revision():
        return {"revision": browse.revision(demo_wiki)}

    @api.get("/api/demo/wiki/page/{path:path}")
    def demo_page(path: str):
        files = lint.load_wiki(demo_wiki)
        if path not in files:
            raise HTTPException(404, "demo page not found")
        return browse.page(files, path, references(demo_room / "data_room"))

    @api.get("/api/demo/wiki/graph")
    def demo_graph(entity_type: str | None = None, center: str | None = None, hops: int = Query(1, ge=0, le=10)):
        return browse.graph(lint.load_wiki(demo_wiki), center, hops, entity_type)

    @api.get("/api/demo/wiki/search")
    def demo_search(q: str = Query(min_length=1)):
        return browse.search(lint.load_wiki(demo_wiki), q)

    @api.get("/api/demo/docs/{slug}")
    def demo_source(slug: str):
        if not lint.SLUG_RULE.fullmatch(slug):
            raise HTTPException(404)
        source = demo_room / "data_room/docs" / f"{slug}.txt"
        if not source.is_file():
            raise HTTPException(404)
        return {"doc_slug": slug, "text": source.read_text(encoding="utf-8")}

    @api.get("/api/wiki/tree")
    def tree():
        cfg = config()
        with builds.view_lock:
            return {**browse.tree(lint.load_wiki(cfg.wiki_dir)), "revision": browse.revision(cfg.wiki_dir)}

    @api.get("/api/wiki/revision")
    def wiki_revision():
        """Lets the browser tell whether the wiki it shows is still the published one."""
        with builds.view_lock:
            return {"revision": browse.revision(config().wiki_dir)}

    @api.get("/api/wiki/conflicts")
    def list_conflicts():
        cfg = config()
        with builds.view_lock:
            files = lint.load_wiki(cfg.wiki_dir)
            room = published_room(cfg)
            rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
            return browse.conflicts(files, references(room), rid)

    @api.get("/api/wiki/page/{path:path}")
    def page(path: str):
        cfg = config()
        with builds.view_lock:
            files = lint.load_wiki(cfg.wiki_dir)
            if path not in files:
                raise HTTPException(404, "page not found")
            room = published_room(cfg)
            rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
            return browse.page(files, path, references(room), rid)

    @api.get("/api/wiki/graph")
    def graph(entity_type: str | None = None, center: str | None = None, hops: int = Query(1, ge=0, le=10)):
        with builds.view_lock:
            return browse.graph(lint.load_wiki(config().wiki_dir), center, hops, entity_type)

    @api.get("/api/wiki/search")
    def search(q: str = Query(min_length=1)):
        with builds.view_lock:
            return browse.search(lint.load_wiki(config().wiki_dir), q)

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
            raise HTTPException(409, "another write operation is running")
        with builds.view_lock:
            cfg = config()
            target = worktree.revision(cfg.wiki_dir, body.sha)
            result = {"sha": worktree.rollback(cfg.wiki_dir, body.sha)}
            previous = worktree.corpus_id(cfg.wiki_dir, target)
            if previous and not (cfg.runs_dir / previous / "stage/data_room/docs").is_dir():
                result["warning"] = ("the corpus snapshot of this version was cleaned up: citations cannot open "
                                     "their source until a full build is started by hand")
            return result

    retrieval = Retrieval()  # one index of the published wiki for every question this service answers
    api.state.retrieval = retrieval

    async def answer(question, history):
        """Answers as the page and the Feishu bot are answered: the question's events one after
        another on this loop, `queued` first when it has to wait its turn."""
        cfg = config()
        if not cfg.wiki_dir.is_dir():
            raise LookupError("wiki has not been built")
        # The reader is told at once when the question has to wait, so it can say so.
        ticket = questions.enter(cfg.qa_concurrency)
        holding = ticket is None  # a slot taken at once is held from here on
        try:
            if ticket is not None:
                yield {"type": "queued", "ahead": questions.ahead(ticket)}
                await questions.wait(ticket)
                holding = True
            queue = asyncio.Queue()
            with tempfile.TemporaryDirectory() as tmp:
                snapshot = replace(cfg, workspace=Path(tmp))
                def pin():
                    with builds.view_lock:
                        pinned_cfg = replace(publication.published_config(cfg), workspace=Path(tmp))
                        pinned_prompts = prompts.resolve_prompts(pinned_cfg, names={"qa_system", "qa_history"})
                        snapshot.wiki_dir.mkdir()
                        pages = lint.load_wiki(cfg.wiki_dir)
                        for name, value in pages.items():
                            write_text(snapshot.wiki_dir / name, value)
                        room = published_room(cfg)
                        rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
                        return references(room), rid, pages, browse.revision(cfg.wiki_dir), pinned_cfg, pinned_prompts
                try:
                    refs, rid, pages, version, snapshot, pinned_prompts = await asyncio.to_thread(pin)
                except ValueError as exc:
                    yield {"type": "error", "error": str(exc)}
                    return
                # The question's words are looked up in the wiki before the model is asked, off this
                # loop. The index is kept from question to question, and built again only when what
                # is published has changed.
                leads = await asyncio.to_thread(retrieval.hits, version, pages, question) if cfg.qa_retrieve else None
                def pages_of(text):
                    """The wiki pages an answer names, by path: what a link from outside, the bot's
                    card, can open where the wiki is read."""
                    named = {Path(name).stem: name for name in pages}
                    found = (target if target in pages else named.get(Path(target).stem) for target in browse.links(text))
                    return list(dict.fromkeys(path for path in found if path))
                async def run():
                    def emit(event):
                        if event["type"] == "answer":
                            event["sources"] = browse.sources(event["text"], refs, rid)
                            event["outlinks"] = browse.links(event["text"])
                            event["pages"] = pages_of(event["text"])
                        queue.put_nowait(event)
                    try:
                        await query.ask(question, snapshot, client_factory=client_factory, prompts_dir=pinned_prompts, on_event=emit,
                                        history=history, stream=cfg.qa_stream, leads=leads)
                    except Exception as exc:
                        emit({"type": "error", "error": str(exc)})
                    finally:
                        queue.put_nowait(None)
                task = asyncio.create_task(run())
                try:
                    while (event := await queue.get()) is not None:
                        yield event
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
        finally:
            if holding:
                questions.release()
            else:
                questions.drop(ticket)

    bot = FeishuBot(answer)
    api.state.bot = bot

    @api.post("/api/query")
    async def ask(body: Question):
        if not config().wiki_dir.is_dir():
            raise HTTPException(404, "wiki has not been built")
        history = clip_history([turn.model_dump() for turn in body.history],
                               config().qa_history_turns, config().qa_history_chars)

        async def events():
            async for event in answer(body.question, history):
                yield frame(event)

        return stream(events())

    @api.get("/api/bot")
    def bot_state():
        """How the Feishu bot is, for the page to show."""
        return bot.state()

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
            raise HTTPException(422, "unsupported filename or document type")
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        async with builds.writer:
            target = cfg.raw / name
            # A file converted before keeps the name its document was given, whatever the rule for new
            # names is: uploading it again replaces that document instead of adding one beside it.
            slug = {source: s for s, source in preprocess.local_sources(cfg.docs_dir).items()}.get(name)
            if slug is None:
                slug = preprocess.doc_slug(Path(name).stem + ".txt")
                if any(v["doc_slug"] == slug for v in manifest(cfg).values()):
                    raise HTTPException(409, "slug belongs to a synced document")
                for f in cfg.raw.rglob("*"):
                    if f.is_file() and f != target and preprocess.doc_slug(f.stem + ".txt") == slug:
                        raise HTTPException(409, "another source has the same slug")
                if (cfg.docs_dir / (slug + ".txt")).exists() and not target.exists():
                    raise HTTPException(409, "slug already exists")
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
                    raise HTTPException(422, f"conversion failed: {exc}") from exc
                shutil.copyfile(source, target)
                write_text(dest, text + "\n")
            return {"doc_slug": slug}

    @api.delete("/api/docs/{slug}")
    async def delete_doc(slug: str):
        cfg = config()
        if not lint.SLUG_RULE.fullmatch(slug):
            raise HTTPException(404)
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        async with builds.writer:
            if any(m["doc_slug"] == slug for m in manifest(cfg).values()):
                raise HTTPException(409, "this document is synced: delete it at its source, or take it out of the synced sources")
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
                raise HTTPException(404)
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
            raise HTTPException(409, "another write operation is running")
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
            raise HTTPException(409, "another write operation is running")
        return await builds.start(config(), None, resume=run_id)

    @api.post("/api/runs/{run_id}/cancel", status_code=202)
    async def cancel(run_id: str):
        run_folder(run_id)
        try:
            builds.cancel(run_id)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return {"run_id": run_id}

    @api.delete("/api/runs/{run_id}")
    async def discard(run_id: str):
        folder = run_folder(run_id)
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        async with builds.writer:
            cfg = config()
            room = published_room(cfg)
            published = None if room == cfg.docs_dir.parent else room.parent.parent.name
            if run_id == published:
                raise HTTPException(409, "this run's corpus snapshot is the published one")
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
    async def save_prompt(name: str, body: Prompt):
        if name not in prompt_names():
            raise HTTPException(404)
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        directory = config().prompts_dir
        if directory.resolve() == prompts.PROMPTS_DIR.resolve():
            raise HTTPException(409, "configure a separate prompts_dir for overrides")
        write_text(directory / (name+".md"), body.content)
        return get_prompt(name)

    @api.get("/api/config")
    def get_config():
        return {"text": masked(raw_text())}

    @api.put("/api/config")
    async def save_config(body: ConfigFile):
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        previous = raw_text()
        try:
            content = with_secrets(body.text, previous)
            data = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            said = f"write the mask as '{MASK}', or type the secret over it" if UNQUOTED_MASK.search(body.text) \
                else f"invalid YAML: {_yaml_error(exc)}"
            raise HTTPException(422, said) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not isinstance(data, dict):
            raise HTTPException(422, "the configuration must be a mapping, one `name: value` a line")
        old = yaml.safe_load(previous)
        old = old if isinstance(old, dict) else {}
        for key in ("workspace", "raw_dir", "prompts_dir"):
            if data.get(key) != old.get(key):
                raise HTTPException(422, f"set {key} in the startup configuration")
        try:
            SyncSettings.model_validate(data.get("sync", {}))
        except ValidationError as exc:
            raise HTTPException(422, str(exc)) from exc
        with tempfile.TemporaryDirectory() as tmp:
            candidate = Path(tmp) / "config.yaml"
            write_text(candidate, content)
            try:
                validate_config(load_config(candidate))
            except (TypeError, ValueError, AttributeError) as exc:
                raise HTTPException(422, str(exc)) from exc
        if content != previous:
            if path.exists():  # the version being replaced is kept, and only the latest one
                write_text(path.with_name(path.name + ".bak"), previous)  # as closed as the file, secrets included
            write_text(path, content)
        scheduler.reconfigure()
        bot.configure(**bot_settings())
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
             ask=answer, search=search, page=page, conflicts=list_conflicts, revision=wiki_revision,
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
            raise ValueError(f"{'.'.join(map(str, place))} is still {MASK} and has no earlier value to keep:"
                             " type the secret")
        swaps.append((node, kept[place]))
    return _rewritten(text, swaps)


app = create_app()
