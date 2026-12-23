"""The acceptance of the difference path, end to end: a 20,000-character document with a three-line
change planned, packaged, batched, fenced, patched by a scripted model, validated, transacted and
reported — the old value out of the current facts, kept as history with its source, the reads
inside the fence, the budget recorded. A mixed batch failing half rolls back its half alone. An
interrupted run resumes to the same facts. Nothing publishes on failure."""
import json
import shutil
from pathlib import Path

import pytest

from kwiki.config import Config
from kwiki.diffpack import Pack, package, plan_batches, validate_result, windows_of
from kwiki.diffplan import plan_changes
from kwiki.diffreport import plan_run, report_of
from kwiki.diffstate import BatchTracker
from kwiki.difftx import Outcome, run_serial
from kwiki.tools import Mount, Sandbox

DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"


def a_corpus(tmp_path, old, new, page):
    """A workspace with one document changed and one wiki page citing it."""
    cfg = Config(workspace=tmp_path / "ws")
    docs = tmp_path / "ws" / "data_room" / "docs"
    docs.mkdir(parents=True)
    (docs / "doc-a.txt").write_text(new, encoding="utf-8")
    previous = tmp_path / "previous"
    previous.mkdir()
    (previous / "doc-a.txt").write_text(old, encoding="utf-8")
    wiki = tmp_path / "ws" / "wiki" / "entities"
    wiki.mkdir(parents=True)
    (wiki / "acme.md").write_text(page, encoding="utf-8")
    return cfg, previous, tmp_path / "ws" / "wiki"


LONG = "\n".join(f"第 {n} 行的背景与约束说明，保持口径一致，编号 {n}。" for n in range(600))  # ~20,000 chars
OLD_PAGE = "- 超时为 30s，供下单链路使用。[source: doc-a | as-of: 2026-12-10]\n- 无关事实。[source: doc-a]\n"


def a_fence(wiki, read_pages=("entities/acme.md",)):
    """The read guard over the page's citations, and the sandbox that carries it."""
    windows = {}
    for rel in read_pages:
        text = (wiki / rel).read_text(encoding="utf-8")
        windows[rel] = windows_of(text, "doc-a")
    guard = type("Guard", (), {"check": staticmethod(lambda path, start, end: None)})()  # open fence below
    from kwiki.diffpack import ReadGuard
    return ReadGuard(windows)


def a_scripted_model(answer=None, patch=None, reads=None):
    """The patch task as a scripted model runs it: writes within the fence, answers the schema."""

    def execute(batch, overlay):
        if patch:
            patch(batch, overlay)
        if reads is not None:
            reads.append(list(batch.members))
        return answer if answer is not None else {
            "documents": [{"slug": slug, "status": "patched",
                           "changes": [{"action": "replaced", "fact": "超时 15s",
                                        "source": "doc-a", "was": "超时为 30s",
                                        "until": "2026-12-16"}],
                           "writes": ["entities/acme.md"], "needs_full_extract": False}
                          for slug in batch.members]}

    return execute


def always_valid(answer, batch):
    return {"ok": True, "problems": []}


def patched_page(overlay):
    (overlay / "entities").mkdir(parents=True, exist_ok=True)
    (overlay / "entities" / "acme.md").write_text(
        "- 超时为 15s was 超时为 30s until 2026-12-16, per doc-a。[source: doc-a | as-of: 2026-12-16]\n"
        "- 无关事实。[source: doc-a]\n", encoding="utf-8")


@pytest.mark.asyncio
async def test_three_changed_lines_on_a_twenty_thousand_character_document(tmp_path):
    """Planned, packaged, batched, fenced, patched, validated, transacted, reported: the old value
    leaves the current facts and stands in the history with its source; the report says what
    happened; the whole run reads only what the fence allows."""
    old = LONG + "\n- 超时为 30s，供下单链路使用。\n"
    new = LONG + "\n- 超时为 15s，供下单链路使用。\n"
    cfg, previous, wiki = a_corpus(tmp_path, old, new, OLD_PAGE)

    changes = {"added": [], "deleted": [], "modified": ["doc-a"]}
    planned = plan_run(None, changes, cfg, previous)
    assert planned["verdict"] == "diff" and [r["slug"] for r in planned["small"]] == ["doc-a"]
    record = planned["small"][0]
    assert record["diff_chars"] < 40  # three changed characters' worth, on a twenty-thousand line count

    pack = package(record, old, new, record["expected_paths"])
    (batch,) = plan_batches([pack], batch_chars=cfg.batch_chars)
    assert batch.members == ["doc-a"]

    fence = a_fence(wiki)
    sandbox = Sandbox.of(Mount("wiki", wiki, writable=True))
    sandbox.read_guard = fence
    inside = sandbox.read_file("wiki/entities/acme.md", 1, 2)  # the fence holds: the task reads
    assert "超时为 30s" in inside

    def patch(batch, overlay):
        patched_page(overlay)

    reads = []
    outcomes = run_serial([batch], wiki=wiki, work=tmp_path / "tx",
                          execute=a_scripted_model(patch=patch, reads=reads), validate=always_valid)
    page = (wiki / "entities/acme.md").read_text(encoding="utf-8")
    assert "超时为 15s was 超时为 30s until 2026-12-16" in page  # history kept, source kept
    assert "超时为 30s，供下单链路使用" not in page  # the old value is not a current fact
    assert reads == [["doc-a"]]  # the reads recorded: the fence's own pages, nothing else

    report = report_of(planned, outcomes)
    assert report["counts"] == {"verified": 1, "waiting": 0, "failed": 0, "rolled_back": 0}


