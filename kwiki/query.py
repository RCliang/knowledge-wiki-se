"""Read-only Q&A against the built wiki (replaces the Managed Agents read-only analyst session).

Only exposes list_dir, read_file and grep_search over wiki/; write_file and patch_file are never
registered in the tool schema.

Before the agent is asked, the question's own words are looked up in the wiki, and the lines found go
under the question as leads for it to read around. The agent is not given the search as a tool: it
reads, and what it reads is the wiki itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from . import prompts, search
from .config import Config, ModelConfig
from .pipeline import default_client_factory
from .runner import AgentResult, AgentRunner, EventHook, emit
from .search import Hit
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


# How the answering agent is told to begin when the wiki holds no answer: in Chinese, or in English.
UNANSWERED = ("知识库中未收录", "Not in the wiki")
MARKUP = 10  # characters a prefix may sit behind: bold markers, a label, a space


def unanswered(answer: str) -> bool:
    """Whether an answer says the wiki holds nothing on the question: it begins with the fixed
    phrase, in either language. The Chinese phrase is matched as it always was; the English one in
    any case. Every entrance — the page, the bots, the MCP tools — decides by this."""
    if UNANSWERED[0] in answer[:len(UNANSWERED[0]) + MARKUP]:
        return True
    english = UNANSWERED[1]
    return english.lower() in answer[:len(english) + MARKUP].lower()


async def ask(
    question: str,
    cfg: Config,
    client_factory: Callable[[ModelConfig], Any] = default_client_factory,
    prompts_dir: Path | None = None,
    transcript_dir: Path | None = None,
    on_event: EventHook | None = None,
    history: list[dict] | None = None,
    stream: bool = False,
    leads: list[Hit] | None = None,
) -> AgentResult:
    """Answer one question from the wiki. `history` holds earlier turns of the conversation as
    {"question", "answer"} pairs, so a follow-up question can be read in context; they change what
    the question means, not where the facts come from, which stays wiki/ alone.

    `leads` are the lines a search of the wiki found for the question, best first; they go under the
    question, with the search shown first in the events. None when there was no search: the agent
    is then asked the question as it stands."""
    if not cfg.wiki_dir.is_dir():
        raise FileNotFoundError(f"wiki directory does not exist: {cfg.wiki_dir}")
    model = cfg.model_for("qa")
    runner = AgentRunner(client_factory(model), model, cfg.limits, transcript_dir=transcript_dir)
    sandbox = Sandbox.of(Mount("wiki", cfg.wiki_dir, writable=False))
    pdir = prompts_dir if isinstance(prompts_dir, prompts.PromptSet) else prompts.resolve_prompts(cfg, prompts_dir, names={"qa_system", "qa_history"})
    system = prompts.load("qa_system", pdir)
    note = prompts.load_optional("qa_history", pdir) if history else ""
    if note:  # a qa_history.md of one's own, even an empty one, replaces the built-in note
        system = f"{system.rstrip()}\n\n{note}"
    task = question
    if leads is not None:
        await emit(on_event, {"type": "tool_call", "step": 0, "tool": "wiki_search", "args": {"query": question}})
        await emit(on_event, {"type": "tool_result", "step": 0, "tool": "wiki_search", "ok": True,
                              "preview": search.told(leads), "search": search.found(leads)})
        found = search.block(leads)
        if found:
            task = f"{question}\n\n{found}"
    try:
        return await runner.run(system, task, sandbox, name="qa", on_event=on_event,
                                history=history, stream=stream and on_event is not None)
    finally:
        if client_factory is default_client_factory:
            await runner.client.close()
