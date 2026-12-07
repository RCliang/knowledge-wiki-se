"""One writer per service. Every build keeps its inputs and checkpoint together."""
import asyncio
import json
import shutil
import threading
import uuid
from dataclasses import dataclass, fields
from pathlib import Path

from . import worktree
from .config import Config
from .incremental import IncrementalPipeline, doc_changes
from .pipeline import Pipeline, default_client_factory
from .storage import read_json, write_json


@dataclass(frozen=True)
class BuildConfig(Config):
    live_runs: Path = Path("workspace/runs")

    @property
    def runs_dir(self):
        return self.live_runs


class Builds:
    def __init__(self, client_factory=default_client_factory):
        self.client_factory = client_factory
        self.view_lock = threading.RLock()
        self.writer = asyncio.Lock()
        self.active = None

    async def start(self, cfg, mode, *, resume=None, label=None):
        if self.writer.locked():
            raise ValueError("another write operation is running")
        await self.writer.acquire()
        return self.start_locked(cfg, mode, resume=resume, label=label)

    def start_locked(self, cfg, mode, *, resume=None, label=None):
        run_id = resume or uuid.uuid4().hex
        folder = cfg.runs_dir / run_id
        try:
            if resume:
                job = read_json(folder / "job.json")
                if not job or job["status"] == "completed":
                    raise ValueError("run has no resumable staging area")
            else:
                folder.mkdir(parents=True)
                job = {"run_id": run_id, "mode": mode, "label": label or "build", "status": "queued"}
            job.update(status="running", error=None)
            write_json(folder / "job.json", job)
        except BaseException:
            self.writer.release()
            raise

        async def worker():
            try:
                await asyncio.to_thread(asyncio.run, self.execute(cfg, folder, job))
            except Exception as exc:
                job.update(status="failed", error=str(exc))
            else:
                job.update(status="completed")
            finally:
                try:
                    write_json(folder / "job.json", job)
                finally:
                    self.writer.release()
        self.active = asyncio.create_task(worker(), name=run_id)
        return {"run_id": run_id}

    async def execute(self, cfg, folder, job):
        def event(payload):
            with (folder / "events.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(payload, ensure_ascii=False) + "\n")

        staged = BuildConfig(**{f.name: getattr(cfg, f.name) for f in fields(Config)
                                if f.name not in ("workspace", "git_snapshots", "abort_on_analyzer_failure")},
                             workspace=folder / "stage", live_runs=cfg.runs_dir,
                             git_snapshots=False, abort_on_analyzer_failure=True)
        wiki, run_id = cfg.wiki_dir, job["run_id"]
        with self.view_lock:
            head = worktree.initialize(wiki)
        # A crash between the fast-forward and the terminal status write is recoverable.
        if worktree.corpus_id(wiki) == run_id:
            job["commit"] = head
            if (staged.wiki_dir / ".git").exists():
                worktree.git(wiki, "worktree", "remove", str(staged.wiki_dir.resolve()))
            return
        if job.get("base", head) != head:
            raise ValueError("staging is based on an older wiki commit; start a new build")
        previous_id = worktree.corpus_id(wiki, head)
        previous = cfg.runs_dir / previous_id / "stage/data_room/docs" if previous_id else None
        if previous and not previous.is_dir():
            raise ValueError("published corpus snapshot is missing")
        if not job.get("prepared"):
            changes = doc_changes(cfg.docs_dir, previous)
            if job["mode"] == "incremental" and not any(changes.values()):
                # Avoid creating a worktree and copying the corpus on every quiet poll.
                if previous is None or read_json(previous.parent / "manifest.json", {}) == read_json(cfg.docs_dir.parent / "manifest.json", {}):
                    job["changes"] = changes
                    write_json(folder / "report.json", {"run_id": run_id, "changes": changes, "skipped": True})
                    return
            job["base"] = head
            write_json(folder / "job.json", job)
            if not (staged.wiki_dir / ".git").exists():
                worktree.checkout(wiki, staged.wiki_dir, head)
            staged.docs_dir.mkdir(parents=True, exist_ok=True)
            for path in staged.docs_dir.glob("*.txt"):
                path.unlink()
            for path in cfg.docs_dir.glob("*.txt"):
                shutil.copyfile(path, staged.docs_dir / path.name)
            write_json(staged.docs_dir.parent / "manifest.json", read_json(cfg.docs_dir.parent / "manifest.json", {}))
            job["changes"] = changes
            if previous is None and job["mode"] == "incremental" and changes["added"]:
                job["mode"] = "full"
            if job["mode"] == "full":
                for path in staged.wiki_dir.rglob("*.md"):
                    path.unlink()
            job["prepared"] = True
            write_json(folder / "job.json", job)

        changes = job["changes"]
        opts = dict(client_factory=self.client_factory, on_event=event)
        if job["mode"] == "full":
            engine = Pipeline(staged, **opts)
        else:
            engine = IncrementalPipeline(staged, previous=previous, changes=changes,
                                         global_organize=job["mode"] == "organize", **opts)
        checkpoint = folder / "checkpoint.json"
        ckpt = read_json(checkpoint)
        if ckpt and (ckpt.get("organized", {}) or {}).get("status") == "failed":
            ckpt["organized"] = None
            write_json(checkpoint, ckpt)
        if ckpt and read_json(folder / "report.json", {}).get("lint_blocking"):
            ckpt["organized"] = None
            write_json(checkpoint, ckpt)
        try:
            if job["mode"] == "incremental" and not any(changes.values()):
                report = {"run_id": run_id, "changes": changes, "metadata_only": True}
                write_json(folder / "report.json", report)
            else:
                report = await engine.run(resume_run_id=run_id if ckpt else None, run_id=run_id)
                if report["lint_blocking"] or not report["organized"]:
                    raise ValueError("publication blocked; see report.json for lint or organizer failures")
        finally:
            if self.client_factory is default_client_factory:
                for client in engine._clients.values():
                    await client.close()
        counts = f"+{len(changes['added'])} ~{len(changes['modified'])} -{len(changes['deleted'])}"
        worktree.git(staged.wiki_dir, "add", "-A")
        worktree.git(staged.wiki_dir, "commit", "--allow-empty", "-m", f"{job['label']}: {job['mode']} ({counts})",
                     "-m", f"Kwiki-Run: {run_id}")
        commit = worktree.git(staged.wiki_dir, "rev-parse", "HEAD")
        with self.view_lock:
            worktree.publish(wiki, head, commit)
        job["commit"] = commit
        event({"type": "published", "commit": commit})
        worktree.git(wiki, "worktree", "remove", str(staged.wiki_dir.resolve()))
