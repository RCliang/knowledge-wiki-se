"""Read-only Q&A against the built wiki (replaces the Managed Agents read-only analyst session).

Only exposes list_dir, read_file and grep_search over wiki/; write_file and patch_file are never
registered in the tool schema.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from . import prompts
from .config import Config, ModelConfig
from .pipeline import default_client_factory
from .runner import AgentResult, AgentRunner, EventHook
from .tools import Mount, Sandbox


async def ask(
    question: str,
    cfg: Config,
    client_factory: Callable[[ModelConfig], Any] = default_client_factory,
    prompts_dir: Path | None = None,
    transcript_dir: Path | None = None,
    on_event: EventHook | None = None,
) -> AgentResult:
    if not cfg.wiki_dir.is_dir():
        raise FileNotFoundError(f"wiki directory does not exist: {cfg.wiki_dir}")
    model = cfg.model_for("qa")
    runner = AgentRunner(client_factory(model), model, cfg.limits, transcript_dir=transcript_dir)
    sandbox = Sandbox.of(Mount("wiki", cfg.wiki_dir, writable=False))
    pdir = prompts_dir if prompts_dir is not None else (cfg.prompts_dir or prompts.PROMPTS_DIR)
    system = prompts.load("qa_system", pdir)
    try:
        return await runner.run(system, question, sandbox, name="qa", on_event=on_event)
    finally:
        if client_factory is default_client_factory:
            await runner.client.close()
