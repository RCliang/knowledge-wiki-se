"""Static checks on the wiki and "MOVED TO" stub clean-up.

Ported from upstream utilities.py (wiki_lint, lint_summary, frontmatter_of, alias_list, find_stubs,
sweep_stubs); the memory-store API calls are replaced by plain filesystem access.
"""

from __future__ import annotations

import re
from pathlib import Path

STUB = re.compile(r"\s*MOVED TO \[\[([^\]]+)\]\]\s*\Z")
WIKILINK = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")  # linear: "[" excluded from the target
SLUG_RULE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ROOT_FILES = {"_index", "_schema", "SKILL", "escalations", "escalations-lower-priority"}
LEGAL_SUFFIXES = {"inc", "inc.", "llc", "l.l.c.", "lp", "l.p.", "ltd", "ltd.", "n.a.", "corp", "corp.", "co.",
                  "有限公司", "股份有限公司", "集团"}


def frontmatter_of(text: str) -> dict[str, str]:
    """The key: value lines of a file's leading frontmatter block as a dict of raw strings."""
    lines = (text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" in line and not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
    return fields


def entity_type_of(text: str) -> str:
    """Extract `metadata.type` (or top-level `type`) from leading YAML frontmatter, or '' if absent."""
    lines = (text or "").splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    in_meta = False
    top_type = ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line.startswith((" ", "\t")):
            key, _, val = line.partition(":")
            k = key.strip()
            in_meta = k == "metadata"
            if k == "type":
                top_type = val.strip().strip("\"'")
            elif in_meta and "type:" in val:
                m = re.search(r"type\s*:\s*([A-Za-z0-9_-]+)", val)
                if m:
                    return m.group(1)
        elif in_meta and ":" in line:
            key, _, val = line.strip().partition(":")
            if key.strip() == "type":
                return val.strip().strip("\"'")
    return top_type


def alias_list(raw: str) -> list[str]:
    """Split an inline aliases list: [a, "b, Inc.", c] -> ["a", "b, Inc.", "c"]."""
    raw = (raw or "").strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    items, current, quote = [], "", ""
    for ch in raw:
        if quote:
            if ch == quote:
                quote = ""
            else:
                current += ch
        elif ch in "\"'":
            quote = ch
        elif ch == ",":
            items.append(current.strip())
            current = ""
        else:
            current += ch
    items.append(current.strip())
    return [i for i in items if i]


def load_wiki(wiki_dir: Path) -> dict[str, str]:
    """Every .md file under wiki_dir as {posix relative path: text} (the .git folder is skipped)."""
    wiki_dir = Path(wiki_dir)
    out = {}
    for p in sorted(wiki_dir.rglob("*.md")):
        rel = p.relative_to(wiki_dir)
        if any(part.startswith(".") for part in rel.parts) or not p.resolve().is_relative_to(wiki_dir.resolve()):
            continue
        out[rel.as_posix()] = p.read_text(encoding="utf-8", errors="replace")
    return out


def wiki_lint(
    files: dict[str, str],
    large_bytes: int = 20_000,
    allowed_entity_types: set[str] | frozenset[str] | None = None,
) -> dict[str, list]:
    """Checks on the wiki as a set of files ({relative path: text}). Each finding list is empty on pass:
      dangling_links   (path, target) for every [[link]] whose target is no file's stem (expected in
                       open_questions/: a redlink marks a gap)
      path_links       (path, target) for links written as paths or with .md
      bad_slugs        paths whose stem breaks the slug rule
      name_mismatch    (path, name) where the frontmatter name is not the file's stem
      bad_entity_types (path, type) for entities/ whose metadata.type is missing or not allowed
      split_aliases    (path, alias) for an alias that is only a legal suffix
      shared_aliases   (alias, [paths]) for an alias claimed by more than one entity node
      stubs            paths whose whole content is a MOVED TO line
      not_indexed      paths that _index.md neither links nor names by path
      indexed_missing  index entries whose target is no file
      oversized        (path, bytes) for files over large_bytes (information, not an error)
    """
    stems: dict[str, list[str]] = {}
    for path in files:
        stems.setdefault(Path(path).stem, []).append(path)
    findings: dict[str, list] = {k: [] for k in (
        "dangling_links", "path_links", "bad_slugs", "name_mismatch", "bad_entity_types",
        "split_aliases", "shared_aliases", "stubs", "not_indexed", "indexed_missing", "oversized")}
    claimed: dict[str, list[str]] = {}
    code_span = re.compile(r"`[^`\n]*`")
    index_text = files.get("_index.md", "")
    index_targets = {Path(t.strip()).stem for t in WIKILINK.findall(index_text)}
    index_paths = {
        p for p in files
        if re.search(r"(?<![\w/-])" + re.escape(p.removesuffix(".md")) + r"(?:\.md)?(?![\w-])", index_text)
    }
    for path, text in files.items():
        stem = Path(path).stem
        if path == "_schema.md":
            continue
        if STUB.match(text or ""):
            findings["stubs"].append(path)
            continue
        if stem not in ROOT_FILES and not SLUG_RULE.match(stem):
            findings["bad_slugs"].append(path)
        fm = frontmatter_of(text)
        if stem != "SKILL" and fm.get("name") and fm["name"].strip("\"'") != stem:
            findings["name_mismatch"].append((path, fm["name"]))
        if path.startswith("entities/"):
            if allowed_entity_types is not None:
                etype = entity_type_of(text)
                if not etype or etype not in allowed_entity_types:
                    findings["bad_entity_types"].append((path, etype or "<missing>"))
            for alias in alias_list(fm.get("aliases", "")):
                if alias.lower() in LEGAL_SUFFIXES:
                    findings["split_aliases"].append((path, alias))
                else:
                    claimed.setdefault(alias.lower(), []).append(path)
        for target in WIKILINK.findall(code_span.sub("", text)):
            target = target.strip()
            target_stem = Path(target).stem if ("/" in target or target.endswith(".md")) else target
            if target_stem not in stems:
                findings["dangling_links"].append((path, target))
            elif target_stem != target:
                findings["path_links"].append((path, target))
        if stem not in ROOT_FILES and stem not in index_targets and path not in index_paths:
            findings["not_indexed"].append(path)
        size = len((text or "").encode())
        if size > large_bytes:
            findings["oversized"].append((path, size))
    findings["shared_aliases"] = [(a, sorted(p)) for a, p in claimed.items() if len(set(p)) > 1]
    findings["indexed_missing"] = sorted(index_targets - set(stems) - {""})
    findings["oversized"].sort(key=lambda item: -item[1])
    return findings


BLOCKING = ("path_links", "bad_slugs", "name_mismatch", "stubs", "indexed_missing")


def blocking_findings(findings: dict[str, list]) -> dict[str, list]:
    """Findings that should fail a build. Dangling links outside open_questions/ are reported, not
    blocking: a redlink can legitimately name a document the corpus lacks."""
    return {k: v for k, v in findings.items() if k in BLOCKING and v}


def lint_summary(findings: dict[str, list], show: int = 5) -> str:
    lines = []
    for name, items in findings.items():
        label = name.replace("_", " ")
        if not items:
            lines.append(f"{label}: none")
            continue
        if name == "oversized":
            lines.append(f"{label}: {len(items)} (information, not an error)")
            continue
        sample = "; ".join(str(i) for i in items[:show])
        more = f" (+{len(items) - show} more)" if len(items) > show else ""
        lines.append(f"{label}: {len(items)} - {sample}{more}")
    return "\n".join(lines)


def find_stubs(wiki_dir: Path) -> list[tuple[Path, str, bool]]:
    """(stub path, target slug, target exists) for every file whose whole content is a MOVED TO line.
    A stub pointing at another stub is followed; a loop or missing target reports False."""
    wiki_dir = Path(wiki_dir)
    files = load_wiki(wiki_dir)
    found = []
    for rel, text in files.items():
        m = STUB.match(text)
        if m:
            found.append((wiki_dir / rel, m.group(1).strip()))
    stub_paths = {p for p, _ in found}
    real_stems = {Path(rel).stem for rel in files if wiki_dir / rel not in stub_paths}
    moved: dict[str, set[str]] = {}
    for p, target in found:
        moved.setdefault(p.stem, set()).add(target)

    def exists(slug: str, seen: set[str]) -> bool:
        if slug in real_stems:
            return True
        return slug not in seen and any(exists(t, seen | {slug}) for t in moved.get(slug, ()))

    return [(p, target, exists(target, {p.stem})) for p, target in found]


def sweep_stubs(wiki_dir: Path) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Delete each stub whose target exists. Returns (removed, left) as (relative path, slug) pairs."""
    wiki_dir = Path(wiki_dir)
    removed, left = [], []
    for path, target, ok in find_stubs(wiki_dir):
        rel = path.relative_to(wiki_dir).as_posix()
        if ok:
            path.unlink()
            removed.append((rel, target))
        else:
            left.append((rel, target))
    return removed, left
