"""The wiki's table of contents, generated: one place, one shape, every page in it.

The index has two zones. Above the anchors, the guide is the maintainers' own — whoever reads the
library first reads what they wrote, and no build ever touches a word of it. Between the anchors
stands the generated part: every entity page grouped by its configured type, every relations /
metrics / open-questions page named by the document it belongs to, fixed in encoding, order and
wording, so that the same library always produces the same index, and a build that changed
nothing writes nothing. When the anchors are broken — one missing, both missing, out of order,
or doubled — the generator refuses to run and leaves the file as it is, for someone to fix by
hand.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import lint
from .lint import INDEX_EXCLUDED, STUB as _STUB_OF

START = "<!-- AUTO-GENERATED-INDEX:START -->"
END = "<!-- AUTO-GENERATED-INDEX:END -->"
SUMMARY_ROOM = 120  # characters of a page's description the index has room to name
INDEX = "_index.md"
EXCLUDED = INDEX_EXCLUDED  # the roots no page of the index — the one rule, shared with lint
GROUPS = ("relations", "metrics", "open_questions")
GROUP_TITLES = {"relations": "关系", "metrics": "指标", "open_questions": "待澄清"}
GROUP_TITLES_EN = {"relations": "Relations", "metrics": "Metrics", "open_questions": "Open questions"}
_anchors = re.compile(re.escape(START) + r"\n(.*?\n)?" + re.escape(END), re.S)


def _summary(text: str) -> str:
    """A page's description as the index names it: folded to one line, its links and marks
    escaped, and no more than the room it has."""
    from .lint import frontmatter_of
    said = str(frontmatter_of(text).get("description") or "").strip()
    said = " ".join(said.split())
    said = said.replace("[", "\\[")
    if len(said) > SUMMARY_ROOM:
        said = said[:SUMMARY_ROOM - 1] + "…"
    return said


def _pages(wiki: Path) -> dict[str, str]:
    """The pages the index is built over — the same rule lint checks against: every file, save
    the index's own roots and the escalations lists, and nothing that is only a stub."""
    pages = {}
    for path in sorted(wiki.rglob("*.md")):
        rel = path.relative_to(wiki).as_posix()
        if rel in EXCLUDED or Path(rel).stem.startswith("escalations"):
            continue  # the escalations list is a document of conflicts, not a page of the index
        text = path.read_text(encoding="utf-8")
        if _STUB_OF.match(text or ""):
            continue
        pages[rel] = text
    return pages


def _entities(pages: dict[str, str], entity_types: dict[str, str]) -> dict[str, list[str]]:
    """The entity pages by their configured type: the types in their configured order, anything
    unclassified under a heading of its own, each group sorted by path."""
    grouped: dict[str, list[str]] = {}
    for path, text in pages.items():
        if not path.startswith("entities/"):
            continue
        from .lint import entity_type_of
        etype = entity_type_of(text)
        if etype and etype in entity_types:
            grouped.setdefault(etype, []).append(path)
        else:
            grouped.setdefault("", []).append(path)
    order = [name for name in entity_types if grouped.get(name)] + ([""] if grouped.get("") else [])
    return {name: sorted(grouped[name]) for name in order}


def _by_document(pages: dict[str, str], folder: str) -> dict[str, str]:
    """The one page a document has in a supporting folder, by the document's slug."""
    prefix = f"{folder}/"
    return {Path(path).stem: path for path in sorted(pages) if path.startswith(prefix)}


