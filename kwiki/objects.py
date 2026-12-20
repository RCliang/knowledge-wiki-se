"""The corpus as content-addressed objects: a document's bytes, hashed, kept once under their
hash's name — the same content never stored twice, any run that took the same document in
pointing at the same object.

The objects are immutable: an object's name is the digest of what it holds, so writing what
already exists writes nothing, and what exists under a name is what the name says. A run keeps a
corpus manifest — each document's slug, digest, size and the source metadata it came by — which
is the run's own record of what it took in. A digest is reused only across a reliable sync
boundary: a caller who remembers a document's digest re-reads the document and verifies before
trusting the memory, for a file outside may have changed while nobody watched.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
MANIFEST = "corpus_manifest.json"


def digest_of(text: str) -> str:
    """The content's SHA-256, as the object's name: what it holds, said in one string."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def store(text: str, objects: Path) -> tuple:
    """Keeps a document's content as an object: written once under its digest, never rewritten —
    the same content is the same object, whatever run brought it. Returns (digest, path)."""
    objects = Path(objects)
    objects.mkdir(parents=True, exist_ok=True)
    digest = digest_of(text)
    path = objects / (digest + ".txt")
    if not path.exists():  # immutable: present means the same bytes, for the name says so
        temporary = path.with_suffix(".tmp")
        temporary.write_text(text, encoding="utf-8", newline="")
        temporary.replace(path)
    return digest, path


def verify(path: Path, recorded: str) -> bool:
    """Whether a document still holds what a record says it held: the file re-read, its digest
    taken again. A record across a sync boundary is trusted only after this says yes — the world
    outside may have changed a file while nobody watched."""
    try:
        return digest_of(Path(path).read_text(encoding="utf-8")) == recorded
    except OSError:
        return False


def manifest(docs_dir: Path, objects: Path, sources: dict | None = None) -> list:
    """The run's corpus manifest, written as the documents are taken in: each one's slug, digest,
    size and the source metadata it came by, with its content kept as an object under the
    digest. A document without a source metadata entry names none — the manifest says what is
    known, never what is guessed."""
    sources = sources or {}
    entries = []
    for path in sorted(Path(docs_dir).glob("*.txt")):
        slug = path.stem
        if not SLUG.match(slug):
            continue
        text = path.read_text(encoding="utf-8")
        digest, _ = store(text, objects)
        entries.append({"slug": slug, "hash": digest, "size": len(text.encode("utf-8")),
                       "source": sources.get(slug)})
    return entries


def write_manifest(run_dir: Path, entries: list) -> Path:
    """The manifest kept with the run: what this run took in, as its own record."""
    path = Path(run_dir) / MANIFEST
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8",
                    newline="\n")
    return path


def read_manifest(run_dir: Path) -> list:
    """A run's manifest read back — the record of what it took in."""
    path = Path(run_dir) / MANIFEST
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def text_of(entry: dict, objects: Path) -> str:
    """A manifest entry's content, read through the object it names — the run's record and the
    object store together standing in for the file the document came by."""
    return (Path(objects) / (entry["hash"] + ".txt")).read_text(encoding="utf-8")


def materialize(entries: list, objects: Path, target: Path) -> dict:
    """Places each manifest entry's content at `target/<slug>.txt` — the path every reader of a
    run's corpus has always read, so nothing downstream changes. The content comes from the
    immutable object store, never linked from a mutable source: a hard link is used when the
    object and the target share a filesystem and the platform allows it, a copy when they do not
    or it will not — a cross-device or a permission is a fallback, never a failure. The reader
    holds the contract: it does not write in place; a modification makes a new object and
    replaces the path, for a link into the store would carry a write straight into the object."""
    objects, target = Path(objects), Path(target)
    target.mkdir(parents=True, exist_ok=True)
    report = {"linked": [], "copied": []}
    for entry in entries:
        source = objects / (entry["hash"] + ".txt")
        placed = target / (entry["slug"] + ".txt")
        try:
            os.link(source, placed)
            report["linked"].append(entry["slug"])
        except OSError:  # cross-device, unsupported, or not permitted: a copy, as good as a link
            shutil.copyfile(source, placed)
            report["copied"].append(entry["slug"])
    return report


def check_placed(target: Path, entries: list) -> list:
    """Whether every placed file still says what its entry says — and whether the objects behind
    them do too, for a write through a link lands in the object itself. Problems are named; the
    caller refuses to publish on any of them."""
    problems = []
    for entry in entries:
        placed = Path(target) / (entry["slug"] + ".txt")
        if not placed.is_file():
            problems.append(f"{entry['slug']} 的语料文件缺失")
            continue
        if digest_of(placed.read_text(encoding="utf-8")) != entry["hash"]:
            problems.append(f"{entry['slug']} 的语料与清单不符：校验失败，禁止发布")
    return problems


def hashes_of_run(run_dir: Path) -> list:
    """The object digests a run's corpus stands on: from its manifest when it wrote one, and from
    its full snapshot's own files when it did not — the runs from before the store, still readable,
    their objects not yet named but their content as good as ever. Compatibility is read first:
    the old way keeps working while the manifests come in one run at a time."""
    run_dir = Path(run_dir)
    entries = read_manifest(run_dir)
    if entries:
        return [entry["hash"] for entry in entries]
    docs = run_dir / "stage" / "data_room" / "docs"
    if not docs.is_dir():
        return []
    return [digest_of(path.read_text(encoding="utf-8")) for path in sorted(docs.glob("*.txt"))]


def referenced(published_run: Path | None, runs_dir: Path, *, retention: int,
               resumable: list = (), extra: set = ()) -> set:
    """The union of the digests every standing thing needs, before anything is taken away: the
    published corpus, the runs still held by retention, the runs a resume could pick up, and
    whatever else the caller holds — the versions a rollback could reach. What this names stays;
    the sweep may take only what it does not."""
    keep: set = set(extra or ())
    if published_run is not None:
        keep.update(hashes_of_run(published_run))
    runs_dir = Path(runs_dir)
    if runs_dir.is_dir():
        held = sorted((p for p in runs_dir.iterdir() if p.is_dir()),
                      key=lambda p: p.stat().st_mtime, reverse=True)[:max(0, retention)]
        for run in held:
            keep.update(hashes_of_run(run))
    for run in resumable or ():
        keep.update(hashes_of_run(run))
    return keep


def sweep(objects: Path, keep: set) -> dict:
    """Takes away the objects nothing standing needs — and only those: an object any reference
    names is left exactly where it is, however old it looks. Returns what went and what stayed."""
    objects = Path(objects)
    if not objects.is_dir():
        return {"removed": [], "kept": 0}
    removed, kept = [], 0
    for path in sorted(objects.glob("*.txt")):
        if path.stem in keep:
            kept += 1
            continue
        path.unlink()
        removed.append(path.stem)
    return {"removed": removed, "kept": kept}


__all__ = ["MANIFEST", "check_placed", "digest_of", "hashes_of_run", "manifest", "materialize",
           "read_manifest", "referenced", "store", "sweep", "text_of", "verify",
           "write_manifest"]
