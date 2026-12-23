"""Prompt templates: load prompts/*.md and fill {{placeholders}}.

Double braces are used (not str.format) so JSON examples with single braces in prompts stay literal.
An unfilled placeholder raises, so a renamed variable never ships silently.
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass

from .profiles import PROFILES_DIR, digest, rules_text

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def load(name: str, prompts_dir: Path | None = None) -> str:
    """Load a prompt template from prompts_dir if present, falling back to built-in prompts/."""
    if isinstance(prompts_dir, PromptSet):
        return prompts_dir.load(name)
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


@dataclass(frozen=True)
class PromptSet:
    texts: dict[str, str]
    origins: dict[str, str]

    def load(self, name: str) -> str:
        name = name.removesuffix(".md")
        if name not in self.texts:
            raise FileNotFoundError(name)
        return self.texts[name]

    def render(self, name: str, **values) -> str:
        return fill(self.load(name), **values)

    @property
    def fingerprint(self):
        return digest(self.texts)


def resolve_prompts(cfg, overrides=None, *, names=None) -> PromptSet:
    directory = overrides if overrides is not None else cfg.prompts_dir
    if cfg.prompt_snapshot is not None:
        texts, origins = {}, {}
        for name, item in cfg.prompt_snapshot.items():
            if names is not None and name not in names:
                continue
            if item["origin"] == "builtin":
                value = item["text"]
            else:
                source = Path(directory) / f"{name}.md" if directory else None
                value = source.read_text(encoding="utf-8") if source and source.is_file() else None
                if value is None or digest(value) != item["digest"]:
                    raise ValueError(f"published prompt override {name} changed; restore matching version or publish an update")
            texts[name], origins[name] = value, item["origin"]
        return PromptSet(texts, origins)
    root = PROMPTS_DIR / "common" if cfg.profile_spec else PROMPTS_DIR
    if directory and Path(directory).resolve() == PROMPTS_DIR.resolve():
        directory = None
    texts, origins = {}, {}
    for file in sorted(root.glob("*.md")):
        name = file.stem
        if names is not None and name not in names:
            continue
        user = Path(directory) / file.name if directory else None
        preset = PROFILES_DIR / cfg.profile_spec.id / "prompts" / file.name if cfg.profile_spec else None
        # Keep the selected build language in the publication snapshot. An English build
        # must not change the fingerprint of an existing Chinese workspace.
        localized = root / "en" / file.name if cfg.language == "en" else None
        builtin = localized if localized and localized.is_file() else file
        chosen = user if user and user.is_file() else preset if preset and preset.is_file() else builtin
        body = chosen.read_text(encoding="utf-8")
        origin = "override" if chosen == user else "builtin"
        if cfg.language == "en" and name == "language_en" and origin == "builtin":
            body += (
                "\nWrite all wiki content in English, including YAML descriptions, headings, facts, "
                "relations, metrics, questions, navigation, SKILL.md and escalations.md. "
                "This applies even when the task, examples or domain rules are in Chinese. "
                "Preserve original names, aliases, direct quotes, identifiers, values and units.\n"
            )
        if cfg.profile_spec and origin == "builtin" and name in {
            "extract_rules", "steering", "qa_system"
        }:
            body += "\n\n" + rules_text(cfg.profile_spec)
        texts[name] = body
        origins[name] = origin
    return PromptSet(texts, origins)