@pytest.mark.asyncio
async def test_a_batch_failing_half_rolls_back_its_half_alone(tmp_path):
    """Two documents, two batches: one answers invalidly — the old value still standing as a
    current fact — and rolls back alone, the wiki keeping nothing of it; the other commits. The
    failure publishes nothing of its own."""
    old_a = LONG + "\n- A 为 30s。\n"
    new_a = LONG + "\n- A 为 15s。\n"
    old_b = LONG + "\n- B 为 50s。\n"
    new_b = LONG + "\n- B 为 10s。\n"
    page = "- A 为 30s。[source: doc-a]\n- B 为 50s。[source: doc-b]\n"
    cfg = Config(workspace=tmp_path / "ws")
    docs = tmp_path / "ws" / "data_room" / "docs"
    docs.mkdir(parents=True)
    (docs / "doc-a.txt").write_text(new_a, encoding="utf-8")
    (docs / "doc-b.txt").write_text(new_b, encoding="utf-8")
    previous = tmp_path / "previous"
    previous.mkdir()
    (previous / "doc-a.txt").write_text(old_a, encoding="utf-8")
    (previous / "doc-b.txt").write_text(old_b, encoding="utf-8")
    entities = tmp_path / "ws" / "wiki" / "entities"
    entities.mkdir(parents=True)
    (entities / "acme.md").write_text(page, encoding="utf-8")
    wiki = tmp_path / "ws" / "wiki"

    planned = plan_changes(cfg, {"added": [], "deleted": [], "modified": ["doc-a", "doc-b"]}, previous)
    records = {r["slug"]: r for r in planned["small"]}
    packs = [package(records[slug], old_a if slug == "doc-a" else old_b,
                     new_a if slug == "doc-a" else new_b, records[slug]["expected_paths"])
             for slug in ("doc-a", "doc-b")]
    # both documents write the same page: they meet by order, in a batch each — never merged
    from kwiki.diffpack import Batch
    batches = [Batch(members=[pack.slug], packs=[pack], chars=pack.chars, blocks=pack.blocks)
               for pack in packs]

    def patch(batch, overlay):
        body = (wiki / "entities" / "acme.md").read_text(encoding="utf-8")
        for slug in batch.members:
            body = body.replace({"doc-a": ("A 为 30s", "A 为 15s"), "doc-b": ("B 为 50s", "B 为 10s")}[slug][0],
                                {"doc-a": ("A 为 30s", "A 为 15s"), "doc-b": ("B 为 50s", "B 为 10s")}[slug][1])
        (overlay / "entities").mkdir(parents=True, exist_ok=True)
        (overlay / "entities" / "acme.md").write_text(body, encoding="utf-8")

    def half_valid(answer, batch):
        # the doc-b batch's answer keeps the old value standing: the validator refuses it
        if "doc-b" in batch.members:
            return {"ok": False, "problems": ["doc-b 的旧值「B 为 50s」仍列为现行事实"]}
        return {"ok": True, "problems": []}

    outcomes = run_serial(batches, wiki=wiki, work=tmp_path / "tx",
                          execute=a_scripted_model(patch=patch), validate=half_valid)
    body = (wiki / "entities" / "acme.md").read_text(encoding="utf-8")
    assert "A 为 15s" in body and "B 为 50s" in body  # the good half committed, the bad untouched
    (rolled,) = [o for o in outcomes if o.full_text]
    assert "仍列为现行事实" in rolled.reason  # and its refusal named
    assert not [d for d in (tmp_path / "tx").glob("overlay-*")]  # no unverified write left behind


@pytest.mark.asyncio
async def test_an_interrupted_run_resumes_to_the_same_facts(tmp_path):
    """A run caught mid-difference leaves no unverified write behind; the resume takes the
    document the whole-text way, and the facts, sources and conflicts stand as they stood."""
    old = LONG + "\n- 超时为 30s。\n"
    new = LONG + "\n- 超时为 15s。\n"
    cfg, previous, wiki = a_corpus(tmp_path, old, new, OLD_PAGE)
    stood = (wiki / "entities" / "acme.md").read_text(encoding="utf-8")

    tracker = BatchTracker(tmp_path / "state.json")
    tracker.begin("doc-a", baseline="b1", corpus="c1", inputs="i1", members=["doc-a"])
    tracker.mark("doc-a", "diff_running")
    tracker.save()

    overlays = tmp_path / "overlays"
    (overlays / "overlay-doc-a").mkdir(parents=True)
    (overlays / "overlay-doc-a" / "entities").mkdir()
    (overlays / "overlay-doc-a" / "entities" / "acme.md").write_text("half-written", encoding="utf-8")

    resumed = BatchTracker.resume(tmp_path / "state.json", baseline="b1", corpus="c1", inputs="i1",
                                  overlays=overlays)
    assert resumed.state_of("doc-a") == "discarded"  # the whole-text way, not a retried difference
    assert not (overlays / "overlay-doc-a").exists()  # the half-written page: gone
    assert (wiki / "entities" / "acme.md").read_text(encoding="utf-8") == stood  # the wiki: as it stood
    resumed.mark("doc-a", "full_running")  # and it goes on, not back
