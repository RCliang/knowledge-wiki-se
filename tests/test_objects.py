"""The corpus as content-addressed objects: the same content kept once under its digest, a run's
manifest recording what it took in, and a digest trusted only after the file says so."""
import json

import pytest

from kwiki.objects import (MANIFEST, digest_of, manifest, read_manifest, store, text_of,
                           verify, write_manifest)


def docs(tmp_path, **documents):
    """A data room's docs directory as the test needs it."""
    room = tmp_path / "docs"
    room.mkdir(parents=True, exist_ok=True)
    for slug, text in documents.items():
        (room / (slug + ".txt")).write_text(text, encoding="utf-8")
    return room


def test_the_same_content_is_one_object_whatever_run_brought_it(tmp_path):
    objects = tmp_path / "objects"
    first, path = store("文档内容", objects)
    again, same = store("文档内容", tmp_path / "elsewhere")  # another run's directory entirely
    assert first == again  # the content names the object, not the run
    assert (objects / (first + ".txt")).read_text(encoding="utf-8") == "文档内容"
    # an object present under a name is what the name says: it is never rewritten
    before = (objects / (first + ".txt")).stat().st_mtime_ns
    store("文档内容", objects)
    assert (objects / (first + ".txt")).stat().st_mtime_ns == before
    other, _ = store("另一份内容", objects)
    assert other != first and (objects / (other + ".txt")).exists()


def test_the_manifest_records_what_a_run_took_in(tmp_path):
    room = docs(tmp_path, **{"doc-a": "内容甲", "doc-b": "内容乙", "__odd": "not a slug"})
    objects = tmp_path / "objects"
    entries = manifest(room, objects, sources={"doc-a": {"provider": "feishu", "token": "DocA"}})
    assert [e["slug"] for e in entries] == ["doc-a", "doc-b"]  # the odd name: not a document
    (entry,) = [e for e in entries if e["slug"] == "doc-a"]
    assert entry["hash"] == digest_of("内容甲") and entry["size"] == len("内容甲".encode())
    assert entry["source"] == {"provider": "feishu", "token": "DocA"}
    assert [e for e in entries if e["slug"] == "doc-b"][0]["source"] is None  # said, not guessed

    written = write_manifest(tmp_path / "run-101", entries)
    assert written.name == MANIFEST
    assert read_manifest(tmp_path / "run-101") == entries  # the run's own record, read back
    assert read_manifest(tmp_path / "run-none") == []  # a run with no record: none

    # the entry's content, read through the object it names
    assert text_of(entry, objects) == "内容甲"


def test_a_digest_is_trusted_only_after_the_file_says_so(tmp_path):
    room = docs(tmp_path, **{"doc-a": "旧内容"})
    objects = tmp_path / "objects"
    (entry,) = manifest(room, objects)
    assert verify(room / "doc-a.txt", entry["hash"]) is True  # the record holds: trusted
    (room / "doc-a.txt").write_text("新内容", encoding="utf-8")  # the world changed it outside
    assert verify(room / "doc-a.txt", entry["hash"]) is False  # the record no longer speaks
    assert verify(room / "gone.txt", entry["hash"]) is False  # and a file gone says nothing
