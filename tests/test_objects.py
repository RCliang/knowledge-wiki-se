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


# --- the placed corpus: linked where it can be, copied where it cannot ----------------------------------

from kwiki.objects import check_placed, materialize


def a_run(tmp_path, **documents):
    """A data room, its objects, and a manifest — the inputs a run's corpus is placed from."""
    room = docs(tmp_path, **documents)
    objects = tmp_path / "objects"
    entries = manifest(room, objects)
    return room, objects, entries


def test_the_corpus_lands_where_readers_have_always_read_it(tmp_path):
    room, objects, entries = a_run(tmp_path, **{"doc-a": "内容甲", "doc-b": "内容乙"})
    target = tmp_path / "runs" / "run-101" / "stage" / "data_room" / "docs"
    report = materialize(entries, objects, target)
    # the interface unchanged: the same path, the same content, whatever carried it there
    assert (target / "doc-a.txt").read_text(encoding="utf-8") == "内容甲"
    assert (target / "doc-b.txt").read_text(encoding="utf-8") == "内容乙"
    assert sorted(report["linked"] + report["copied"]) == ["doc-a", "doc-b"]
    # a link lands in the object store, never in the mutable source
    for slug in report["linked"]:
        assert (target / (slug + ".txt")).samefile(objects / (
            next(e["hash"] for e in entries if e["slug"] == slug) + ".txt"))
    for slug in report["copied"]:
        assert not (target / (slug + ".txt")).samefile(room / (slug + ".txt"))


def test_a_link_that_cannot_be_made_falls_back_to_a_copy(tmp_path, monkeypatch):
    room, objects, entries = a_run(tmp_path, **{"doc-a": "内容甲"})
    import kwiki.objects as the_objects
    (real_link, _) = os.link, None

    def refused(source, placed):
        raise OSError("cross-device link")
    monkeypatch.setattr(the_objects.os, "link", refused)
    target = tmp_path / "elsewhere" / "docs"
    report = materialize(entries, objects, target)
    assert report == {"linked": [], "copied": ["doc-a"]}
    assert (target / "doc-a.txt").read_text(encoding="utf-8") == "内容甲"  # as good as a link
    monkeypatch.setattr(the_objects.os, "link", real_link)


import os


def test_a_corpus_that_no_longer_says_what_it_said_refuses_to_publish(tmp_path):
    room, objects, entries = a_run(tmp_path, **{"doc-a": "内容甲"})
    target = tmp_path / "docs"
    materialize(entries, objects, target)
    assert check_placed(target, entries) == []  # as it was placed: clean
    (target / "doc-a.txt").write_text("被改过的内容", encoding="utf-8")
    problems = check_placed(target, entries)
    assert any("校验失败" in p and "doc-a" in p for p in problems)  # the caller refuses to publish
    gone = tmp_path / "empty" / "docs"
    gone.mkdir(parents=True)
    assert check_placed(gone, entries) and all("缺失" in p for p in check_placed(gone, entries))
