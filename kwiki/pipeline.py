"""Deterministic asyncio pipeline (replaces the Managed Agents Lead Agent + Dynamic Workflow).

Five stages in strict order:
  1. extract   — concurrent (Semaphore), per-batch CoW overlay -> deterministic union merge
  2. resolve   — single agent, works up to resolve_limit open questions directly on wiki/
  3. analyze   — concurrent (Semaphore), per-batch CoW overlay -> deterministic union merge
  4. organize  — single agent, dedupes / renames / stubs / updates _index.md & SKILL.md
  5. finalize  — sweep_stubs() + wiki_lint() + final git commit

Failure policy (inherited from upstream lead_system.md, enforced in code):
  * extractor failure: retry `cfg.retries` times; if still failed, record checkpoint & ABORT build.
  * resolver failure: no retry; record & continue.
  * analyzer failure: retry `cfg.retries` times; record & continue (or abort if configured).
  * organizer: runs only if >= 1 analyzer succeeded; no retry; record on failure.
  A task the step limit cut off counts as a failure. A guard ending an idle spin does not (the work is
  usually done by then), but it is reported as `stopped_early` so nobody mistakes it for a clean finish.

Checkpoint state is persisted to `runs/<run_id>/checkpoint.json` after every task so `--resume`
can skip completed batches and stages.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import gitops, index, lint, merge, preprocess, prompts
from .config import Config, ModelConfig
from .metrics import Metrics, TaskRecord
from .runner import AgentResult, AgentRunner, EventHook, emit
from .tools import Mount, Sandbox
from .storage import write_json

log = logging.getLogger("kwiki.pipeline")

WRITER_TOOLS = ["list_dir", "read_file", "write_file", "patch_file", "grep_search"]


def default_client_factory(model: ModelConfig) -> Any:
    """Create an AsyncOpenAI client for a self-hosted OpenAI-compatible server."""
    from openai import AsyncOpenAI

    return AsyncOpenAI(base_url=model.base_url, api_key=model.api_key, timeout=model.timeout_s)


@dataclass
class Failure:
    stage: str
    task: str
    reason: str


@dataclass
class Checkpoint:
    run_id: str
    batches: list[str] = field(default_factory=list)
    extracted: dict[str, dict] = field(default_factory=dict)  # batch -> result summary
    extract_merged: bool = False
    resolved: dict | None = None
    analyzed: dict[str, dict] = field(default_factory=dict)
    analyze_merged: bool = False
    multi_writer_files: list[str] = field(default_factory=list)
    organized: dict | None = None
    finalized: bool = False
    failures: list[dict] = field(default_factory=list)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, asdict(self))

    @classmethod
    def load(cls, path: Path) -> "Checkpoint":
        return cls(**json.loads(path.read_text(encoding="utf-8")))


class PipelineAborted(RuntimeError):
    """Raised when a critical stage (such as extraction) cannot complete after retries."""


def _incomplete(stage: str, res: AgentResult, max_steps: int) -> str | None:
    """Why an attempt does not count, or None when it does.

    A task the step limit cut off is as unusable as a crash. A guard's early wrap-up is no guarantee
    either: an extractor that wrote nothing leaves its batch's documents out of the wiki, which then
    answers as if they had said nothing.
    """
    if res.status == "failed":
        return res.error or "unknown error"
    if res.stop_reason == "budget":
        return (f"hit the step limit ({max_steps} tool calls) and was cut off; "
                "raise limits.max_steps or lower batch_tokens")
    if stage == "extract" and not res.written:
        return "wrote no wiki files"
    return None


class Pipeline:
    def __init__(
        self,
        cfg: Config,
        client_factory: Callable[[ModelConfig], Any] = default_client_factory,
        prompts_dir: Path | None = None,
        on_event: EventHook | None = None,
    ):
        self.cfg = cfg
        self.on_event = on_event
        self.client_factory = client_factory
        self.prompts_dir = prompts_dir if isinstance(prompts_dir, prompts.PromptSet) else prompts.resolve_prompts(cfg, prompts_dir)
        self._clients: dict[tuple[str, str], Any] = {}

    @property
    def _allowed_entity_types(self) -> frozenset[str] | None:
        return frozenset(self.cfg.entity_type_names) if self.cfg.strict_entity_types else None

    def _entity_types_as_dict(self) -> dict[str, str]:
        """The types the index groups by, with their descriptions as the group headings say them."""
        return dict(self.cfg.entity_types)

    def _client_for(self, role: str):
        m = self.cfg.model_for(role)
        key = (m.base_url, m.api_key)
        if key not in self._clients:
            self._clients[key] = self.client_factory(m)
        return self._clients[key], m

    def _runner_for(self, role: str, run_dir: Path) -> AgentRunner:
        client, m = self._client_for(role)
        return AgentRunner(client, m, self.cfg.limits, transcript_dir=run_dir / "transcripts")

    def _lang_block(self) -> str:
        return prompts.load_optional(f"language_{self.cfg.language}", self.prompts_dir)

    def _seed_schema(self, force: bool = False) -> None:
        self.cfg.wiki_dir.mkdir(parents=True, exist_ok=True)
        schema_path = self.cfg.wiki_dir / "_schema.md"
        if force or not schema_path.exists():
            content = prompts.fill(
                prompts.load("wiki_schema", self.prompts_dir),
                entity_types=self.cfg.format_entity_types_enum(),
                entity_types_guide=self.cfg.format_entity_types_guide(),
            )
            schema_path.write_text(content, encoding="utf-8")

    def _snapshot(self, label: str) -> None:
        if self.cfg.git_snapshots:
            gitops.commit(self.cfg.wiki_dir, f"stage: {label}")

    # --- public entrypoint -----------------------------------------------------------------------

    async def run(self, resume_run_id: str | None = None, prepare_batches: bool = True, *,
                  run_id: str | None = None) -> dict:
        if self.cfg.concurrency_mode != "overlay":
            raise NotImplementedError(
                f"concurrency_mode={self.cfg.concurrency_mode!r} is reserved for Phase 2; use 'overlay'"
            )

        run_id = resume_run_id or run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        run_dir = self.cfg.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        ckpt_path = run_dir / "checkpoint.json"
        metrics = Metrics(run_dir / "metrics.json")

        if resume_run_id:
            if not ckpt_path.exists():
                raise FileNotFoundError(f"no checkpoint found for run {resume_run_id}: {ckpt_path}")
            ckpt = Checkpoint.load(ckpt_path)
            batch_dirs = [self.cfg.batches_dir / b for b in ckpt.batches]
        else:
            batch_dirs = self._prepare_batches() if prepare_batches else sorted(
                p for p in self.cfg.batches_dir.iterdir() if p.is_dir()
            )
            if not batch_dirs and not self._organize_without_batches:
                raise RuntimeError(f"no batches found under {self.cfg.batches_dir}; run preprocess first")
            ckpt = Checkpoint(run_id=run_id, batches=[d.name for d in batch_dirs])
            ckpt.save(ckpt_path)

        if self.cfg.git_snapshots:
            gitops.ensure_repo(self.cfg.wiki_dir)
        self._seed_schema(force=not bool(resume_run_id))
        self._snapshot(f"init ({run_id})")

        # Stage 1: Extract
        await emit(self.on_event, {"type": "stage_start", "stage": "extract"})
        await self._stage_extract(batch_dirs, ckpt, ckpt_path, run_dir, metrics)

        # Stage 2: Resolve
        await emit(self.on_event, {"type": "stage_start", "stage": "resolve"})
        await self._stage_resolve(ckpt, ckpt_path, run_dir, metrics)

        # Stage 3: Analyze
        await emit(self.on_event, {"type": "stage_start", "stage": "analyze"})
        await self._stage_analyze(batch_dirs, ckpt, ckpt_path, run_dir, metrics)

        # Stage 4: Organize (only if >= 1 analyzer succeeded)
        if ckpt.analyzed or self._organize_without_batches:
            await emit(self.on_event, {"type": "stage_start", "stage": "organize"})
            await self._stage_organize(ckpt, ckpt_path, run_dir, metrics)
        else:
            log.warning("skipping organize: no analyzer succeeded")

        # Stage 5: Finalize (sweep stubs + lint + commit)
        await emit(self.on_event, {"type": "stage_start", "stage": "finalize"})
        report = self._stage_finalize(ckpt, ckpt_path, run_dir)
        return report

    def _prepare_batches(self) -> list[Path]:
        doc_files = sorted(self.cfg.docs_dir.glob("*.txt"))
        if not doc_files:
            raise RuntimeError(f"no .txt documents found under {self.cfg.docs_dir}; run preprocess first")
        batches = preprocess.batch_documents(doc_files, self.cfg.batch_chars)
        return preprocess.materialize_batches(batches, self.cfg.batches_dir)

    _organize_without_batches = False

    def task_instructions(self, stage: str, task: str, sandbox: Sandbox) -> str:
        return task

    # --- Stage 1: Extract ------------------------------------------------------------------------

    async def _stage_extract(
        self, batch_dirs: list[Path], ckpt: Checkpoint, ckpt_path: Path, run_dir: Path, metrics: Metrics
    ) -> None:
        if ckpt.extract_merged:
            log.info("[extract] already merged, skipping")
            return

        system = prompts.fill(
            prompts.load("extractor_system", self.prompts_dir),
            domain_context=self.cfg.domain_context,
            workspace=prompts.workspace_block(writable=True, concurrent=True, tool_names=WRITER_TOOLS, prompts_dir=self.prompts_dir),
            extract_rules=prompts.load_optional("extract_rules", self.prompts_dir),
            language=self._lang_block(),
        )
        sem = asyncio.Semaphore(self.cfg.max_concurrency)
        draft_root = self.cfg.drafts_dir / ckpt.run_id / "extract"

        async def run_one(bdir: Path) -> tuple[str, AgentResult | None]:
            if bdir.name in ckpt.extracted:
                return bdir.name, None
            async with sem:
                overlay = draft_root / bdir.name
                res = await self._run_with_retry(
                    role="extract",
                    stage="extract",
                    task_name=bdir.name,
                    system=system,
                    task=(
                        f"请完整阅读 docs/ 根目录下的全部文件（批次 {bdir.name}），并严格按照 wiki/_schema.md 提取写入 wiki/。"
                        f"文件直接位于 docs/，不要访问 docs/{bdir.name}/。"
                        "尚不存在的 wiki 子目录视为空目录，用 write_file 创建一次即可，不要反复 list_dir 或覆盖同一文件。"
                    ),
                    make_sandbox=lambda: self._fresh_overlay_sandbox(bdir, overlay),
                    run_dir=run_dir,
                    metrics=metrics,
                    retries=self.cfg.retries,
                )
                return bdir.name, res

        results = await asyncio.gather(*(run_one(d) for d in batch_dirs))
        failed = []
        for bname, res in results:
            if res is None:
                continue
            reason = _incomplete("extract", res, self.cfg.limits.max_steps)
            if reason:
                failed.append((bname, reason))
                ckpt.failures.append(asdict(Failure("extract", bname, reason)))
            else:
                ckpt.extracted[bname] = {
                    "status": res.status,
                    "stop_reason": res.stop_reason,
                    "written": res.written,
                    "data": res.data or {},
                }
        ckpt.save(ckpt_path)

        if failed:
            detail = "; ".join(f"{b}: {why}" for b, why in failed)
            raise PipelineAborted(
                f"extraction failed for batch(es) {detail}. "
                f"Fix the issue and re-run with --resume {ckpt.run_id}."
            )

        overlays = [(d.name, draft_root / d.name) for d in batch_dirs]
        mrep = merge.merge_overlays(self.cfg.wiki_dir, overlays, stage="extract")
        mrep.save(run_dir / "merge_extract.json")
        ckpt.multi_writer_files = sorted(set(ckpt.multi_writer_files) | set(mrep.multi_writer))
        ckpt.extract_merged = True
        ckpt.save(ckpt_path)
        self._snapshot(f"extract ({len(batch_dirs)} batches)")

    # --- Stage 2: Resolve ------------------------------------------------------------------------

    async def _stage_resolve(
        self, ckpt: Checkpoint, ckpt_path: Path, run_dir: Path, metrics: Metrics
    ) -> None:
        if ckpt.resolved is not None:
            log.info("[resolve] already done, skipping")
            return

        gaps: list[str] = []
        for info in ckpt.extracted.values():
            for g in (info.get("data") or {}).get("top_gaps") or []:
                if isinstance(g, str) and g.strip():
                    gaps.append(f"- {g.strip()}")
        gaps_block = "\n".join(gaps[:30]) if gaps else "（提取阶段未显式上报，请直接查看 wiki/open_questions/）"

        system = prompts.fill(
            prompts.load("resolver_system", self.prompts_dir),
            domain_context=self.cfg.domain_context + ("\n" + prompts.rules_text(self.cfg.profile_spec) if self.cfg.profile_spec else ""),
            resolve_limit=self.cfg.resolve_limit,
            workspace=prompts.workspace_block(writable=True, concurrent=False, tool_names=WRITER_TOOLS, prompts_dir=self.prompts_dir),
            top_gaps=gaps_block,
            language=self._lang_block(),
        )
        sandbox = Sandbox.of(
            Mount("docs", self.cfg.docs_dir, writable=False),
            Mount(
                "wiki",
                self.cfg.wiki_dir,
                writable=True,
                validate_markdown=True,
                allowed_entity_types=self._allowed_entity_types,
            ),
        )
        res = await self._run_with_retry(
            role="resolve",
            stage="resolve",
            task_name="resolver",
            system=system,
            task=f"请处理 wiki/open_questions/ 中最多 {self.cfg.resolve_limit} 个最高价值的待澄清问题。",
            make_sandbox=lambda: sandbox,
            run_dir=run_dir,
            metrics=metrics,
            retries=0,
        )
        reason = _incomplete("resolve", res, self.cfg.limits.max_steps)
        if reason:
            ckpt.failures.append(asdict(Failure("resolve", "resolver", reason)))
            ckpt.resolved = {"status": "failed", "error": reason}
        else:
            ckpt.resolved = {"status": res.status, "stop_reason": res.stop_reason,
                             "written": res.written, "data": res.data or {}}
            self._snapshot("resolve")
        ckpt.save(ckpt_path)

    # --- Stage 3: Analyze ------------------------------------------------------------------------

    async def _stage_analyze(
        self, batch_dirs: list[Path], ckpt: Checkpoint, ckpt_path: Path, run_dir: Path, metrics: Metrics
    ) -> None:
        if ckpt.analyze_merged:
            log.info("[analyze] already merged, skipping")
            return

        system = prompts.fill(
            prompts.load("analyzer_system", self.prompts_dir),
            workspace=prompts.workspace_block(writable=True, concurrent=True, tool_names=WRITER_TOOLS, prompts_dir=self.prompts_dir),
            language=self._lang_block(),
            instructions=prompts.load_optional("steering", self.prompts_dir),
        )
        sem = asyncio.Semaphore(self.cfg.max_concurrency)
        draft_root = self.cfg.drafts_dir / ckpt.run_id / "analyze"

        async def run_one(bdir: Path) -> tuple[str, AgentResult | None]:
            if bdir.name in ckpt.analyzed:
                return bdir.name, None
            async with sem:
                overlay = draft_root / bdir.name
                res = await self._run_with_retry(
                    role="analyze",
                    stage="analyze",
                    task_name=bdir.name,
                    system=system,
                    task=(
                        f"请对照 docs/ 根目录下的全部原文（批次 {bdir.name}），核验、补全并标注 wiki/ 中的相关页面。"
                        f"不要访问 docs/{bdir.name}/，那里没有这个子目录。"
                    ),
                    make_sandbox=lambda: self._fresh_overlay_sandbox(bdir, overlay),
                    run_dir=run_dir,
                    metrics=metrics,
                    retries=self.cfg.retries,
                )
                return bdir.name, res

        results = await asyncio.gather(*(run_one(d) for d in batch_dirs))
        failed = []
        for bname, res in results:
            if res is None:
                continue
            reason = _incomplete("analyze", res, self.cfg.limits.max_steps)
            if reason:
                failed.append((bname, reason))
                ckpt.failures.append(asdict(Failure("analyze", bname, reason)))
            else:
                ckpt.analyzed[bname] = {
                    "status": res.status,
                    "stop_reason": res.stop_reason,
                    "written": res.written,
                    "data": res.data or {},
                }
        ckpt.save(ckpt_path)

        if failed and self.cfg.abort_on_analyzer_failure:
            detail = "; ".join(f"{b}: {why}" for b, why in failed)
            raise PipelineAborted(f"analysis failed for batch(es) {detail}")

        succeeded_overlays = [(d.name, draft_root / d.name) for d in batch_dirs if d.name in ckpt.analyzed]
        mrep = merge.merge_overlays(self.cfg.wiki_dir, succeeded_overlays, stage="analyze")
        mrep.save(run_dir / "merge_analyze.json")
        ckpt.multi_writer_files = sorted(set(ckpt.multi_writer_files) | set(mrep.multi_writer))
        ckpt.analyze_merged = True
        ckpt.save(ckpt_path)
        self._snapshot(f"analyze ({len(ckpt.analyzed)}/{len(batch_dirs)} batches)")

    # --- Stage 4: Organize -----------------------------------------------------------------------

    async def _stage_organize(
        self, ckpt: Checkpoint, ckpt_path: Path, run_dir: Path, metrics: Metrics
    ) -> None:
        if ckpt.organized is not None:
            log.info("[organize] already done, skipping")
            return

        mw_block = (
            "\n".join(f"- wiki/{p}" for p in ckpt.multi_writer_files)
            if ckpt.multi_writer_files
            else "（无）"
        )
        system = prompts.fill(
            prompts.load("organizer_system", self.prompts_dir),
            workspace=prompts.workspace_block(writable=True, concurrent=False, tool_names=WRITER_TOOLS, prompts_dir=self.prompts_dir),
            multi_writer_files=mw_block,
            language=self._lang_block(),
            instructions=prompts.load_optional("steering", self.prompts_dir),
        )
        sandbox = Sandbox.of(
            Mount("docs", self.cfg.docs_dir, writable=False),
            Mount(
                "wiki",
                self.cfg.wiki_dir,
                writable=True,
                validate_markdown=True,
                allowed_entity_types=self._allowed_entity_types,
            ),
        )
        res = await self._run_with_retry(
            role="organize",
            stage="organize",
            task_name="organizer",
            system=system,
            task=(
                f"已有 {len(ckpt.analyzed)}/{len(ckpt.batches)} 个 Analyzer 批次完成。"
                "请对 wiki/ 执行全局整理：合并去重、核查冲突并标注 CONFLICT、修复全库链接、"
                "对 escalations.md 排序，并完善 SKILL.md。"
            ),
            make_sandbox=lambda: sandbox,
            run_dir=run_dir,
            metrics=metrics,
            retries=0,
        )
        reason = _incomplete("organize", res, self.cfg.limits.max_steps)
        if reason:
            ckpt.failures.append(asdict(Failure("organize", "organizer", reason)))
            ckpt.organized = {"status": "failed", "error": reason}
        else:
            ckpt.organized = {"status": res.status, "stop_reason": res.stop_reason,
                              "written": res.written, "data": res.data or {}}
            self._snapshot("organize")
        ckpt.save(ckpt_path)

    # --- Stage 5: Finalize -----------------------------------------------------------------------

    def _stage_finalize(self, ckpt: Checkpoint, ckpt_path: Path, run_dir: Path) -> dict:
        # The plan's order: the redirects are taken and followed before any stub is swept, the
        # index is rebuilt over the pages that stand, and only then does the lint read the result.
        swept = lint.sweep_with_redirects(self.cfg.wiki_dir)
        removed, left = swept["removed"], swept["left"]
        guide = None
        saved = self.cfg.workspace / "index_guide.txt"
        if saved.exists():
            guide = saved.read_text(encoding="utf-8")  # the guide saved before a full build cleared
            if (self.cfg.wiki_dir / "_index.md").exists():
                guide = None  # an index stands: its own guide is the one to keep
        rebuilt = index.rebuild_index(self.cfg.wiki_dir, self._entity_types_as_dict(), guide=guide)
        findings = lint.wiki_lint(
            lint.load_wiki(self.cfg.wiki_dir),
            allowed_entity_types=self._allowed_entity_types,
        )
        blocking = lint.blocking_findings(findings)
        ckpt.finalized = True
        ckpt.save(ckpt_path)
        self._snapshot("finalize (sweep stubs + lint)")

        stopped = [{"stage": stage, "task": task}
                   for stage, done in (("extract", ckpt.extracted), ("analyze", ckpt.analyzed))
                   for task, info in done.items() if info.get("stop_reason") == "idle"]
        stopped += [{"stage": stage, "task": task} for stage, task, info in (
            ("resolve", "resolver", ckpt.resolved), ("organize", "organizer", ckpt.organized))
                    if info and info.get("stop_reason") == "idle"]
        report = {
            "run_id": ckpt.run_id,
            "batches_expected": len(ckpt.batches),
            "batches_extracted": len(ckpt.extracted),
            "batches_analyzed": len(ckpt.analyzed),
            "resolved": (ckpt.resolved or {}).get("data", {}).get("resolved") if ckpt.resolved else None,
            "organized": bool(ckpt.organized and ckpt.organized.get("status") != "failed"),
            "stubs_removed": len(removed),
            "stubs_left": left,
            "index": {"written": rebuilt["written"], "pages": rebuilt["pages"],
                      "migrated": rebuilt["migrated"], "leftover": rebuilt["leftover"]},
            "redirects": {"rewritten": swept["rewritten"], "ambiguous": swept["ambiguous"],
                          "unlinked": swept["unlinked"]},
            "lint_blocking": blocking,
            "lint_summary": lint.lint_summary(findings),
            "failures": ckpt.failures,
            "stopped_early": stopped,
        }
        write_json(run_dir / "report.json", report)
        return report

    # --- helpers ---------------------------------------------------------------------------------

    def _fresh_overlay_sandbox(self, batch_dir: Path, overlay: Path) -> Sandbox:
        if overlay.exists():
            shutil.rmtree(overlay)
        overlay.mkdir(parents=True, exist_ok=True)
        return Sandbox.of(
            Mount("docs", batch_dir, writable=False),
            Mount(
                "wiki",
                self.cfg.wiki_dir,
                writable=True,
                overlay=overlay,
                validate_markdown=True,
                allowed_entity_types=self._allowed_entity_types,
            ),
        )

    async def _run_with_retry(
        self,
        *,
        role: str,
        stage: str,
        task_name: str,
        system: str,
        task: str,
        make_sandbox: Callable[[], Sandbox],
        run_dir: Path,
        metrics: Metrics,
        retries: int,
    ) -> AgentResult:
        runner = self._runner_for(role, run_dir)
        last: AgentResult | None = None
        for attempt in range(1, retries + 2):
            t0 = time.time()
            context = {"stage": stage, "task": task_name, "attempt": attempt}
            await emit(self.on_event, {"type": "task_start", **context})
            sandbox = make_sandbox()
            res = await runner.run(system, self.task_instructions(stage, task, sandbox), sandbox,
                                   name=f"{stage}_{task_name}_try{attempt}",
                                   on_event=(lambda event: emit(self.on_event, {**event, **context}))
                                   if self.on_event else None)
            metrics.add(TaskRecord(
                stage=stage,
                task=task_name,
                model=self.cfg.model_for(role).model,
                status=res.status,
                attempt=attempt,
                usage=res.usage,
                error=res.error,
                stop_reason=res.stop_reason,
                started_at=t0,
            ))
            last = res
            reason = _incomplete(stage, res, self.cfg.limits.max_steps)
            await emit(self.on_event, {"type": "task_end", **context, "status": res.status,
                                       "error": res.error, "reason": reason})
            if reason is None:
                return res
            log.warning("[%s/%s] attempt %d does not count: %s", stage, task_name, attempt, reason)
        assert last is not None
        return last