def _auto_index(pages: dict[str, str], entity_types: dict[str, str], language: str = "zh") -> str:
    """The generated zone as a text: every group under its heading, every page one line, the
    supporting folders by the documents they belong to — the same library, the same lines."""
    out = []
    english = language == "en"
    titles = GROUP_TITLES_EN if english else GROUP_TITLES
    for etype, paths in _entities(pages, entity_types).items():
        heading = "Other entities" if english else "其他实体"
        if etype:
            heading = f"{etype} ({entity_types[etype]})" if english else f"{etype}（{entity_types[etype]}）"
        out.append(f"## {heading}")
        for path in paths:
            out.append(f"- [[{Path(path).stem}]] — {_summary(pages[path])}")
    documents = sorted({slug for folder in GROUPS for slug in _by_document(pages, folder)})
    if documents:
        out.append("## Relations, metrics and open questions" if english else "## 关系、指标与待澄清")
        for slug in documents:
            links = []
            for folder in GROUPS:
                path = _by_document(pages, folder).get(slug)
                if path:
                    links.append(f"[{titles[folder]}]({path})")
            if links:
                out.append(f"- {slug} — {' · '.join(links)}")
    return "\n".join(out) + "\n" if out else ""


def _zone_and_guide(text: str) -> tuple[str, str, str]:
    """The index as it stands: its guide (everything above the anchors), the generated zone's
    text, and what stands below. A broken anchor — one missing, out of order, or doubled —
    raises, and the caller leaves the file alone."""
    starts, ends = text.count(START), text.count(END)
    first, last = text.find(START), text.find(END)
    if (starts, ends) != (1, 1) or first > last:
        raise ValueError(f"{INDEX} 的锚点损坏（START×{starts} END×{ends}）：修复后再构建")
    head = text[:first].rstrip("\n")
    middle = text[first + len(START):last].strip("\n")
    tail = text[last + len(END):].strip("\n")
    return head, middle, tail


def guide_of(wiki_dir: Path) -> str:
    """The index's guide — everything the anchors stand above — as it stands now: from a zoned
    index its guide, from a legacy index its reading guide, from nothing at all, nothing."""
    path = wiki_dir / INDEX
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    if START in text or END in text:
        return _zone_and_guide(text)[0]
    return _guide_of_legacy(text)


def rebuild_index(wiki_dir: Path, entity_types: dict[str, str], guide: str | None = None, *,
                  language: str = "zh") -> dict:
    """Rebuilds the generated zone of the index over the pages as they stand. The guide above the
    anchors and anything below them are left exactly as written; the zone itself is the same for
    the same library, and is not written at all when it already says the same. A guide handed in
    — the one saved before a full build cleared the wiki — stands in when no index does. Returns
    what the build wants to know: whether it wrote, the entries by path, the guide it kept, the
    sections of a legacy index that did not carry over, and the state of the anchors it found —
    a first build on an anchorless index takes the guide as it stood and raises nothing."""
    pages = _pages(wiki_dir)
    path = wiki_dir / INDEX
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    leftover = []
    if guide is None:
        guide = ""
        if text:
            if START in text or END in text:
                guide, _, _ = _zone_and_guide(text)  # broken anchors raise here, file left alone
            else:
                guide = _guide_of_legacy(text)
                leftover = [h for h in re.findall(r"^## .*", text, re.M) if h != "## 阅读指引"]
    zone = _auto_index(pages, entity_types, language)
    written = f"{guide}\n\n{START}\n{zone}{END}\n" if guide else f"{START}\n{zone}{END}\n"
    already = text == written
    if not already:
        path.write_text(written, encoding="utf-8", newline="\n")
    counted = {}
    for etype, paths in _entities(pages, entity_types).items():
        for entry in paths:
            counted[entry] = f"entities/{etype or '其他'}"
    for folder in GROUPS:
        for slug, page in _by_document(pages, folder).items():
            counted[page] = f"{folder}/{slug}"
    return {"written": not already, "entries": counted, "guide": guide,
            "pages": len(pages), "leftover": leftover,
            "migrated": bool(text and START not in text and END not in text)}


def _guide_of_legacy(text: str) -> str:
    """The guide of an index from before the anchors: the reading guide as it stood, up to the
    next second-level heading; nothing else of the old file carries over, and the caller's report
    says so."""
    lines = text.splitlines()
    kept, in_guide = [], False
    for line in lines:
        if line.strip() == "## 阅读指引":
            in_guide = True
            kept.append(line)
            continue
        if in_guide and line.startswith("## "):
            break
        if in_guide:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept)


__all__ = ["END", "INDEX", "START", "guide_of", "rebuild_index"]
