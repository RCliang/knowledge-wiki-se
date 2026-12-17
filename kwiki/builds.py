"""One writer per service. Every build keeps its inputs and checkpoint together."""
import asyncio
import json
import logging
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from pathlib import Path

from . import audit, worktree
from .config import Config
from .incremental import IncrementalPipeline, doc_changes
from .pipeline import Pipeline, default_client_factory
from .storage import read_json, write_json

log = logging.getLogger("kwiki.builds")


@dataclass(frozen=True)
class BuildConfig(Config):
    live_runs: Path = Path("workspace/runs")

    @property
    def runs_dir(self):
        return self.live_runs


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def drop_staging(wiki: Path, folder: Path) -> None:
    """Remove a run's staging area together with its git worktree, if it still has one."""
    stage, checkout = folder / "stage", folder / "stage" / "wiki"
    linked = (checkout / ".git").exists() and (wiki / ".git").exists()
    if linked:
        try:
            worktree.git(wiki, "worktree", "remove", "--force", str(checkout.resolve()))
        except ValueError as exc:  # already gone, or the wiki repository was replaced
            log.warning("could not remove the worktree of run %s: %s", folder.name, exc)
    shutil.rmtree(stage, ignore_errors=True)
    if linked:
        try:
            worktree.git(wiki, "worktree", "prune")
        except ValueError:
            pass


def recency(folder: Path, job: dict) -> float:
    """When the run last started. Runs recorded before job.json carried timestamps go by file time."""
    for key in ("started_at", "created_at"):
        if job.get(key):
            return datetime.fromisoformat(job[key]).timestamp()
    try:
        return (folder / "job.json").stat().st_mtime
    except OSError:
        return 0.0


