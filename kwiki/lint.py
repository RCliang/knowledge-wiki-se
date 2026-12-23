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


INDEX_EXCLUDED = ("_index.md", "_schema.md", "SKILL.md")  # no page of the index — shared with index.py
INDEX_START = "<!-- AUTO-GENERATED-INDEX:START -->"
INDEX_END = "<!-- AUTO-GENERATED-INDEX:END -->"
TOKEN = re.compile(r"[\w-]+(?:/[\w-]+)*")  # a path or a word, as one token
ZONE_LINK = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")  # a page the zone names
ZONE_PATH = re.compile(r"\]\(([\w./-]+\.md)\)")  # a supporting page the zone links by path


def pages_of_index(files: dict) -> dict[str, str]:
    """The pages the index is built over — the generator's own rule, kept here so lint checks the
    same set the generator builds over: roots, the escalations lists and stubs are no page of it."""
    pages = {}
    for path, text in files.items():
        if path in INDEX_EXCLUDED or Path(path).stem.startswith("escalations"):
            continue
        if STUB.match(text or ""):
            continue
        pages[path] = text
    return pages


def wiki_lint(
    files: dict[str, str],
    large_bytes: int = 20_000,
    allowed_entity_types: set[str] | frozenset[str] | None = None,
    index_large_bytes: int = 100_000,
) -> dict[str, list]:
    """Checks on the wiki as a set of files ({relative path: text}). The index is read once, and
    its zone — when it stands between anchors — is checked against the pages by full path, its
    guide's links separately, its size by a room of its own. Each finding list is empty on pass:
      dangling_links   (path, target) for every [[link]] whose target is no file's stem (expected in
                       open_questions/: a redlink marks a gap)
      path_links       (path, target) for links written as paths or with .md
      bad_slugs        paths whose stem breaks the slug rule
      name_mismatch    (path, name) where the frontmatter name is not the file's stem
      bad_entity_types (path, type) for entities/ whose metadata.type is missing or not allowed
      split_aliases    (path, alias) for an alias that is only a legal suffix
      shared_aliases   (alias, [paths]) for an alias claimed by more than one entity node
      stubs            paths whose whole content is a MOVED TO line
      not_indexed      paths that _index.md neither links nor names by path (a legacy index; a
                       zoned index reports zone_missing instead)
      indexed_missing  index entries whose target is no file (legacy; zone_unnamed instead)
      zone_missing     (path,) a page the index's generated zone does not name
      zone_unnamed     (entry,) a name in the zone no page answers to
      zone_ambiguous   (entry, [paths]) a bare entity name that matches several entity pages
      guide_dangling   (target,) a link in the maintainers' guide no page answers to
      index_anchors    () the index's anchors are broken — one missing, doubled, or out of order
      oversized        (path, bytes) for files over large_bytes (information, not an error)
      index_oversized  (bytes,) the index over the room of its own (information, not an error)
    """
    stems: dict[str, list[str]] = {}
    for path in files:
        stems.setdefault(Path(path).stem, []).append(path)
    findings: dict[str, list] = {k: [] for k in (
        "dangling_links", "path_links", "bad_slugs", "name_mismatch", "bad_entity_types",
        "split_aliases", "shared_aliases", "stubs", "not_indexed", "indexed_missing",
        "zone_missing", "zone_unnamed", "zone_ambiguous", "guide_dangling", "index_anchors",
        "oversized", "index_oversized")}
    claimed: dict[str, list[str]] = {}
    code_span = re.compile(r"`[^`\n]*`")

    # The index is read once. Its tokens serve a legacy index's mention check; its zone — when it
    # stands between anchors — is checked against the pages by full path, and its guide's links
    # separately, for the guide is the maintainers' own and never a page list.
    index_text = files.get("_index.md", "")
    tokens = set(TOKEN.findall(index_text))
    index_stems = {Path(target.strip()).stem for target in WIKILINK.findall(index_text)}
    starts, ends = index_text.count(INDEX_START), index_text.count(INDEX_END)
    zoned = (starts or ends) == 1 and starts == ends and index_text.find(INDEX_START) < index_text.find(INDEX_END)
    if starts or ends:
        if not zoned:
            findings["index_anchors"].append(("_index.md",))  # one missing, doubled, or out of order
    else:
        zoned = False
    if zoned:
        head = index_text.split(INDEX_START)[0]
        tail = index_text.split(INDEX_END)[1]
        zone = index_text.split(INDEX_START)[1].split(INDEX_END)[0]
        for target in WIKILINK.findall(code_span.sub("", head + tail)):
            if Path(target.strip()).stem not in {Path(p).stem for p in files}:
                findings["guide_dangling"].append((target.strip(),))  # said to the maintainers alone
        named = {Path(target.strip()).stem for target in ZONE_LINK.findall(zone)}
        linked = set(ZONE_PATH.findall(zone))
        for page in pages_of_index(files):
            if page.startswith("entities/"):
                if Path(page).stem not in named:
                    findings["zone_missing"].append((page,))
            elif page not in linked:
                findings["zone_missing"].append((page,))  # by full path: same-named pages cannot mask
        for entry in sorted(named):
            # The generated index uses bare wiki links for entities and explicit
            # paths for document-scoped supporting pages. Browsing a bare link
            # prefers the entity, even when a source document has the same slug.
            answering = [p for p in files if p.startswith("entities/") and Path(p).stem == entry]
            if len(answering) > 1:
                findings["zone_ambiguous"].append((entry, sorted(answering)))
            elif not answering:
                findings["zone_unnamed"].append((f"[[{entry}]]",))
        for entry in sorted(linked):
            if entry not in files:
                findings["zone_unnamed"].append((entry,))
        if len(index_text.encode()) > index_large_bytes:
            findings["index_oversized"].append((len(index_text.encode()),))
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
        if (not zoned and stem not in ROOT_FILES and stem not in index_stems
                and path.removesuffix(".md") not in tokens):
            findings["not_indexed"].append(path)  # a legacy index: named by stem or token, once read
        size = len((text or "").encode())
        if size > large_bytes:
            findings["oversized"].append((path, size))
    findings["shared_aliases"] = [(a, sorted(p)) for a, p in claimed.items() if len(set(p)) > 1]
    if not zoned:  # a legacy index: its entries checked by stem, as before
        findings["indexed_missing"] = sorted(index_stems - set(stems) - {""})
    findings["oversized"].sort(key=lambda item: -item[1])
    return findings


