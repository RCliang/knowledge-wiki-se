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


# --- what stays, what goes: the sweep that takes only what nothing needs -------------------------------

from kwiki.objects import hashes_of_run, referenced, sweep


def a_run_with_manifest(tmp_path, name, **documents):
    """A run whose corpus came through the store: its manifest written, its objects placed."""
    room = docs(tmp_path, **documents)
    objects = tmp_path / "objects"
    entries = manifest(room, objects)
    run = tmp_path / "runs" / name
    write_manifest(run, entries)
    return run, {e["hash"] for e in entries}


def a_legacy_run(tmp_path, name, **documents):
    """A run from before the store: a full snapshot of docs, no manifest."""
    run = tmp_path / "runs" / name
    docs_dir = run / "stage" / "data_room" / "docs"
    docs_dir.mkdir(parents=True)
    for slug, text in documents.items():
        (docs_dir / (slug + ".txt")).write_text(text, encoding="utf-8")
    return run, {digest_of(text) for text in documents.values()}


def test_a_manifest_run_names_its_objects_a_legacy_run_its_files(tmp_path):
    modern, hashes = a_run_with_manifest(tmp_path, "run-101", **{"doc-a": "内容甲"})
    assert hashes_of_run(modern) == sorted(hashes)
    legacy, legacy_hashes = a_legacy_run(tmp_path, "run-100", **{"doc-b": "内容乙"})
    assert sorted(hashes_of_run(legacy)) == sorted(legacy_hashes)  # the old way, still readable
    assert hashes_of_run(tmp_path / "runs" / "run-none") == []  # nothing there: nothing named


def test_the_references_cover_everything_standing_before_anything_goes(tmp_path):
    import os
    published, published_hashes = a_run_with_manifest(tmp_path, "run-now", **{"doc-a": "内容甲"})
    retained, retained_hashes = a_legacy_run(tmp_path, "run-kept", **{"doc-b": "内容乙"})
    resumable, resumable_hashes = a_run_with_manifest(tmp_path, "run-waiting", **{"doc-c": "内容丙"})
    rollback, rollback_hashes = a_run_with_manifest(tmp_path, "run-back", **{"doc-d": "内容丁"})
    old, old_hashes = a_legacy_run(tmp_path, "run-old", **{"doc-e": "内容戊"})
    for age, run in enumerate((published, retained, resumable, rollback, old)):
        stamp = 1_000_000 + (5 - age) * 100  # newest first, the old run last
        os.utime(run, (stamp, stamp))

    keep = referenced(published, tmp_path / "runs", retention=3,
                      resumable=[resumable], extra=rollback_hashes)
    # the published, the retained (within the three newest), the resumable, the rollback-able
    assert published_hashes <= keep and retained_hashes <= keep
    assert resumable_hashes <= keep and rollback_hashes <= keep
    # the old run, fifth of five with a retention of three, is outside the window: its
    # references are nobody's to keep, and a sweep over what this names may take them
    assert not old_hashes <= keep


def test_the_sweep_takes_only_what_no_reference_names(tmp_path):
    objects = tmp_path / "objects"
    keep = set()
    for n, text in (("甲", "内容甲"), ("乙", "内容乙"), ("丙", "内容丙")):
        digest, _ = store(text, objects)
        if text != "内容丙":
            keep.add(digest)
    report = sweep(objects, keep)
    (removed,) = report["removed"]
    assert removed == digest_of("内容丙") and report["kept"] == 2
    assert (objects / (digest_of("内容丙") + ".txt")).exists() is False
    assert (objects / (digest_of("内容甲") + ".txt")).exists()  # named by a reference: untouched
    # nothing to take, or nowhere to take it from: the sweep says so and does nothing
    assert sweep(tmp_path / "empty-objects", keep) == {"removed": [], "kept": 0}


# --- the acceptance of the store: what it saves, what survives the sweep --------------------------------

import os
from pathlib import Path