class Builds:
    def __init__(self, client_factory=default_client_factory, *, on_published=None, on_failed=None):
        self.client_factory = client_factory
        self._on_published = on_published  # (cfg, job, before, snap, history, commit) after the switch
        self._on_failed = on_failed        # (cfg, job) when a run ends failed and unpublished
        self.view_lock = threading.RLock()
        self.writer = asyncio.Lock()
        self.active = None
        self.run_id = None  # the run self.active serves
        self._stop = None  # (event loop, task) of the build thread, once it is running
        self._cancel_requested = False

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
                if job.get("pruned"):
                    raise ValueError("run's staging area was cleaned up by runs_retention; start a new build")
            else:
                folder.mkdir(parents=True)
                job = {"run_id": run_id, "mode": mode, "label": label or "build", "status": "queued",
                       "created_at": _now()}
            # a resumed run keeps its run id; each attempt of it takes the next number, kept
            # with the run — a failure is told per attempt, and never twice for one
            job.update(status="running", error=None, started_at=_now(),
                       attempt=(job.get("attempt") or 0) + 1)
            write_json(folder / "job.json", job)
        except BaseException:
            self.writer.release()
            raise
        self.run_id, self._stop, self._cancel_requested = run_id, None, False

        async def worker():
            try:
                await asyncio.to_thread(asyncio.run, self._interruptible(cfg, folder, job))
            except asyncio.CancelledError:
                job.update(status="cancelled" if self._cancel_requested else "interrupted")
            except Exception as exc:
                job.update(status="failed", error=str(exc))
                if self._on_failed is not None:
                    try:  # a telling that would not be made never changes what the build was
                        self._on_failed(cfg, job)
                    except Exception as telling:
                        with (folder / "events.jsonl").open("a", encoding="utf-8") as stream:
                            stream.write(json.dumps({"t": time.time(), "type": "notify_failed",
                                                     "error": str(telling)}) + "\n")
            else:
                job.update(status="completed")
                await asyncio.to_thread(self._tidy, cfg, folder)
            finally:
                job["finished_at"] = _now()
                try:
                    write_json(folder / "job.json", job)
                    if job["status"] == "cancelled":
                        with (folder / "events.jsonl").open("a", encoding="utf-8") as stream:
                            stream.write(json.dumps({"t": time.time(), "type": "cancelled",
                                                     "run_id": run_id}) + "\n")
                finally:
                    self.writer.release()
        self.active = asyncio.create_task(worker(), name=run_id)
        return {"run_id": run_id}

    def cancel(self, run_id):
        """Stop the active build at its next await. It keeps its staging area and stays resumable."""
        if run_id != self.run_id or self.active is None or self.active.done():
            raise ValueError("run is not active")
        self._cancel_requested = True
        if self._stop is not None:
            loop, task = self._stop
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:  # the build thread finished in the meantime
                pass

    async def _interruptible(self, cfg, folder, job):
        """Runs on the build thread's event loop. Publishing that loop and its task lets cancel() reach the
        build from the server thread. The cancellation lands at the build's next await, so no file is left
        half written, and the checkpoint says which task to redo on resume."""
        self._stop = (asyncio.get_running_loop(), asyncio.current_task())
        if self._cancel_requested:  # cancelled before the thread got going
            raise asyncio.CancelledError
        return await self.execute(cfg, folder, job)

    def _tidy(self, cfg, folder: Path) -> None:
        """After a successful run: drop what it no longer needs and apply the retention to older runs.
        Housekeeping must never turn a published build into a failed one."""
        self._drop_working_files(folder)
        try:
            self.prune(cfg)
        except Exception:
            log.exception("could not prune old runs")

    @staticmethod
    def _drop_working_files(folder: Path) -> None:
        """A finished run cannot be resumed, so its batches, drafts and diffs are only disk space. The
        corpus snapshot stays: the next incremental build diffs against it."""
        try:
            staged = BuildConfig(workspace=folder / "stage")
            for path in (staged.batches_dir, staged.drafts_dir, staged.workspace / "changes"):
                shutil.rmtree(path, ignore_errors=True)
            (staged.workspace / "affected.json").unlink(missing_ok=True)
        except Exception:
            log.exception("could not drop the working files of run %s", folder.name)

    def discard(self, cfg, folder):
        """Delete a run that is neither active nor published, staging area included."""
        drop_staging(cfg.wiki_dir, folder)
        shutil.rmtree(folder, ignore_errors=True)

    def prune(self, cfg):
        """Free what old runs no longer need. The runs_retention most recent runs keep everything a resume
        or a review might use; older ones keep only their small JSON records. The published run's corpus
        snapshot is what the next incremental build diffs against, so it is never touched, nor is the
        active run. Runs that never held more than their records do not count against the retention."""
        keep, wiki, protected = cfg.runs_retention, cfg.wiki_dir, set()
        if self.active is not None and not self.active.done() and self.run_id:
            protected.add(self.run_id)
        if (wiki / ".git").exists():
            try:
                published = worktree.corpus_id(wiki)
            except ValueError:  # repository without commits
                published = None
            if published:
                protected.add(published)
        kept = [p for p in cfg.runs_dir.glob("*") if p.is_dir() and _is_heavy(p)]
        recent = sorted(kept, key=lambda p: recency(p, read_json(p / "job.json", {})), reverse=True)[:keep]
        for folder in kept:
            if folder in recent or folder.name in protected:
                continue
            drop_staging(wiki, folder)
            shutil.rmtree(folder / "transcripts", ignore_errors=True)
            (folder / "events.jsonl").unlink(missing_ok=True)
            job = read_json(folder / "job.json")
            if job is not None and not job.get("pruned"):
                write_json(folder / "job.json", {**job, "pruned": True})

    async def execute(self, cfg, folder, job):
        def event(payload):
            # `t` is when it happened, so that a run read back later still tells how long things took.
            with (folder / "events.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"t": time.time(), **payload}, ensure_ascii=False) + "\n")

        staged = BuildConfig(**{f.name: getattr(cfg, f.name) for f in fields(Config)
                                if f.name not in ("workspace", "git_snapshots", "abort_on_analyzer_failure")},
                             workspace=folder / "stage", live_runs=cfg.runs_dir,
                             git_snapshots=False, abort_on_analyzer_failure=True)
        wiki, run_id = cfg.wiki_dir, job["run_id"]
        with self.view_lock:
            head = audit.initialize(cfg)
        # A crash between the fast-forward and the terminal status write is recoverable.
        if worktree.corpus_id(wiki) == run_id:
            job["commit"] = head
            snap = audit.current(cfg)
            report = read_json(folder / "report.json", {})
            write_json(folder / "report.json", {**report, **audit.report_for(snap)})
            if (staged.wiki_dir / ".git").exists():
                worktree.git(wiki, "worktree", "remove", str(staged.wiki_dir.resolve()))
            return
        previous_id = worktree.corpus_id(wiki, head)
        snapshot = cfg.runs_dir / previous_id / "stage/data_room/docs" if previous_id else None
        previous = snapshot if snapshot is not None and snapshot.is_dir() else None
        if snapshot is not None and previous is None and job["mode"] != "full":
            # Full rebuilds are started by hand, so this only reports; it never turns into one.
            raise ValueError(
                f"the corpus snapshot of the published version (run {previous_id}) is missing, so there is "
                "nothing to diff the corpus against; start a full build by hand")
        if job.get("base", head) != head:
            raise ValueError("staging is based on an older wiki commit; start a new build")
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
                # the guide is the maintainers' own: saved before the clearing, for the index to
                # take back when it is rebuilt over the pages that come
                from . import index as the_index
                guide = the_index.guide_of(staged.wiki_dir)
                if guide:
                    (staged.workspace / "index_guide.txt").write_text(guide, encoding="utf-8", newline="\n")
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
        # Index the candidate by immutable commit before publishing. Readers follow HEAD only.
        before = audit.current(cfg) if previous_id or any(wiki.rglob("*.md")) else None
        snap = audit.prepare(cfg, before, "git:" + commit, staged.wiki_dir, staged.docs_dir.parent, run_id)
        with self.view_lock:
            worktree.publish(wiki, head, commit)
            # the decision history as it stands at the switch: fixed here, read after, so the
            # telling of what changed is made against what the switch itself saw
            history = audit.events(cfg) if self._on_published is not None else None
        job["commit"] = commit
        write_json(folder / "report.json", {**report, **audit.report_for(snap)})
        event({"type": "published", "commit": commit})
        if self._on_published is not None:
            try:  # a telling that would not be made never breaks a publication
                self._on_published(cfg, job, before, snap, history, commit)
            except Exception as telling:
                with (folder / "events.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({"t": time.time(), "type": "notify_failed",
                                             "error": str(telling)}) + "\n")
        worktree.git(wiki, "worktree", "remove", str(staged.wiki_dir.resolve()))


def _is_heavy(folder: Path) -> bool:
    """Whether the run still holds more than its JSON records."""
    return any((folder / name).exists() for name in ("stage", "transcripts", "events.jsonl"))