BLOCKING = ("path_links", "bad_slugs", "name_mismatch", "stubs", "indexed_missing",
            "zone_missing", "zone_unnamed", "zone_ambiguous", "index_anchors")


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


def redirect_map(wiki_dir: Path) -> tuple[dict[str, str], dict[str, set[str]], set[str]]:
    """The redirects the stubs stand for, taken before any of them is swept: (mapping, ambiguous,
    broken). `mapping` names each stub's slug with the one page its chain ends at; `ambiguous`
    names a slug whose chain has more than one candidate, left for a maintainer to choose;
    `broken` names a slug whose chain ends nowhere — deleted with no replacement."""
    wiki_dir = Path(wiki_dir)
    files = load_wiki(wiki_dir)
    stubs: dict[str, list[str]] = {}
    for rel, text in files.items():
        matched = STUB.match(text)
        if matched:
            stubs.setdefault(Path(rel).stem, []).append(matched.group(1).strip())
    standing = {Path(rel).stem for rel, text in files.items() if not STUB.match(text)}

    def resolve(slug: str, seen: frozenset) -> set[str]:
        if slug in standing:
            return {slug}
        if slug in seen or slug not in stubs:
            return set()  # a loop, or gone with no replacement at all
        return set().union(*(resolve(target, seen | {slug}) for target in stubs[slug]))

    mapping, ambiguous, broken = {}, {}, set()
    for slug in stubs:
        ends = resolve(slug, frozenset())
        if len(ends) == 1:
            mapping[slug] = ends.pop()
        elif ends:
            ambiguous[slug] = ends
        else:
            broken.add(slug)
    return mapping, ambiguous, broken


_LINK = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")  # target and alias both


def rewrite_redirects(wiki_dir: Path, mapping: dict[str, str], ambiguous: dict,
                      broken: set) -> dict:
    """Rewrites the links of every page (save the index's own, whose guide is the maintainers'
    and whose zone is regenerated) to the page each stub ends at. A link to an ambiguous slug is
    left as it stands and said in the report, for a maintainer to choose; a link to a slug whose
    chain ends nowhere is laid down as plain words, the link taken out and the page named in the
    report. Nothing is guessed."""
    wiki_dir = Path(wiki_dir)
    report = {"rewritten": [], "ambiguous": [], "unlinked": []}
    for rel, text in sorted(load_wiki(wiki_dir).items()):
        if rel == "_index.md" or rel == "_schema.md":
            continue  # the index's guide is the maintainers' own; its zone is built anew

        def retarget(matched) -> str:
            target, alias = matched.group(1).strip(), matched.group(2)
            stem = Path(target).stem if "/" in target or target.endswith(".md") else target
            if stem in mapping:
                kept = f"|{alias}" if alias is not None else ""
                report["rewritten"].append((rel, stem, mapping[stem]))
                return f"[[{mapping[stem]}{kept}]]"
            if stem in ambiguous:
                report["ambiguous"].append((rel, stem, sorted(ambiguous[stem])))
                return matched.group(0)  # a maintainer's to choose: left as it stands
            if stem in broken:
                report["unlinked"].append((rel, stem))
                return alias or stem  # plain words: the link is taken out, the text stays
            return matched.group(0)

        rewritten = _LINK.sub(retarget, text)
        if rewritten != text:
            (wiki_dir / rel).write_text(rewritten, encoding="utf-8", newline="\n")
    return report


def sweep_with_redirects(wiki_dir: Path) -> dict:
    """Stub cleanup in the plan's order: the redirects are taken first, the links of every page
    follow them, and only then are the stubs themselves deleted — so no link is left pointing at
    a page that is about to be swept. The report says what was rewritten, what was left for a
    maintainer, what was laid down as plain words, and which stubs went and stayed."""
    mapping, ambiguous, broken = redirect_map(wiki_dir)
    report = rewrite_redirects(wiki_dir, mapping, ambiguous, broken)
    report["removed"], report["left"] = sweep_stubs(wiki_dir)
    return report
