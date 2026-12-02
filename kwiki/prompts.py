"""Prompt templates: load prompts/*.md and fill {{placeholders}}.

Double braces are used (not str.format) so JSON examples with single braces in prompts stay literal.
An unfilled placeholder raises, so a renamed variable never ships silently.
"""

from __future__ import annotations

import re
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def load(name: str, prompts_dir: Path | None = None) -> str:
    """Load a prompt template from prompts_dir if present, falling back to built-in prompts/."""
    fname = name if name.endswith(".md") else f"{name}.md"
    if prompts_dir is not None:
        candidate = Path(prompts_dir) / fname
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").replace("\r\n", "\n")
    path = PROMPTS_DIR / fname
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def load_optional(name: str, prompts_dir: Path | None = None) -> str:
    try:
        return load(name, prompts_dir).strip()
    except FileNotFoundError:
        return ""


def fill(template: str, **values: object) -> str:
    missing = sorted({m for m in PLACEHOLDER.findall(template) if m not in values})
    if missing:
        raise KeyError(f"prompt placeholders not filled: {missing}")
    return PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), template)


def workspace_block(*, writable: bool, concurrent: bool, tool_names: list[str], prompts_dir: Path | None = None) -> str:
    wiki_access = (
        "  当前阶段你可以读写 `wiki/`。" if writable else "  当前阶段 `wiki/` 为**只读**。"
    )
    concurrency = (
        "\n其他 Agent 正在并行处理其他批次，各自写入隔离的 `wiki/` 副本，全部完成后由系统自动合并。"
        "你看不到其他批次刚刚写入的文件，因此务必严格按 `wiki/_schema.md` 的 slug 规则命名——这样不同批次写出的同一实体才能自动归并到同一个文件。"
        if concurrent
        else ""
    )
    return fill(
        load("_workspace", prompts_dir),
        wiki_access=wiki_access,
        tool_names="、".join(tool_names),
        concurrency_note=concurrency,
    ).strip()
