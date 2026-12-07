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
from fastapi import Body, FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from filelock import FileLock
from pydantic import BaseModel, Field

from . import browse, lint, preprocess, prompts, query, worktree
from .builds import Builds
from .config import load_config
from .pipeline import default_client_factory
from .storage import read_json, write_text
from .sync.base import recover, synchronize
from .sync.feishu import FeishuConnector
from .sync.scheduler import Scheduler
from .sync.settings import SyncSettings, credential
from .tools import Mount, Sandbox


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=50000)


class Build(BaseModel):
    mode: Literal["full", "incremental"] = "full"


class Revision(BaseModel):
    sha: str


class Prompt(BaseModel):
    content: str


def frame(event, seq=None):
    prefix = f"id: {seq}\n" if seq is not None else ""
    return prefix + f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def stream(iterator):
    return StreamingResponse(iterator, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def create_app(config_path=None, client_factory=default_client_factory, connector_factory=FeishuConnector):
    path = Path(config_path or os.environ.get("KW_CONFIG") or "config.yaml")

    def raw_config():
        return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.exists() else {}

    def config():
        cfg = load_config(path)
        return replace(cfg, prompts_dir=cfg.prompts_dir or cfg.workspace / "prompts")

    def settings():
        return SyncSettings.model_validate(config().sync)

    builds = Builds(client_factory)

    async def sync(dry_run=False):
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
            if not dry_run:
                handed_off = True
                result.update(builds.start_locked(cfg, "incremental", label="sync: feishu"))
            return result
        finally:
            if not handed_off:
                builds.writer.release()

    async def scheduled(mode):
        if mode == "organize":
            await builds.start(config(), mode)
        else:
            await sync()

    scheduler = Scheduler(settings, scheduled)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        cfg = config()
        cfg.workspace.mkdir(parents=True, exist_ok=True)
        with FileLock(str(cfg.workspace / ".kwiki-server.lock"), timeout=0):
            recover(cfg.docs_dir.parent)
            settings()
            task = asyncio.create_task(scheduler.run())
            try:
                yield
            finally:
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

    def published_room(cfg):
        if (cfg.wiki_dir / ".git").exists():
            try:
                rid = worktree.corpus_id(cfg.wiki_dir)
            except ValueError:  # repository with no commits yet
                rid = None
            if rid:
                return cfg.runs_dir / rid / "stage/data_room"
        return cfg.docs_dir.parent

    @api.get("/api/wiki/tree")
    def tree():
        with builds.view_lock:
            return browse.tree(lint.load_wiki(config().wiki_dir))

    @api.get("/api/wiki/conflicts")
    def list_conflicts():
        cfg = config()
        with builds.view_lock:
            files = lint.load_wiki(cfg.wiki_dir)
            room = published_room(cfg)
            rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
            return browse.conflicts(files, read_json(room / "manifest.json", {}), rid)

    @api.get("/api/wiki/page/{path:path}")
    def page(path: str):
        cfg = config()
        with builds.view_lock:
            files = lint.load_wiki(cfg.wiki_dir)
            if path not in files:
                raise HTTPException(404, "page not found")
            room = published_room(cfg)
            rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
            return browse.page(files, path, read_json(room / "manifest.json", {}), rid)

    @api.get("/api/wiki/graph")
    def graph(entity_type: str | None = None, center: str | None = None, hops: int = Query(1, ge=0, le=10)):
        with builds.view_lock:
            return browse.graph(lint.load_wiki(config().wiki_dir), center, hops, entity_type)

    @api.get("/api/wiki/search")
    def search(q: str = Query(min_length=1)):
        with builds.view_lock:
            wiki = config().wiki_dir
            if not wiki.is_dir():
                return {"pages": [], "matches": []}
            result = Sandbox.of(Mount("wiki", wiki)).grep_search(q, "wiki")
            hits = result.splitlines() if result.startswith("wiki/") else []
            pages = {line[5:].split(":", 1)[0] for line in hits if line.startswith("wiki/")}
            pages.update(p for p in lint.load_wiki(wiki) if q.casefold() in p.casefold())
            return {"pages": sorted(pages), "matches": hits}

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
            return {"sha": worktree.rollback(config().wiki_dir, body.sha)}

    @api.post("/api/query")
    async def ask(body: Question):
        cfg = config()
        if not cfg.wiki_dir.is_dir():
            raise HTTPException(404, "wiki has not been built")

        async def events():
            queue = asyncio.Queue()
            with tempfile.TemporaryDirectory() as tmp:
                snapshot = replace(cfg, workspace=Path(tmp))
                def pin():
                    with builds.view_lock:
                        snapshot.wiki_dir.mkdir()
                        for name, value in lint.load_wiki(cfg.wiki_dir).items():
                            write_text(snapshot.wiki_dir / name, value)
                        room = published_room(cfg)
                        rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
                        return read_json(room / "manifest.json", {}), rid
                refs, rid = await asyncio.to_thread(pin)
                async def run():
                    def emit(event):
                        if event["type"] == "answer":
                            event["sources"] = browse.sources(event["text"], refs, rid)
                            event["outlinks"] = browse.links(event["text"])
                        queue.put_nowait(event)
                    try:
                        await query.ask(body.question, snapshot, client_factory=client_factory, on_event=emit)
                    except Exception as exc:
                        emit({"type": "error", "error": str(exc)})
                    finally:
                        queue.put_nowait(None)
                task = asyncio.create_task(run())
                try:
                    while (event := await queue.get()) is not None:
                        yield frame(event)
                finally:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
        return stream(events())

    @api.get("/api/docs")
    def docs():
        cfg = config()
        records = {m["doc_slug"]: m for m in manifest(cfg).values()}
        for f in cfg.docs_dir.glob("*.txt"):
            records.setdefault(f.stem, {"doc_slug": f.stem, "provider": "local", "status": "active",
                                        "updated_at": f.stat().st_mtime})
        return [records[k] for k in sorted(records)]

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
            slug = preprocess.doc_slug(Path(name).stem + ".txt")
            if any(v["doc_slug"] == slug for v in manifest(cfg).values()):
                raise HTTPException(409, "slug belongs to a synced document")
            target = cfg.raw / name
            dest = cfg.docs_dir / (slug + ".txt")
            for f in cfg.raw.rglob("*"):
                if f.is_file() and f != target and preprocess.doc_slug(f.stem + ".txt") == slug:
                    raise HTTPException(409, "another source has the same slug")
            if dest.exists() and not target.exists():
                raise HTTPException(409, "slug already exists")
            cfg.raw.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=cfg.workspace) as tmp:
                source = Path(tmp) / name
                with source.open("wb") as out:
                    await asyncio.to_thread(shutil.copyfileobj, file.file, out)
                try:
                    text = (await asyncio.to_thread(preprocess.normalize_any, source)).strip()
                except Exception as exc:
                    raise HTTPException(422, f"conversion failed: {exc}") from exc
                if not text.startswith("[SOURCE:"):
                    text = preprocess.provenance_header(source) + "\n\n" + text
                shutil.copyfile(source, target)
                write_text(dest, text + "\n")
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
    async def sync_feishu(dry_run: bool = False):
        return await sync(dry_run)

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
    def runs():
        return [info(p) for p in sorted(config().runs_dir.glob("*"), reverse=True) if p.is_dir()]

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
        return {"name": name, "content": prompts.load(name, directory), "builtin": prompts.load(name),
                "overridden": (directory / (name+".md")).exists()}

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
        return mask_secrets(raw_config())

    @api.put("/api/config")
    async def save_config(body: dict = Body(...)):
        if builds.writer.locked():
            raise HTTPException(409, "another write operation is running")
        old = raw_config()
        body = restore_secrets(body, old)
        for key in ("workspace", "raw_dir", "prompts_dir"):
            if body.get(key) != old.get(key):
                raise HTTPException(422, f"set {key} in the startup configuration")
        SyncSettings.model_validate(body.get("sync", {}))
        content = yaml.safe_dump(body, allow_unicode=True, sort_keys=False)
        with tempfile.TemporaryDirectory() as tmp:
            candidate = Path(tmp) / "config.yaml"
            write_text(candidate, content)
            try:
                validate_config(load_config(candidate))
            except (TypeError, ValueError, AttributeError) as exc:
                raise HTTPException(422, str(exc)) from exc
        write_text(path, content)
        scheduler.reconfigure()
        return mask_secrets(body)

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
    if min(cfg.batch_chars, cfg.batch_tokens, cfg.max_concurrency, cfg.limits.max_steps) <= 0 or cfg.retries < 0:
        raise ValueError("batch size, concurrency and step limits must be positive")


SECRET_FIELDS = {"api_key", "app_secret", "verification_token"}
MASK = "********"


def mask_secrets(data):
    if not isinstance(data, dict):
        return data
    return {k: MASK if k in SECRET_FIELDS and v else mask_secrets(v) for k, v in data.items()}


def restore_secrets(data, original):
    if not isinstance(data, dict):
        return data
    return {k: original.get(k, "") if k in SECRET_FIELDS and v == MASK else
            restore_secrets(v, (original or {}).get(k, {})) for k, v in data.items()}


app = create_app()
