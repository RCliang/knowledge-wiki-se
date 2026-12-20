"""CLI entry point: python -m kwiki <preprocess | build | query | lint>."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import tempfile
from dataclasses import replace
from uuid import uuid4
import sys
from pathlib import Path

from . import audit, browse, lint, preprocess, prompts, publication, query, search
from .storage import read_json, write_json
from .config import load_config
from .pipeline import Pipeline, PipelineAborted, default_client_factory
from .vision import Vision


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kwiki", description="Self-hosted knowledge wiki builder and Q&A.")
    p.add_argument("-c", "--config", help="Path to config.yaml (or set KW_CONFIG)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("preprocess", help="Convert raw documents to provenance-stamped .txt and pack batches.")
    sp.add_argument("--raw", help="Raw documents directory (default: cfg.raw)")

    sb = sub.add_parser("build", help="Run the 5-stage wiki build pipeline.")
    sb.add_argument("--full", action="store_true", help="Rebuild all documents in a versioned profile workspace")
    sb.add_argument("--resume", metavar="RUN_ID", help="Resume an interrupted run from checkpoint.json")
    sb.add_argument("--skip-batching", action="store_true", help="Reuse existing workspace/data_room/batches/")

    sq = sub.add_parser("query", help="Ask a read-only question against the wiki.")
    sq.add_argument("question", help="Question to ask")
    sq.add_argument("--json", action="store_true", help="Print full JSON result including token usage")

    sl = sub.add_parser("lint", help="Sweep stubs (optional) and run static wiki_lint checks.")
    sl.add_argument("--sweep-stubs", action="store_true", help="Delete MOVED TO stubs whose target exists")

    pf = sub.add_parser("profile", help="Preview and apply domain changes.")
    pfs = pf.add_subparsers(dest="profile_cmd", required=True)
    pp = pfs.add_parser("preview")
    pp.add_argument("--profile", choices=["general", "personal", "research", "engineering"])
    pp.add_argument("--version", type=int, default=1)
    pa = pfs.add_parser("apply")
    pa.add_argument("--preview-id", required=True)
    pa.add_argument("--archive-removed-types", action="store_true")

    ss = sub.add_parser("serve", help="Start the local Web UI & API server (single-command mode).")
    ss.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    ss.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080)")
    ss.add_argument("--demo", action="store_true", help="Launch with the built-in zero-GPU demo wiki")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = load_config(args.config, allow_invalid_profile=args.cmd in ("query", "lint", "serve"))
    service_resume = (args.cmd == "build" and args.resume and
                      (cfg.runs_dir / args.resume / "job.json").is_file())
    if cfg.profile or publication.active_state(cfg.wiki_dir) or args.cmd == "profile" or service_resume:
        cfg = replace(cfg, prompts_dir=cfg.prompts_dir or cfg.workspace / "prompts")

    if args.cmd == "profile":
        from filelock import FileLock, Timeout
        from . import setup
        from .profiles import ProfileSpec, load_profile
        from .builds import Builds

        cfg.workspace.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(cfg.workspace / ".kwiki-server.lock"), timeout=0):
                if args.profile_cmd == "preview":
                    selected = load_profile(args.profile, args.version) if args.profile else (
                        cfg.profile_spec or publication.published_config(cfg).profile_spec or load_profile("general"))
                    draft = setup.create_draft(cfg, selected.id, selected.version)
                    if selected.payload() != draft["profile"]:
                        draft = setup.update_draft(cfg, draft, selected.payload())
                    preview = setup.preview_draft(cfg, draft)
                    setup.save_draft(cfg, {**draft, "preview": preview})
                    print(json.dumps(preview, ensure_ascii=False, indent=2))
                    return 0 if not preview["blockers"] else 2
                draft = setup.latest_draft(cfg)
                if draft is None or draft.get("preview", {}).get("preview_id") != args.preview_id:
                    raise ValueError("no matching preview; run profile preview first")
                preview = setup.preview_draft(cfg, draft)
                if preview["preview_id"] != args.preview_id or preview["blockers"]:
                    raise ValueError("profile preview is stale or blocked; run profile preview again")
                if preview["removed_types"] and not args.archive_removed_types:
                    raise ValueError("confirm archiving old types with --archive-removed-types")
                spec = ProfileSpec.model_validate(draft["profile"])
                async def apply_profile():
                    builds = Builds()
                    mode = "full" if preview["mode"] == "full" else "incremental"
                    run_id, approval = setup.prepare_application(cfg, draft, preview, args.preview_id)
                    run = await builds.start(cfg, mode, profile=spec, label=f"profile: {spec.id}",
                                             approval=approval, requested_run_id=run_id)
                    await builds.active
                    folder = cfg.runs_dir / run["run_id"]
                    return read_json(folder / "job.json"), read_json(folder / "report.json", {})
                job, report = asyncio.run(apply_profile())
                print(json.dumps(report if job["status"] == "completed" else job, ensure_ascii=False, indent=2))
                return 0 if job["status"] == "completed" else 2
        except (ValueError, Timeout) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

    if args.cmd == "preprocess":
        cfg = publication.published_config(cfg)
        def prepare():
            raw = Path(args.raw) if args.raw else cfg.raw
            vision = Vision.from_config(cfg, default_client_factory, cfg.prompts_dir or prompts.PROMPTS_DIR)
            docs = preprocess.preprocess_dir(raw, cfg.docs_dir, vision)
            batches = preprocess.batch_documents(docs, cfg.batch_chars)
            dirs = preprocess.materialize_batches(batches, cfg.batches_dir)
            print(f"Preprocessed {len(docs)} doc(s) -> {len(dirs)} batch(es) in {cfg.batches_dir}")
            for d, b in zip(dirs, batches):
                kb = sum(len(t) for _, t in b) / 1000
                names = ", ".join(n for n, _ in b[:3]) + ("..." if len(b) > 3 else "")
                print(f"  {d.name}: {len(b)} file(s), {kb:.1f} KB — {names}")
            return 0
        if cfg.profile or publication.active_state(cfg.wiki_dir):
            from filelock import FileLock, Timeout
            cfg.workspace.mkdir(parents=True, exist_ok=True)
            try:
                with FileLock(str(cfg.workspace / ".kwiki-server.lock"), timeout=0):
                    return prepare()
            except Timeout:
                print("workspace is in use; import documents in the running service", file=sys.stderr)
                return 2
        return prepare()

    if args.cmd == "build":
        if cfg.profile or publication.active_state(cfg.wiki_dir) or service_resume:
            if args.skip_batching:
                print("--skip-batching is unavailable for versioned profile builds", file=sys.stderr)
                return 2
            from filelock import FileLock, Timeout
            from .builds import Builds
            cfg.workspace.mkdir(parents=True, exist_ok=True)
            async def run_published():
                builds = Builds()
                run = await builds.start(cfg, "full" if args.full or not (cfg.wiki_dir / "_index.md").exists() else "incremental", resume=args.resume)
                await builds.active
                folder = cfg.runs_dir / run["run_id"]
                return read_json(folder / "job.json"), read_json(folder / "report.json", {})
            try:
                with FileLock(str(cfg.workspace / ".kwiki-server.lock"), timeout=0):
                    job, report = asyncio.run(run_published())
            except Timeout:
                print("workspace is in use; start the build in the running service", file=sys.stderr)
                return 2
            print(json.dumps(report if job["status"] == "completed" else job, ensure_ascii=False, indent=2))
            return 0 if job["status"] == "completed" else 2
        before = (read_json(cfg.runs_dir / args.resume / "audit-base.json") if args.resume
                  else audit.current(cfg) if any(cfg.wiki_dir.rglob("*.md")) else None)
        engine = Pipeline(cfg)
        run_id = args.resume
        if not run_id:
            run_id = uuid4().hex
            write_json(cfg.runs_dir / run_id / "audit-base.json", before)
        try:
            report = asyncio.run(
                engine.run(resume_run_id=args.resume, prepare_batches=not args.skip_batching, run_id=run_id)
            )
        except PipelineAborted as exc:
            print(f"ABORTED: {exc}", file=sys.stderr)
            return 2
        if report.get("organized") and not report.get("lint_blocking"):
            snap = audit.prepare(cfg, before, browse.revision(cfg.wiki_dir), cfg.wiki_dir, cfg.docs_dir.parent)
            report.update(audit.report_for(snap))
            write_json(cfg.runs_dir / run_id / "report.json", report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report.get("lint_blocking") else 0

    if args.cmd == "query":
        with tempfile.TemporaryDirectory() as tmp:
            if cfg.profile or publication.active_state(cfg.wiki_dir):
                pinned, revision = publication.pin_wiki(cfg, Path(tmp))
                view = audit.pin_view(cfg, pinned.wiki_dir, pages=lint.load_wiki(pinned.wiki_dir),
                                      revision="git:" + revision if revision else None)
                pages, version = view.pages, view.version
            else:
                pinned = replace(cfg, workspace=Path(tmp))
                pages, version = audit.pin(cfg, pinned.wiki_dir)
            leads = search.Retrieval().hits(version, pages, args.question) if cfg.qa_retrieve else None
            res = asyncio.run(query.ask(args.question, pinned, leads=leads))
        if args.json:
            print(json.dumps({
                "status": res.status,
                "answer": res.text,
                "steps": res.steps,
                "error": res.error,
                "leads": None if leads is None else [
                    {"path": hit.path, "line": hit.number, "score": round(hit.score, 2)} for hit in leads],
                "usage": res.usage.__dict__,
            }, ensure_ascii=False, indent=2))
        else:
            print(res.text if res.status != "failed" else f"ERROR: {res.error}")
        return 0 if res.status != "failed" else 1

    if args.cmd == "lint":
        cfg = publication.published_config(cfg)
        if args.sweep_stubs and cfg.profile_spec:
            print("profile wiki changes require a published build; run build to clean stubs", file=sys.stderr)
            return 2
        if args.sweep_stubs:
            removed, left = lint.sweep_stubs(cfg.wiki_dir)
            print(f"Stubs removed: {len(removed)}, left: {len(left)}")
        allowed = frozenset(cfg.entity_type_names) if cfg.strict_entity_types else None
        findings = lint.wiki_lint(lint.load_wiki(cfg.wiki_dir), allowed_entity_types=allowed)
        print(lint.lint_summary(findings))
        return 1 if lint.blocking_findings(findings) else 0

    if args.cmd == "serve":
        import uvicorn
        from .server import create_app

        cfg_path = args.config
        if args.demo:
            cfg_path = str(Path(__file__).resolve().parent.parent / "examples" / "demo_config.yaml")
        app = create_app(config_path=cfg_path)
        print(f"kwiki Web UI & API running at http://{args.host}:{args.port} (demo={args.demo})")
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
