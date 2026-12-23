"""The plan between the change and the batch: which documents may be applied from their
difference alone, which must be read whole, and why — the four checks of the plan, each refusal
named, nothing guessed."""
import shutil
from pathlib import Path

import pytest

from kwiki.config import Config
from kwiki.diffplan import plan_changes

BIG = "\n".join(f"第 {n} 行背景与约束说明，编号 {n}，保持口径一致。" for n in range(280))  # 6,700+ characters


def a_change(old: str, new: str, tmp_path, previous=None):
    cfg = Config(workspace=tmp_path / "ws")
    (tmp_path / "ws" / "data_room" / "docs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "ws" / "data_room" / "docs" / "doc-a.txt").write_text(new, encoding="utf-8")
    room = previous or (tmp_path / "previous")
    room.mkdir(parents=True, exist_ok=True)
    (room / "doc-a.txt").write_text(old, encoding="utf-8")
    return plan_changes(cfg, {"added": [], "deleted": [], "modified": ["doc-a"]}, room)


def the_one(planned):
    small, full = planned["small"], planned["full"]
    (record,) = small or full
    return record


def test_a_small_change_to_a_large_document_is_admitted(tmp_path):
    record = the_one(a_change(BIG, BIG + "\n超时改为 15s。\n", tmp_path))
    assert record["track"] == "small" and not record["reason"]
    assert record["diff_chars"] < 20 and record["ratio"] < 0.01
    assert record["old_hash"] != record["new_hash"]


def test_a_blank_only_touch_counts_as_nothing(tmp_path):
    # trailing whitespace differs, the words do not: the difference is a format's, not a change
    record = the_one(a_change(BIG + "\n结尾。  \n", BIG + "\n结尾。\n", tmp_path))
    assert record["track"] == "small" and record["diff_chars"] == 0


def test_the_text_checks_refuse_with_their_reasons(tmp_path):
    short = the_one(a_change("短文档。", "短文档，改。", tmp_path))
    assert short["track"] == "full" and short["reason"].startswith("文档不足")

    huge = "\n".join("又加了一行说明，保持口径。  " for _ in range(500))  # ~6,500 characters
    record = the_one(a_change(BIG, BIG + "\n" + huge, tmp_path))
    assert record["track"] == "full" and "超过" in record["reason"] and "字符" in record["reason"]

    # a small document where the change fits the character cap but is a large share of the whole
    thin = "\n".join(f"第 {n} 行的短小说明，附一点口径背景。" for n in range(400))  # ~6,800 characters
    body, tail = thin.splitlines()[:300], thin.splitlines()[300:]
    touched = "\n".join(f"第 {n} 行被整段改写后的文字内容与说明。" for n in range(70))  # ~2,300 together
    record = the_one(a_change("\n".join(body + tail), "\n".join(body) + "\n" + touched, tmp_path))
    assert record["track"] == "full" and "占比" in record["reason"]


def test_the_structure_checks_refuse_what_a_patch_cannot_speak_for(tmp_path):
    re_headed = the_one(a_change(BIG, "## 新章节\n" + BIG, tmp_path))
    assert re_headed["track"] == "full" and "标题" in re_headed["reason"]

    tabled = the_one(a_change(BIG + "\n| a | b |\n| 1 | 2 |\n", BIG + "\n| a | b |\n| 1 | 2 | 3 |\n",
                              tmp_path))
    assert tabled["track"] == "full" and "表格" in tabled["reason"]

    coded = the_one(a_change(BIG + "\n```python\nx = 1\n```\n", BIG + "\n```python\n  x = 1\n```\n",
                             tmp_path))
    assert coded["track"] == "full" and "缩进" in coded["reason"]


def test_the_meanings_are_named_for_verification_never_skipped(tmp_path):
    record = the_one(a_change(BIG, BIG + "\n超时不得超过 15s，鉴权改为必传。\n", tmp_path))
    assert record["track"] == "small"  # a small change, whatever it means
    assert set(record["verify"]) >= {"否定", "权限", "契约"}  # but its meanings are named


def test_a_missing_baseline_sends_everything_whole(tmp_path):
    cfg = Config(workspace=tmp_path / "ws")
    (tmp_path / "ws" / "data_room" / "docs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "ws" / "data_room" / "docs" / "doc-a.txt").write_text(BIG, encoding="utf-8")
    planned = plan_changes(cfg, {"added": [], "deleted": [], "modified": ["doc-a"]}, None)
    record, = planned["full"]
    assert record["reason"] == "基线快照缺失"


def test_the_outside_report_keeps_its_shape(tmp_path):
    planned = a_change(BIG, BIG + "\n一处小改。\n", tmp_path)
    assert planned["added"] == [] and planned["deleted"] == []
    assert planned["modified"] == ["doc-a"]  # the world still hears `modified`
    assert [r["slug"] for r in planned["small"]] == ["doc-a"]  # the pipeline takes the split


def test_the_expected_paths_name_the_pages_the_change_touches(tmp_path):
    wiki = tmp_path / "ws" / "wiki" / "entities"
    wiki.mkdir(parents=True, exist_ok=True)
    (wiki / "acme.md").write_text("- 事实。[source: doc-a]\n", encoding="utf-8")
    (wiki / "other.md").write_text("- 无关事实。[source: doc-b]\n", encoding="utf-8")
    record = the_one(a_change(BIG, BIG + "\n小改。\n", tmp_path))
    assert record["expected_paths"] == ["entities/acme.md"]  # the entity that cites the document


# --- the package a difference travels in ---------------------------------------------------------------

from kwiki.diffpack import Batch, Pack, original_of, package, plan_batches, write_packages


def a_record(slug="doc-a", verify=()):
    return {"slug": slug, "old_hash": "a" * 24, "new_hash": "b" * 24, "verify": list(verify)}


def test_the_package_carries_its_facts_and_its_context(tmp_path):
    old = "\n".join(f"line {n}" for n in range(1, 60))
    new = old.replace("line 12", "line 12 changed").replace("line 48", "line 48 changed")
    record = a_record(verify=["否定", "契约"])
    pack = package(record, old, new, ["entities/acme.md"])
    assert pack.slug == "doc-a" and pack.blocks == 2
    assert "old-hash: " + "a" * 24 in pack.text and "new-hash: " + "b" * 24 in pack.text
    assert "affected: entities/acme.md" in pack.text
    assert "verify: 否定, 契约" in pack.text
    assert "@@" in pack.text and "line 12 changed" in pack.text
    # five lines of context around each block, the difference's own header included
    assert sum(1 for line in pack.text.splitlines() if line.startswith("@@")) == 2
    assert "line 9" in pack.text and "line 15" in pack.text  # the context around the change

    written = write_packages([pack], tmp_path / "changes")
    assert (tmp_path / "changes" / "doc-a.diff").read_text(encoding="utf-8") == pack.text
    assert written["doc-a"].name == "doc-a.diff"


def test_the_batch_counts_the_whole_task_and_never_splits_a_document():
    def sized(slug, chars, blocks=1):
        return Pack(slug=slug, text="x" * chars, chars=chars, blocks=blocks,
                    old_hash="a", new_hash="b", affected=[])

    smalls = [sized("doc-a", 800), sized("doc-b", 900), sized("doc-c", 700)]
    batches = plan_batches(smalls, batch_chars=6_000, instruction_chars=1_000, reserve_chars=1_000)
    # the room is 6,000 - 1,000 - 1,000 = 4,000: a+b fit (1,700), c follows
    assert [b.members for b in batches] in ([["doc-a", "doc-b", "doc-c"]], [["doc-a", "doc-b"], ["doc-c"]])
    first = batches[0]
    assert first.chars == sum(p.chars for p in first.packs) + 1_000 + 1_000  # the whole task
    assert all(b.reason for b in batches)  # every break says why

    # a document too large for any batch stands alone, whole — never truncated
    huge = sized("doc-huge", 9_000, blocks=7)
    batches = plan_batches([sized("doc-a", 800), huge, sized("doc-c", 700)],
                           batch_chars=6_000, instruction_chars=1_000, reserve_chars=1_000)
    alone = [b for b in batches if b.members == ["doc-huge"]]
    (solo,) = alone
    assert solo.blocks == 7 and "单独成批" in solo.reason
    assert huge.text in [p.text for b in batches for p in b.packs if b.members == ["doc-huge"]]


def test_the_part_slices_map_back_to_their_documents():
    assert original_of("doc-a.part2") == "doc-a"
    assert original_of("doc-a.part12") == "doc-a"
    assert original_of("doc-a") == "doc-a"
    assert original_of("doc-a.part2.txt") == "doc-a.part2.txt"  # only the tail counts


# --- the fence around a diff task's reads --------------------------------------------------------------

from kwiki.diffpack import BeyondWindow, ReadGuard, windows_of
from kwiki.tools import Mount, Sandbox, ToolError


def a_page(cite_at, length=200):
    lines = [f"第 {n} 行的普通内容。" for n in range(1, length + 1)]
    lines[cite_at - 1] = f"- 引用行。[source: doc-a | as-of: 2026-12-16]"
    return "\n".join(lines)


def test_the_windows_reach_fifty_lines_around_each_citation():
    page = a_page(cite_at=100)
    windows = windows_of(page, "doc-a")
    (low, high), = windows
    assert (low, high) == (50, 150)  # fifty above and below the cited line
    assert windows_of(page, "doc-b") == []  # a page that never cites it has no window
    two = windows_of(a_page(cite_at=100).replace(
        "第 20 行的普通内容。", "- 又一引用。[source: doc-a]"), "doc-a")
    assert two == [(1, 70), (50, 150)]  # two citations: clamped at the page's start, and the later one


def test_the_guard_refuses_what_the_reach_does_not_cover():
    guard = ReadGuard({"entities/acme.md": windows_of(a_page(cite_at=100), "doc-a")})
    assert guard.allows("entities/acme.md", 60, 140)   # inside the window
    assert guard.allows("entities/acme.md", 50, 150)   # the whole window
    assert not guard.allows("entities/acme.md", 49, 60)  # one line above the reach
    assert not guard.allows("entities/acme.md", 100, 200)  # reaching past the end
    assert not guard.allows("entities/other.md", 1, 10)  # a page with no window at all
    with pytest.raises(BeyondWindow, match="降级"):
        guard.check("entities/acme.md", 1, 200)  # a whole-page read: refused, degraded


def test_the_tool_layer_enforces_the_fence(tmp_path):
    page = a_page(cite_at=100)
    (tmp_path / "entities").mkdir(parents=True)
    (tmp_path / "entities" / "acme.md").write_text(page, encoding="utf-8")
    guard = ReadGuard({"entities/acme.md": windows_of(page, "doc-a")})
    sandbox = Sandbox.of(Mount("wiki", tmp_path, writable=True))
    sandbox.read_guard = guard
    inside = sandbox.read_file("wiki/entities/acme.md", 90, 110)
    assert "引用行" in inside  # within the reach: read as usual
    with pytest.raises(BeyondWindow, match="降级"):
        sandbox.read_file("wiki/entities/acme.md", 1, 200)  # the whole page: refused, degraded
    sandbox.read_guard = None
    assert "第 1 行" in sandbox.read_file("wiki/entities/acme.md", 1, 5)  # no fence: as before


def test_the_patch_prompt_loads_and_says_what_it_must():
    from kwiki import prompts
    text = prompts.load("incremental_diff_patch")
    for said in ("was", "until", "CONFLICT", "needs_full_extract", "50 行", "拼回整篇"):
        assert said in text  # the evolution format, the contradiction rule, the degradation, the fence


# --- the model's answer, checked against what it was given ---------------------------------------------

from kwiki.diffpack import Pack, plan_batches, validate_result
from kwiki.diffplan import _digest


def checked(tmp_path, answer, batch_members=("doc-a",), pages=None, hashes=None):
    (tmp_path / "docs").mkdir(exist_ok=True)
    for slug in ("doc-a", "doc-b", "other"):
        (tmp_path / "docs" / f"{slug}.txt").write_text("body", encoding="utf-8")  # no newline: the digest is of just this
    packs = [Pack(slug=slug, text="x", chars=1, blocks=1, old_hash="a" * 24,
                  new_hash=(hashes or {}).get(slug, _digest("body")), affected=["entities/acme.md"])
             for slug in batch_members]
    (batch,) = plan_batches(packs, batch_chars=10_000, instruction_chars=1, reserve_chars=1)
    records = {pack.slug: {"expected_paths": ["entities/acme.md"], "new_hash": pack.new_hash}
               for pack in packs}
    return validate_result(answer, batch, records, doc_dir=tmp_path / "docs", pages=pages or {})


def a_good_answer(slug="doc-a"):
    return {"documents": [{"slug": slug, "status": "patched",
                           "changes": [{"action": "replaced", "fact": "超时 15s",
                                        "source": "doc-a", "was": "超时 30s", "until": "2026-12-16"}],
                           "writes": ["entities/acme.md"], "needs_full_extract": False}]}


def test_a_good_answer_passes_whole(tmp_path):
    pages = {"entities/acme.md": "- 超时 15s was 超时 30s until 2026-12-16, per doc-a。[source: doc-a]"}
    report = checked(tmp_path, a_good_answer(), pages=pages)
    assert report["ok"] and report["problems"] == []


def test_an_answer_that_misses_or_invents_its_input_is_refused(tmp_path):
    missed = checked(tmp_path, {"documents": []})
    assert "doc-a 未作答：输入未覆盖" in missed["problems"]
    invented = checked(tmp_path, {"documents": [{"slug": "doc-b", "status": "patched",
                                                 "changes": [], "writes": [],
                                                 "needs_full_extract": False}]})
    assert "doc-b 不在本批输入中" in invented["problems"]


def test_a_status_that_cannot_be_or_a_write_beyond_the_plan_is_a_problem(tmp_path):
    bad_status = checked(tmp_path, {"documents": [{"slug": "doc-a", "status": "done",
                                                   "changes": [], "writes": [],
                                                   "needs_full_extract": False}]})
    assert any("不是合法值" in p for p in bad_status["problems"])
    both = checked(tmp_path, {"documents": [{"slug": "doc-a", "status": "patched",
                                             "changes": [], "writes": [],
                                             "needs_full_extract": True}]})
    assert any("却又要求全文" in p for p in both["problems"])
    stray = checked(tmp_path, {"documents": [{"slug": "doc-a", "status": "patched",
                                              "changes": [], "writes": ["entities/elsewhere.md"],
                                              "needs_full_extract": False}]})
    assert any("计划外的路径" in p for p in stray["problems"])


def test_a_document_that_changed_after_packaging_is_caught(tmp_path):
    answer = a_good_answer()
    report = checked(tmp_path, answer, hashes={"doc-a": "0" * 24})
    assert any("哈希不一致" in p for p in report["problems"])


def test_a_source_that_does_not_exist_is_a_problem(tmp_path):
    answer = a_good_answer()
    answer["documents"][0]["changes"][0]["source"] = "no-such-doc"
    report = checked(tmp_path, answer)
    assert any("不存在的来源" in p for p in report["problems"])


def test_an_old_value_still_standing_as_current_is_the_refusal_it_deserves(tmp_path):
    standing = {"entities/acme.md": "- 超时 30s。  [source: doc-a]"}  # the old value, bare
    report = checked(tmp_path, a_good_answer(), pages=standing)
    assert any("仍列为现行事实" in p for p in report["problems"])
    kept = {"entities/acme.md": "- 超时 15s was 超时 30s until 2026-12-16。[source: doc-a]"}
    report = checked(tmp_path, a_good_answer(), pages=kept)
    assert report["ok"]  # kept as history, as the plan asks: not a current fact


# --- the batches as transactions: either order, the same current facts ---------------------------------

from kwiki.diffpack import Pack
from kwiki.difftx import commit_overlay, discard, run_serial


def ab_batches():
    def one(slug):
        pack = Pack(slug=slug, text="x", chars=1, blocks=1, old_hash="a", new_hash="b",
                    affected=["entities/acme.md"])
        return Batch(members=[slug], packs=[pack], chars=1, blocks=1)
    return one("doc-a"), one("doc-b")


def a_scripted_patch(changes, wiki):
    """The task as a scripted model runs it: reads the page as it stands (the prior batch's
    verified result included — that is the transaction's own guarantee), rewrites its own value,
    keeps everyone else's, the old value kept as history in the was-until form."""

    def execute(batch, overlay):
        page = (wiki / "entities" / "acme.md").read_text(encoding="utf-8")
        for slug in batch.members:
            old, new = changes[slug]
            page = page.replace(f"{old} [source: {slug}]",
                                f"{new} was {old} until 2026-12-16 [source: {slug}]")
        (overlay / "entities").mkdir(parents=True, exist_ok=True)
        (overlay / "entities" / "acme.md").write_text(page, encoding="utf-8")
        return {"documents": [{"slug": slug, "status": "patched", "changes": [], "writes": [],
                               "needs_full_extract": False} for slug in batch.members]}

    return execute


def always_valid(answer, batch):
    return {"ok": True, "problems": []}


def refusing(answer, batch):
    return {"ok": False, "problems": ["旧值仍列为现行事实"]}


THE_WIKI = {}


def build_ab(tmp_path):
    wiki = tmp_path / "wiki"
    (wiki / "entities").mkdir(parents=True)
    (wiki / "entities" / "acme.md").write_text(
        "- A 为 30s [source: doc-a]\n- B 为 50s [source: doc-b]\n", encoding="utf-8")
    THE_WIKI.clear()
    THE_WIKI["entities/acme.md"] = (wiki / "entities" / "acme.md").read_text(encoding="utf-8")
    return wiki


def run_ab(wiki, order, changes, validate=always_valid, work=None):
    first, second = ab_batches()
    batches = {"doc-a": first, "doc-b": second}
    picked = [batches[slug] for slug in order]
    return run_serial(picked, wiki=wiki, work=work or (wiki.parent / "tx"),
                      execute=a_scripted_patch(changes, wiki), validate=validate)


AB = {"doc-a": ("A 为 30s", "A 为 15s"), "doc-b": ("B 为 50s", "B 为 10s")}


def test_two_batches_in_either_order_leave_the_same_current_facts(tmp_path):
    for order in (("doc-a", "doc-b"), ("doc-b", "doc-a")):
        wiki = build_ab(tmp_path / ("-".join(order)))
        outcomes = run_ab(wiki, order, AB, work=tmp_path / f"tx-{'-'.join(order)}")
        page = (wiki / "entities" / "acme.md").read_text(encoding="utf-8")
        # the current facts, either way: A 15s and B 10s — and nothing of the old bare values
        assert "A 为 15s" in page and "B 为 10s" in page
        assert "A 为 30s [source: doc-a]" not in page and "B 为 50s [source: doc-b]" not in page
        # the old values appear only as history, in the was-until form, with their sources
        assert "A 为 15s was A 为 30s until 2026-12-16 [source: doc-a]" in page
        assert "B 为 10s was B 为 50s until 2026-12-16 [source: doc-b]" in page
        assert all(not o.full_text for o in outcomes)
        assert all(o.committed == ["entities/acme.md"] for o in outcomes)


def test_a_failed_batch_rolls_back_whole_and_goes_to_the_full_text(tmp_path):
    wiki = build_ab(tmp_path)
    outcomes = run_ab(wiki, ("doc-a", "doc-b"), AB, validate=refusing,
                      work=tmp_path / "tx")
    assert all(o.full_text for o in outcomes)
    assert (wiki / "entities" / "acme.md").read_text(encoding="utf-8") == THE_WIKI["entities/acme.md"]
    # the wiki stands exactly as it did: the overlays were discarded whole
    assert not any((tmp_path / "tx").glob("overlay-*"))


def test_an_overlay_commits_whole_and_deletes_only_what_is_named(tmp_path):
    wiki = tmp_path / "wiki"
    (wiki / "entities").mkdir(parents=True)
    (wiki / "entities" / "kept.md").write_text("kept\n", encoding="utf-8")
    (wiki / "metrics" / "gone.md").write_text("gone\n") if (wiki / "metrics").mkdir() is None else None
    overlay = tmp_path / "overlay"
    (overlay / "entities").mkdir(parents=True)
    (overlay / "entities" / "kept.md").write_text("kept anew\n", encoding="utf-8")
    written, deleted = commit_overlay(wiki, overlay, deletions=["metrics/gone.md"])
    assert written == ["entities/kept.md"] and deleted == ["metrics/gone.md"]
    assert (wiki / "entities" / "kept.md").read_text(encoding="utf-8") == "kept anew\n"
    assert not (wiki / "metrics" / "gone.md").exists()  # deleted by name, whole
    # a file absent from the overlay is untouched: absence is not deletion
    discard(overlay)


# --- the states, and what a resume does with what a crash left -----------------------------------------

from kwiki.diffstate import BatchTracker, IllegalMove


def a_tracker(tmp_path, name="doc-a", baseline="b1", corpus="c1", inputs="i1"):
    tracker = BatchTracker(tmp_path / "diff-state.json")
    tracker.begin(name, baseline=baseline, corpus=corpus, inputs=inputs, members=[name])
    return tracker


def test_the_machine_moves_as_the_plan_draws_it(tmp_path):
    tracker = a_tracker(tmp_path)
    happy = ("diff_running", "diff_validated", "staged")
    for state in happy:
        tracker.mark("doc-a", state)
    rolled = a_tracker(tmp_path / "again.json", name="doc-b")
    rolled.mark("doc-b", "diff_running")
    rolled.mark("doc-b", "discarded")  # a failure, or a validated turn sent back
    rolled.mark("doc-b", "full_running")
    rolled.mark("doc-b", "full_validated")
    rolled.mark("doc-b", "staged")
    with pytest.raises(IllegalMove):
        rolled.mark("doc-b", "diff_running")  # rolled back: never the difference again
    dead = a_tracker(tmp_path / "dead.json", name="doc-c")
    dead.mark("doc-c", "diff_running")
    dead.mark("doc-c", "failed")  # the work itself died
    with pytest.raises(IllegalMove):
        dead.mark("doc-c", "staged")  # and stays dead


def test_the_record_survives_the_crash_and_the_cancellation(tmp_path):
    tracker = a_tracker(tmp_path)
    tracker.mark("doc-a", "diff_running")
    tracker.mark("doc-a", "diff_validated", writes=["entities/acme.md"], verified=True)
    tracker.save()
    # a cancellation keeps the record where it is: nothing retries, nothing is lost
    again = BatchTracker.load(tmp_path / "diff-state.json")
    assert again.state_of("doc-a") == "diff_validated"


def test_a_resume_discards_the_unverified_and_refuses_the_stale(tmp_path):
    tracker = BatchTracker(tmp_path / "diff-state.json")
    tracker.begin("mid-flight", baseline="b1", corpus="c1", inputs="i1", members=["x"])
    tracker.begin("verified", baseline="b1", corpus="c1", inputs="i1", members=["y"])
    tracker.begin("stale", baseline="b0", corpus="c1", inputs="i1", members=["z"])  # older baseline
    tracker.mark("mid-flight", "diff_running")
    tracker.mark("verified", "diff_running")
    tracker.mark("verified", "diff_validated", writes=["entities/acme.md"], verified=True)
    tracker.mark("stale", "diff_running")
    tracker.mark("stale", "diff_validated", writes=["entities/old.md"], verified=True)
    tracker.save()

    overlays = tmp_path / "overlays"
    (overlays / "overlay-mid-flight").mkdir(parents=True)
    (overlays / "overlay-mid-flight" / "temp.md").write_text("unverified", encoding="utf-8")
    resumed = BatchTracker.resume(tmp_path / "diff-state.json", baseline="b1", corpus="c1",
                                  inputs="i1", overlays=overlays)
    assert resumed.state_of("mid-flight") == "discarded"  # unverified: whole-text path
    assert not (overlays / "overlay-mid-flight").exists()  # its temporary writes, discarded
    assert resumed.batches["mid-flight"]["rollbacks"] == 1
    assert resumed.state_of("verified") == "diff_validated"  # standing on the same ground: kept
    assert resumed.state_of("stale") == "discarded"  # the ground moved: refused, not reused
    assert "拒绝复用" in resumed.batches["stale"]["reason"]
    # a rolled-back batch resumes onto the full-text path, never the difference again
    resumed.mark("mid-flight", "full_running")


def test_the_counts_tell_the_four_tallies_apart(tmp_path):
    tracker = BatchTracker(tmp_path / "state.json")
    for name, state in (("kept", "diff_validated"), ("waiting", "diff_running"),
                        ("dead", "failed"), ("rolled", "discarded")):
        tracker.begin(name, baseline="b", corpus="c", inputs="i", members=[name])
        tracker.mark(name, "diff_running")
        if state != "diff_running":
            tracker.mark(name, state)
    tracker.begin("untouched", baseline="b", corpus="c", inputs="i", members=["u"])
    counts = tracker.counts()
    assert counts["verified"] == 1 and counts["waiting"] == 1 and counts["failed"] == 1
    assert counts["rolled_back"] == 1  # discarded — never counted as a success


# --- the plan a run is made from, and the report it leaves ---------------------------------------------

from kwiki.diffreport import carry_over, comparison_report, plan_run, report_of
from kwiki.diffstate import BatchTracker
from kwiki.difftx import Outcome


def a_last_run(tmp_path, states):
    """A tracker with the last run's ending states, each walked to its state the machine's way."""
    tracker = BatchTracker(tmp_path / "last.json")
    for name, state in states.items():
        tracker.begin(name, baseline="b", corpus="c", inputs="i", members=[name])
        if state == "staged":  # the whole happy way
            tracker.mark(name, "diff_running")
            tracker.mark(name, "diff_validated")
            tracker.mark(name, "staged")
        elif state == "diff_validated":
            tracker.mark(name, "diff_running")
            tracker.mark(name, "diff_validated")
        elif state == "full_validated":
            tracker.mark(name, "diff_running")
            tracker.mark(name, "discarded")
            tracker.mark(name, "full_running")
            tracker.mark(name, "full_validated")
        else:  # waiting, rolled back, dead: the machine's own states along the way
            tracker.batches[name]["state"] = state
    return tracker


def test_carry_over_reads_what_the_last_run_left_unfinished(tmp_path):
    tracker = a_last_run(tmp_path, {"doc-staged": "staged", "doc-verified": "diff_validated",
                                    "doc-waiting": "full_running", "doc-rolled": "discarded",
                                    "doc-dead": "failed"})
    # staged and validated finished; waiting, rolled back, failed — unfinished, each in its turn
    assert carry_over(tracker) == ["doc-dead", "doc-rolled", "doc-waiting"]


def test_the_plan_reads_the_list_first_and_judges_the_verdict_last(tmp_path):
    cfg = Config(workspace=tmp_path / "ws")
    (tmp_path / "ws" / "data_room" / "docs").mkdir(parents=True)
    (tmp_path / "ws" / "data_room" / "docs" / "doc-a.txt").write_text(BIG, encoding="utf-8")
    room = tmp_path / "previous"
    room.mkdir()
    (room / "doc-a.txt").write_text(BIG, encoding="utf-8")

    last = a_last_run(tmp_path, {"doc-b": "discarded"})  # rolled back last time: unfinished
    (tmp_path / "ws" / "data_room" / "docs" / "doc-b.txt").write_text(BIG, encoding="utf-8")
    (room / "doc-b.txt").write_text(BIG + "\n旧值。\n", encoding="utf-8")

    changes = {"added": [], "deleted": [], "modified": ["doc-a"]}
    planned = plan_run(last, changes, cfg, room)
    # doc-b carried over from the last run and merged into this one's judgement
    assert planned["carry_over"] == ["doc-b"]
    assert {r["slug"] for r in planned["modified"] and ()} or "doc-b" in [r["slug"] for r in planned["small"] + planned["full"]]
    assert planned["verdict"] == "diff"  # decided only now, after the reading and the merging

    # nothing changed and nothing carried: the skip is said last, as what it is
    quiet = plan_run(None, {"added": [], "deleted": [], "modified": []}, cfg, room)
    assert quiet["verdict"] == "skipped" and quiet["small"] == [] and quiet["full"] == []


def test_the_report_maps_the_batches_as_they_were_to_as_they_ended(tmp_path):
    planned = {"verdict": "diff", "carry_over": ["doc-b"],
               "small": [{"slug": "doc-a", "reason": ""}],
               "full": [{"slug": "doc-b", "reason": "结构变化：标题层级变化"}]}
    outcomes = [Outcome("doc-a", committed=["entities/acme.md"]),
                Outcome("doc-b", full_text=True, reason="结构变化：标题层级变化")]
    report = report_of(planned, outcomes)
    assert report["counts"] == {"verified": 1, "waiting": 0, "failed": 0, "rolled_back": 1}
    (rolled,) = [b for b in report["batches"] if b["batch"] == "doc-b"]
    assert rolled["original"] == ["doc-b"] and rolled["ended"] == "full_text"
    assert "标题" in rolled["reason"]  # the refusal travels with its document
    (refusal,) = report["refusals"]
    assert refusal == {"slug": "doc-b", "reason": "结构变化：标题层级变化"}


def test_the_comparison_mode_reports_without_publishing():
    planned = {"verdict": "diff", "small": [{"slug": "doc-a"}], "full": [],
               "carry_over": []}
    report = {"verdict": "diff", "counts": {"verified": 1, "waiting": 0, "failed": 0,
                                            "rolled_back": 0}, "batches": [], "refusals": []}
    said = comparison_report(planned, report)
    assert said["mode"] == "comparison" and said["published"] is False
    assert said["adjudication"] == "untouched"  # no online adjudication written
    assert said["plan"]["small"] == ["doc-a"]
    assert "doc-a" not in said.get("writes", ())  # the reviewer sees the plan, not the publication
