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
import re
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


__all__ = ["MANIFEST", "digest_of", "manifest", "read_manifest", "store", "text_of",
           "verify", "write_manifest"]
