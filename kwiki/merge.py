"""Deterministic merge of per-batch overlays back into the wiki (no model involved).

Concurrent stages (extract, analyze) write into one overlay directory per batch. Afterwards:

  * a file changed by exactly one batch is taken as-is (single writer: its edits, deletions included,
    are trusted);
  * a file changed by several batches is merged "add-only" against the base: the first batch's
    version (batch order) is the primary; every line another batch *added* relative to the base is
    inserted under the same "## heading" in the primary unless an identical line is already there;
    frontmatter aliases are unioned. Deletions by non-primary batches are ignored: a duplicated fact
    is cheap for the organizer to fold, a lost fact is invisible.

Every multi-writer file is listed in the MergeReport so the organizer can look at it first.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .lint import STUB, alias_list


@dataclass
class MergeReport:
    stage: str
    single_writer: list[str] = field(default_factory=list)
    multi_writer: dict[str, list[str]] = field(default_factory=dict)  # path -> batches
    unchanged: int = 0

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")


def merge_overlays(base: Path, overlays: list[tuple[str, Path]], stage: str) -> MergeReport:
    """Fold overlays [(batch name, overlay dir), ...] into base in place and report what happened."""
    base = Path(base)
    report = MergeReport(stage)
    touched: dict[str, list[tuple[str, str]]] = {}
    for batch, odir in overlays:
        odir = Path(odir)
        if not odir.is_dir():
            continue
        for f in sorted(odir.rglob("*")):
            if f.is_file() and not f.name.endswith(".lock"):
                rel = f.relative_to(odir).as_posix()
                touched.setdefault(rel, []).append((batch, f.read_text(encoding="utf-8", errors="replace")))

    for rel in sorted(touched):
        target = base / rel
        base_text = target.read_text(encoding="utf-8", errors="replace") if target.exists() else None
        versions = [(b, t) for b, t in touched[rel] if t != base_text]
        if not versions:
            report.unchanged += 1
            continue
        if len(versions) == 1:
            merged = versions[0][1]
            report.single_writer.append(rel)
        else:
            merged = union_merge(base_text, [t for _, t in versions])
            report.multi_writer[rel] = [b for b, _ in versions]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(merged, encoding="utf-8")
    return report


# --- line-level union ------------------------------------------------------------------------------


def union_merge(base: str | None, versions: list[str]) -> str:
    """Add-only merge of several edited versions of one file against their common base."""
    content = [v for v in versions if not STUB.match(v)] or versions[:1]
    if len(content) == 1:
        return content[0]
    base_fm, base_body = _split_frontmatter(base or "")
    primary_fm, result = _split_frontmatter(content[0])
    aliases = alias_list(_fm_value(primary_fm, "aliases"))

    for other in content[1:]:
        fm, body = _split_frontmatter(other)
        for a in alias_list(_fm_value(fm, "aliases")):
            if a.lower() not in {x.lower() for x in aliases}:
                aliases.append(a)
        if not primary_fm and fm:
            primary_fm = fm
        result = _insert_additions(result, _added_lines(base_body, body))

    if aliases:
        primary_fm = _set_aliases(primary_fm, aliases)
    out = (["---", *primary_fm, "---"] if primary_fm else []) + result
    return "\n".join(out).rstrip("\n") + "\n"


def _split_frontmatter(text: str) -> tuple[list[str], list[str]]:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return lines[1:i], lines[i + 1 :]
    return [], lines


def _fm_value(fm: list[str], key: str) -> str:
    for line in fm:
        if not line.startswith((" ", "\t")) and line.partition(":")[0].strip() == key:
            return line.partition(":")[2].strip()
    return ""


def _set_aliases(fm: list[str], aliases: list[str]) -> list[str]:
    rendered = "aliases: [" + ", ".join(json.dumps(a, ensure_ascii=False) for a in aliases) + "]"
    for i, line in enumerate(fm):
        if not line.startswith((" ", "\t")) and line.partition(":")[0].strip() == "aliases":
            return fm[:i] + [rendered] + fm[i + 1 :]
    # place after description (or at the end)
    for i, line in enumerate(fm):
        if line.startswith("description:"):
            return fm[: i + 1] + [rendered] + fm[i + 1 :]
    return fm + [rendered]


def _added_lines(base: list[str], version: list[str]) -> list[tuple[str | None, str]]:
    """(heading the line sits under in `version`, line) for each non-blank line `version` added to `base`."""
    added: list[tuple[str | None, str]] = []
    sm = difflib.SequenceMatcher(a=base, b=version, autojunk=False)
    new_idx = set()
    for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
        if tag in ("insert", "replace"):
            new_idx.update(range(j1, j2))
    heading = None
    for j, line in enumerate(version):
        if line.lstrip().startswith("#"):
            heading = line.strip()
            if j in new_idx:
                continue  # a new heading travels with the lines under it
        elif j in new_idx and line.strip():
            added.append((heading, line))
    return added


def _insert_additions(result: list[str], additions: list[tuple[str | None, str]]) -> list[str]:
    present = {line.strip() for line in result}
    groups: dict[str | None, list[str]] = {}
    for heading, line in additions:
        if line.strip() in present:
            continue
        present.add(line.strip())
        groups.setdefault(heading, []).append(line)
    for heading, lines in groups.items():
        idx = _section_end(result, heading)
        if idx is None:  # heading not in the primary: append the whole section at the end
            while result and not result[-1].strip():
                result.pop()
            result = result + ["", heading] + lines
        else:
            result = result[:idx] + lines + result[idx:]
    return result


def _section_end(lines: list[str], heading: str | None) -> int | None:
    """Index just after the last non-blank line of the section headed `heading` (None = preamble)."""
    if heading is None:
        start, level = 0, 0
    else:
        try:
            start = next(i for i, l in enumerate(lines) if l.strip() == heading) + 1
        except StopIteration:
            return None
        level = len(heading) - len(heading.lstrip("#"))
    end = len(lines)
    for i in range(start, len(lines)):
        s = lines[i].lstrip()
        if s.startswith("#"):
            lvl = len(s) - len(s.lstrip("#"))
            if heading is None or lvl <= level:
                end = i
                break
    while end > start and not lines[end - 1].strip():
        end -= 1
    return end
