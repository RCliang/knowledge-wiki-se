"""Read model shared by page, graph, and query citations."""
import re
from collections import defaultdict
from pathlib import Path

import yaml

from . import lint
from .incremental import CITATION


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
        if path in ("SKILL.md", "_schema.md"):
            continue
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
        groups[path.partition("/")[0] if "/" in path else "root"].append({
            "path": path, "slug": Path(path).stem, "entity_type": lint.entity_type_of(body) or None})
    return {"count": len(files), "groups": [{"name": name, "count": len(items), "pages": items}
                                            for name, items in groups.items()]}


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
