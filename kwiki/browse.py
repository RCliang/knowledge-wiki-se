"""Read model shared by page, graph, and query citations."""
import re
from collections import defaultdict
from pathlib import Path

import yaml

from . import lint, worktree
from .incremental import CITATION

SEARCH_LINE_LIMIT = 200  # matching lines returned by a search
SEARCH_PER_PAGE = 5  # of them per page


def sources(text, manifest, run_id=None):
    by_slug = {v["doc_slug"]: v for v in manifest.values()}
    result = []
    for slug in dict.fromkeys(CITATION.findall(text)):
        meta = by_slug.get(slug) or by_slug.get(re.sub(r"-part\d+$", "", slug)) or {}
        result.append({"doc_slug": meta.get("doc_slug", slug), "title": meta.get("title", slug),
                       "url": meta.get("url"), "revision_id": meta.get("revision_id"), "run_id": run_id})
    return result


def links(text):
    return sorted({s.strip() for s in lint.WIKILINK.findall(text)})


def frontmatter(text):
    match = re.match(r"^---[ \t]*\r?\n(.*?)^---[ \t]*\r?$", text, re.M | re.S)
    if match:
        try:
            data = yaml.safe_load(match[1])
            if isinstance(data, dict):
                return data
        except yaml.YAMLError:
            pass
    return lint.frontmatter_of(text)


def page(files, path, manifest, run_id=None):
    text = files[path]
    return {"path": path, "markdown": text, "frontmatter": frontmatter(text), "outlinks": links(text),
            "backlinks": [p for p, body in files.items() if p != path and Path(path).stem in links(body)],
            "conflicts": [line.strip() for line in text.splitlines() if "CONFLICT:" in line],
            "sources": sources(text, manifest, run_id)}


def conflicts(files, manifest, run_id=None):
    items = []
    for path, body in sorted(files.items()):
        if path in ("SKILL.md", "_schema.md", "_index.md"):
            continue  # the index's own copies are no second evidence of a conflict: the zone is
            # generated, the guide is navigation — neither is a page that quarrels
        for idx, raw in enumerate(body.splitlines(), 1):
            if "CONFLICT:" in raw:
                line = raw.strip().lstrip("-* ").strip()
                items.append({
                    "path": path,
                    "slug": Path(path).stem,
                    "entity_type": lint.entity_type_of(body) or None,
                    "line": idx,
                    "text": line,
                    "sources": sources(line, manifest, run_id),
                })
    return {"count": len(items), "items": items, "escalations": files.get("escalations.md", "")}


def tree(files):
    groups = defaultdict(list)
    for path, body in files.items():
        meta = lint.frontmatter_of(body)
        groups[path.partition("/")[0] if "/" in path else "root"].append({
            "path": path, "slug": Path(path).stem, "entity_type": lint.entity_type_of(body) or None,
            "name": meta.get("name") or Path(path).stem, "aliases": lint.alias_list(meta.get("aliases", "")),
            "description": meta.get("description", "")})
    return {"count": len(files), "groups": [{"name": name, "count": len(items), "pages": items}
                                            for name, items in groups.items()]}


def revision(wiki_dir: Path) -> str:
    """What the published wiki currently holds: its commit, or for a wiki without Git a fingerprint of
    its files. It changes whenever the wiki does, so a reader can tell whether what it has is current."""
    wiki_dir = Path(wiki_dir)
    if (wiki_dir / ".git").exists():
        try:
            return "git:" + worktree.git(wiki_dir, "rev-parse", "HEAD")
        except ValueError:  # a repository that has no commit yet
            pass
    stamps = [p.stat().st_mtime_ns for p in wiki_dir.rglob("*.md")
              if not any(part.startswith(".") for part in p.relative_to(wiki_dir).parts)] if wiki_dir.is_dir() else []
    return f"files:{len(stamps)}:{max(stamps, default=0)}"


def frontmatter_end(body: str) -> int:
    """The last line of the leading frontmatter block, or 0 when there is none."""
    lines = body.splitlines()
    if not lines or lines[0].strip() != "---":
        return 0
    for number, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            return number
    return 0


def search(files, query, limit=SEARCH_LINE_LIMIT, per_page=SEARCH_PER_PAGE):
    """The pages and lines that hold every word of `query`, for the search box. `pages` lists each page
    with a match anywhere, its path and frontmatter included. `hits` are matching lines of the page
    body, which is what the page shows, with their line numbers: at most `per_page` per page and
    `limit` in all, `truncated` saying whether that cut anything."""
    terms = [word for word in re.split(r"\s+", query.strip().casefold()) if word]
    pages, hits, truncated = [], [], False
    if not terms:
        return {"pages": [], "hits": [], "truncated": False}
    for path, body in sorted(files.items()):
        matched = all(term in path.casefold() for term in terms)
        last_meta, shown = frontmatter_end(body), 0
        for number, line in enumerate(body.splitlines(), 1):
            if not all(term in line.casefold() for term in terms):
                continue
            matched = True
            if number <= last_meta or shown >= per_page:
                continue
            if len(hits) >= limit:
                truncated = True
                break
            hits.append({"path": path, "line": number, "text": line.strip()[:300]})
            shown += 1
        if matched:
            pages.append(path)
    return {"pages": pages, "hits": hits, "truncated": truncated}


def graph(files, center, hops, entity_type):
    by_slug = defaultdict(list)
    nodes = {}
    for path, body in files.items():
        kind = lint.entity_type_of(body)
        if not entity_type or entity_type == kind:
            nodes[path] = {"id": path, "slug": Path(path).stem, "entity_type": kind or None}
            by_slug[Path(path).stem].append(path)
    edges = {(p, dest) for p in nodes for slug in links(files[p])
             for dest in (by_slug.get(slug, []) if "entities/"+slug+".md" not in nodes else ["entities/"+slug+".md"])}
    selected = set(nodes)
    if center:
        selected = {center} if center in nodes else set(by_slug.get(center, []))
        for _ in range(hops):
            selected |= {v for pair in edges if selected.intersection(pair) for v in pair}
    return {"nodes": [nodes[p] for p in sorted(selected)],
            "edges": [{"source": a, "target": b} for a, b in sorted(edges) if a in selected and b in selected]}