def place_runs(tmp_path, count, shared, changing):
    """`count` runs whose corpora share most of their content, each with one document of its own:
    the shape of a daily-modified library. Each run's corpus placed through the store."""
    objects = tmp_path / "objects"
    runs = []
    for n in range(count):
        room = docs(tmp_path / f"room-{n}", **{"shared": shared, "own": f"{changing} {n}"})
        entries = manifest(room, objects)
        run = tmp_path / "runs" / f"run-{n:02d}"
        write_manifest(run, entries)
        materialize(entries, objects, run / "stage" / "data_room" / "docs")
        runs.append(run)
    return objects, runs


def total_size(folder):
    return sum(p.stat().st_size for p in Path(folder).rglob("*") if p.is_file())


def test_many_runs_of_mostly_the_same_words_store_them_once(tmp_path):
    shared, changing = "同一段被许多运行共享的内容。" * 200, "每次改一点的部分"
    objects, runs = place_runs(tmp_path, 5, shared, changing)
    corpus = len(shared.encode()) + len(changing.encode())
    legacy = 5 * corpus  # five full snapshots, as the runs were kept before the store
    stored = total_size(objects) + 5 * len("每次改一点的部分 0".encode())  # the store + each run's own
    assert stored < legacy / 2  # less than half the space, measured on the same words
    # and every run's corpus reads whole, at the path it always had
    for run in runs:
        assert "同一段被许多运行共享的内容。" in (run / "stage" / "data_room" / "docs" / "shared.txt").read_text(encoding="utf-8")


def test_a_rollback_survives_the_sweep_of_old_runs(tmp_path):
    shared = "回滚版本引用的内容。"
    objects, runs = place_runs(tmp_path, 4, shared, "各自的改动")
    (rollback, (recent, *_)) = runs[0], runs[1:]

    # the old run is the rollback target: its references are named before anything is taken
    keep = referenced(recent, tmp_path / "runs", retention=1, extra=hashes_of_run(rollback))
    sweep(objects, keep)
    # its corpus reads whole after the sweep, through its manifest and the surviving objects
    check_placed(rollback / "stage" / "data_room" / "docs", read_manifest(rollback)) == []
    assert "回滚版本引用的内容。" in (rollback / "stage" / "data_room" / "docs" / "shared.txt").read_text(encoding="utf-8")


def test_a_link_that_falls_back_to_a_copy_is_recoverable_whole(tmp_path, monkeypatch):
    import kwiki.objects as the_objects

    room = docs(tmp_path, **{"doc-a": "内容甲", "doc-b": "内容乙"})
    objects = tmp_path / "objects"
    entries = manifest(room, objects)

    def refused(source, placed):
        raise OSError("hard links not supported here")
    monkeypatch.setattr(the_objects.os, "link", refused)
    target = tmp_path / "docs"
    report = materialize(entries, objects, target)
    assert report["copied"] == ["doc-a", "doc-b"]  # the fallback, whole and readable
    assert check_placed(target, entries) == []

    # a materialization interrupted halfway: what landed is whole, what didn't is named
    partial = tmp_path / "partial"
    partial.mkdir()
    (partial / "doc-a.txt").write_text("内容甲", encoding="utf-8")
    problems = check_placed(partial, entries)
    assert any("doc-b" in p and "缺失" in p for p in problems)
    materialize(entries, objects, partial)  # re-run: the recovery is the same operation
    assert check_placed(partial, entries) == []


def test_a_legacy_snapshot_is_untouched_by_the_store_and_its_sweeps(tmp_path):
    legacy, _ = a_legacy_run(tmp_path, "run-old", **{"doc-b": "旧快照的内容"})
    stood = {p: p.read_bytes() for p in (legacy / "stage" / "data_room" / "docs").glob("*.txt")}

    objects, runs = place_runs(tmp_path, 3, "新内容", "新改动")
    keep = referenced(runs[0], tmp_path / "runs", retention=1, resumable=[legacy])
    sweep(objects, keep)
    # the old run's snapshot: byte for byte as it stood, whatever the store did around it
    assert {p: p.read_bytes() for p in (legacy / "stage" / "data_room" / "docs").glob("*.txt")} == stood
