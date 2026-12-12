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


def clip_history(history: list[dict], turns: int, chars: int) -> list[dict]:
    """The most recent turns that fit in `chars` characters, the oldest dropped first. The latest turn
    stays even when it is too long on its own: it is what a follow-up question refers to most."""
    kept, used = [], 0
    for turn in reversed(history[-turns:] if turns > 0 else []):
        size = len(turn["question"]) + len(turn["answer"])
        if kept and used + size > chars:
            break
        kept.append(turn)
        used += size
    return kept[::-1]


UNANSWERED = "知识库中未收录"  # how the answering agent is told to begin when the wiki holds no answer


def unanswered(answer: str) -> bool:
    """Whether an answer says the wiki holds nothing on the question."""
    return UNANSWERED in answer[:len(UNANSWERED) + 10]


async def ask(
    question: str,
    cfg: Config,
    client_factory: Callable[[ModelConfig], Any] = default_client_factory,
    prompts_dir: Path | None = None,
    transcript_dir: Path | None = None,
    on_event: EventHook | None = None,
    history: list[dict] | None = None,
    stream: bool = False,
) -> AgentResult:
    """Answer one question from the wiki. `history` holds earlier turns of the conversation as
    {"question", "answer"} pairs, so a follow-up question can be read in context; they change what
    the question means, not where the facts come from, which stays wiki/ alone."""
    if not cfg.wiki_dir.is_dir():
        raise FileNotFoundError(f"wiki directory does not exist: {cfg.wiki_dir}")
    model = cfg.model_for("qa")
    runner = AgentRunner(client_factory(model), model, cfg.limits, transcript_dir=transcript_dir)
    sandbox = Sandbox.of(Mount("wiki", cfg.wiki_dir, writable=False))
    pdir = prompts_dir if prompts_dir is not None else (cfg.prompts_dir or prompts.PROMPTS_DIR)
    system = prompts.load("qa_system", pdir)
    note = prompts.load_optional("qa_history", pdir) if history else ""
    if note:  # a qa_history.md of one's own, even an empty one, replaces the built-in note
        system = f"{system.rstrip()}\n\n{note}"
    try:
        return await runner.run(system, question, sandbox, name="qa", on_event=on_event,
                                history=history, stream=stream and on_event is not None)
    finally:
        if client_factory is default_client_factory:
            await runner.client.close()
