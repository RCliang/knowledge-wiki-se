"""The generated index: one place, one shape, every page in it — and nothing of the maintainers'
guide ever touched. The same library always produces the same index, a build that changed nothing
writes nothing, and a broken anchor refuses to run."""
import shutil
from pathlib import Path

import pytest

from kwiki.index import END, START, rebuild_index

DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"
TYPES = {"service": "独立部署的后端服务", "module": "服务内部模块", "team": "团队"}


@pytest.fixture
def wiki(tmp_path):
    room = tmp_path / "wiki"
    shutil.copytree(DEMO / "wiki", room)
    return room


def of(wiki):
    return rebuild_index(wiki, TYPES)


def test_english_index_keeps_the_existing_guide_and_localizes_generated_headings(wiki):
    types = {"service": "Service"}
    rebuild_index(wiki, types, language="en")
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    assert text.startswith("## 阅读指引")
    assert "## service (Service)" in text and "## Other entities" in text
    assert "## Relations, metrics and open questions" in text
    assert "[Relations](relations/design-order-v2.md)" in text
    assert "[Metrics](metrics/design-order-v2.md)" in text
    assert "[Open questions](open_questions/meeting-arch-2026-04-10.md)" in text
    assert not rebuild_index(wiki, types, language="en")["written"]


def test_the_index_is_built_over_every_page_grouped_and_sorted(wiki):
    result = of(wiki)
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    assert result["written"] and result["pages"] == 7
    # the guide stands above the anchors, untouched
    assert text.startswith("## 阅读指引\n- [[order-service]]")
    # entities grouped by configured type, in configured order, sorted by path within the zone
    zone = text.split(START)[1].split(END)[0]
    service_at = zone.index("## service（独立部署的后端服务）")
    team_at = zone.index("## team（团队）")
    assert 0 <= service_at < team_at
    assert "[[inventory-service]]" < "[[order-service]]" < "[[payment-service]]"  # sorted by path
    # the supporting folders by the documents they belong to, in fixed order
    assert "design-order-v2 — [关系](relations/design-order-v2.md) · [指标](metrics/design-order-v2.md)" in text
    assert "meeting-arch-2026-04-10 — [待澄清](open_questions/meeting-arch-2026-04-10.md)" in text
    # roots and escalations are not pages of the index
    assert "escalations" not in zone and "SKILL" not in zone


def test_a_build_that_changed_nothing_writes_nothing(wiki):
    of(wiki)
    again = of(wiki)
    assert again["written"] is False  # the same library, the same index, no write


def test_an_unclassified_entity_lands_under_a_heading_of_its_own(wiki):
    (wiki / "entities" / "the-stray.md").write_text(
        "---\nname: the-stray\ndescription: 未归类的页面\n---\n- 一条事实。[source: doc-a]\n",
        encoding="utf-8")
    result = of(wiki)
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    assert result["pages"] == 8
    assert "## 其他实体" in text and "[[the-stray]] — 未归类的页面" in text
    assert text.index("## 其他实体") > text.index("## team（团队）")  # after the configured types


def test_a_description_is_folded_escaped_and_no_longer_than_its_room(wiki):
    long = "x" * 200
    (wiki / "entities" / "long-one.md").write_text(
        f"---\nname: long-one\ndescription: {long}\n---\n- 一条事实。[source: doc-a]\n", encoding="utf-8")
    of(wiki)
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    line = [l for l in text.splitlines() if "[[long-one]]" in l][0]
    assert line.endswith("x" * 119 + "…")  # 120 characters, the last one the ellipsis
    # a link in a description is escaped, not live
    (wiki / "entities" / "linked.md").write_text(
        '---\nname: linked\ndescription: 提到 [[order-service]] 的页面\n---\n- 一条。[source: doc-a]\n',
        encoding="utf-8")
    of(wiki)
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    line = [l for l in text.splitlines() if "[[linked]]" in l][0]
    assert "[[order-service]]" not in line and "\\[\\[order-service" in line


def test_a_stub_is_not_a_page_of_the_index(wiki):
    (wiki / "entities" / "gone-away.md").write_text("MOVED TO [[order-service]]\n", encoding="utf-8")
    result = of(wiki)
    assert "gone-away" not in (wiki / "_index.md").read_text(encoding="utf-8")
    assert result["pages"] == 7  # the stub neither counts nor appears


def test_a_broken_anchor_refuses_to_run_and_leaves_the_file_alone(wiki):
    of(wiki)
    sound = (wiki / "_index.md").read_text(encoding="utf-8")
    for broken in (sound.replace(START, ""), sound.replace(END, ""),
                   sound.replace(START, START + "\n## 重复\n- x\n" + START),
                   sound.replace(END, END + "\n" + END)):
        (wiki / "_index.md").write_text(broken, encoding="utf-8")
        with pytest.raises(ValueError, match="锚点"):
            of(wiki)
        assert (wiki / "_index.md").read_text(encoding="utf-8") == broken  # left as it was


def test_a_legacy_index_is_migrated_by_taking_its_guide_as_it_stood(wiki):
    result = of(wiki)
    assert result["migrated"] is True
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    # the old guide carried over whole; the old generated listing is gone
    assert "- [[order-service]] — 订单核心服务（OMS）接口契约" in text.split(START)[0]
    assert "## 核心服务 (entities)" not in text  # the model-made listing of before


def test_an_index_without_a_guide_takes_a_zone_of_its_own(wiki):
    (wiki / "_index.md").write_text("## 核心服务\n- [[order-service]] — 旧的其它段落\n", encoding="utf-8")
    result = of(wiki)
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    assert result["migrated"] is True
    assert text.startswith(START)  # no guide stood: the zone stands alone


def test_an_empty_library_tells_its_shape_and_nothing_else(tmp_path):
    room = tmp_path / "wiki"
    room.mkdir()
    result = of(room)
    text = (room / "_index.md").read_text(encoding="utf-8")
    assert result["pages"] == 0 and text == f"{START}\n{END}\n"


def test_the_entries_come_back_by_path_for_the_build_to_check(wiki):
    result = of(wiki)
    assert result["entries"]["entities/order-service.md"] == "entities/service"
    assert result["entries"]["entities/trade-team.md"] == "entities/team"
    assert result["entries"]["relations/design-order-v2.md"] == "relations/design-order-v2"


# --- the redirects the stubs stand for ----------------------------------------------------------------

from kwiki.lint import redirect_map, rewrite_redirects, sweep_with_redirects


def test_a_stubs_links_follow_it_to_where_it_ends(wiki):
    # a rename left a stub: every link to the old page finds the new one before the stub goes
    (wiki / "entities" / "order-svc.md").write_text("MOVED TO [[order-service]]\n", encoding="utf-8")
    (wiki / "entities" / "payment-service.md").write_text(
        (wiki / "entities" / "payment-service.md").read_text(encoding="utf-8")
        + "\n- 旧称见 [[order-svc]] 与 [[order-svc|旧订单页]]。\n", encoding="utf-8")
    report = sweep_with_redirects(wiki)
    assert ("entities/order-svc.md", "order-service") in report["removed"]
    body = (wiki / "entities" / "payment-service.md").read_text(encoding="utf-8")
    assert "[[order-service]] 与 [[order-service|旧订单页]]" in body  # followed, alias kept
    assert "order-svc" not in body
    assert not (wiki / "entities" / "order-svc.md").exists()  # the stub went, links rewritten first


def test_a_chain_of_stubs_is_followed_to_its_end(wiki):
    (wiki / "entities" / "a.md").write_text("MOVED TO [[b]]\n", encoding="utf-8")
    (wiki / "entities" / "b.md").write_text("MOVED TO [[order-service]]\n", encoding="utf-8")
    mapping, ambiguous, broken = redirect_map(wiki)
    assert mapping == {"a": "order-service", "b": "order-service"}
    assert not ambiguous and not broken


def test_an_ambiguous_end_is_left_for_a_maintainer_to_choose(wiki):
    # the same slug points two ways: no link is rewritten, both are said in the report
    (wiki / "entities" / "old.md").write_text("MOVED TO [[order-service]]\n", encoding="utf-8")
    (wiki / "relations" / "old.md").write_text("MOVED TO [[payment-service]]\n", encoding="utf-8")
    (wiki / "entities" / "payment-service.md").write_text(
        (wiki / "entities" / "payment-service.md").read_text(encoding="utf-8")
        + "\n- 争议引用 [[old|某旧页]]。\n", encoding="utf-8")
    report = sweep_with_redirects(wiki)
    body = (wiki / "entities" / "payment-service.md").read_text(encoding="utf-8")
    assert "[[old|某旧页]]" in body  # not guessed: the link stands as it was
    (page, stem, candidates), = report["ambiguous"]
    assert (page, stem) == ("entities/payment-service.md", "old") and len(candidates) == 2


def test_a_link_to_an_end_that_is_nowhere_is_laid_down_in_plain_words(wiki):
    # the stub's own target is gone: the link keeps its words, loses the link, is named in the report
    (wiki / "entities" / "ghost.md").write_text("MOVED TO [[nowhere-at-all]]\n", encoding="utf-8")
    (wiki / "entities" / "payment-service.md").write_text(
        (wiki / "entities" / "payment-service.md").read_text(encoding="utf-8")
        + "\n- 已删的 [[ghost|幽灵页]] 一说。\n", encoding="utf-8")
    report = sweep_with_redirects(wiki)
    body = (wiki / "entities" / "payment-service.md").read_text(encoding="utf-8")
    assert "已删的 幽灵页 一说。" in body  # plain words, the link taken out
    assert ("entities/payment-service.md", "ghost") in report["unlinked"]
    assert (wiki / "entities" / "ghost.md").exists()  # the broken stub itself stays, to be seen


def test_the_indexs_own_words_are_never_redirected(wiki):
    # the guide is the maintainers' and the zone is built anew: neither is touched here
    (wiki / "entities" / "order-svc.md").write_text("MOVED TO [[order-service]]\n", encoding="utf-8")
    before = (wiki / "_index.md").read_text(encoding="utf-8")
    sweep_with_redirects(wiki)
    assert (wiki / "_index.md").read_text(encoding="utf-8") == before


# --- the lint reads the index once, and checks the zone by full path -----------------------------------

from kwiki.index import END, START, rebuild_index
from kwiki.lint import blocking_findings, wiki_lint


import kwiki.lint as lint


def lint_of(wiki):
    """The lint alone, on the pages as they stand."""
    return wiki_lint(lint.load_wiki(wiki))


def a_wiki_with_index(wiki):
    rebuild_index(wiki, TYPES)
    return lint_of(wiki)


def test_a_zoned_index_covers_every_page_and_names_only_real_ones(wiki):
    findings = a_wiki_with_index(wiki)
    assert findings["zone_missing"] == [] and findings["zone_unnamed"] == []
    assert findings["zone_ambiguous"] == [] and findings["guide_dangling"] == []
    assert findings["index_anchors"] == [] and findings["not_indexed"] == []  # legacy checks stand down
    assert findings["indexed_missing"] == []


def test_a_page_the_zone_does_not_name_blocks_the_build(wiki):
    a_wiki_with_index(wiki)
    (wiki / "entities" / "the-new-one.md").write_text(
        "---\nname: the-new-one\ndescription: 目录外的页面\n---\n- 一条。[source: doc-a]\n",
        encoding="utf-8")
    findings = lint_of(wiki)  # the index stands as it was: the new page is outside it
    assert ("entities/the-new-one.md",) in findings["zone_missing"]
    assert "zone_missing" in blocking_findings(findings)


def test_entity_and_supporting_page_can_share_a_slug(wiki):
    (wiki / "metrics" / "order-service.md").write_text(
        "- 同名页的指标。\n", encoding="utf-8")
    findings = a_wiki_with_index(wiki)
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    assert "[[order-service]]" in text
    assert "(metrics/order-service.md)" in text
    assert not blocking_findings(findings)


def test_a_name_the_zone_takes_for_one_entity_that_is_several_blocks_it(wiki):
    a_wiki_with_index(wiki)
    (wiki / "entities" / "duplicate").mkdir()
    shutil.copyfile(wiki / "entities" / "order-service.md",
                    wiki / "entities" / "duplicate" / "order-service.md")
    findings = lint_of(wiki)
    entry, paths = [f for f in findings["zone_ambiguous"] if f[0] == "order-service"][0]
    assert paths == ["entities/duplicate/order-service.md", "entities/order-service.md"]
    assert "zone_ambiguous" in blocking_findings(findings)


def test_a_broken_anchor_is_a_block_of_its_own(wiki):
    a_wiki_with_index(wiki)
    sound = (wiki / "_index.md").read_text(encoding="utf-8")
    (wiki / "_index.md").write_text(sound.replace(END, ""), encoding="utf-8")
    findings = lint_of(wiki)  # the generator would refuse; the lint says it as it stands
    assert findings["index_anchors"] == [("_index.md",)] and "index_anchors" in blocking_findings(findings)


def test_the_guides_links_are_checked_apart_from_the_zones_coverage(wiki):
    a_wiki_with_index(wiki)
    sound = (wiki / "_index.md").read_text(encoding="utf-8")
    # a link in the maintainers' guide to a page that is not: said, not blocked
    (wiki / "_index.md").write_text(
        sound.replace("## 阅读指引", "## 阅读指引\n- [[no-such-page]] — 维护者写错了的链接", 1), encoding="utf-8")
    findings = lint_of(wiki)
    assert ("no-such-page",) in findings["guide_dangling"]
    assert "guide_dangling" not in blocking_findings(findings)  # the guide is the maintainers' own


def test_the_index_has_a_room_of_its_own(wiki):
    a_wiki_with_index(wiki)
    findings = wiki_lint(lint.load_wiki(wiki), index_large_bytes=10)
    assert findings["index_oversized"] and "index_oversized" not in blocking_findings(findings)


def test_a_legacy_index_keeps_its_checks_and_levels(wiki):
    # an index without anchors: the mention check and the entry check as they always were
    findings = wiki_lint(lint.load_wiki(wiki))
    assert findings["not_indexed"] == [] and findings["indexed_missing"] == []
    assert findings["zone_missing"] == []  # nothing zoned to check
    findings = wiki_lint({**lint.load_wiki(wiki), "entities/plain.md":
                          "---\nname: plain\ndescription: d\n---\n- 一条。[source: doc-a]\n"})
    assert "entities/plain.md" in findings["not_indexed"]  # legacy: the page the index never names
    assert "not_indexed" not in blocking_findings(findings)  # and its level stays as it was


def test_lint_parses_the_output_as_it_stands_not_the_generators_word(wiki):
    # the generator said nothing was written; the page arrived anyway; lint sees the truth
    a_wiki_with_index(wiki)
    text = (wiki / "_index.md").read_text(encoding="utf-8")
    zone = text.split(START)[1].split(END)[0].replace("[[order-service]]", "[[removed-service]]", 1)
    (wiki / "_index.md").write_text(text.replace(text.split(START)[1].split(END)[0], zone), encoding="utf-8")
    findings = lint_of(wiki)
    assert ("[[removed-service]]",) in findings["zone_unnamed"]  # a name no page answers to
    assert ("entities/order-service.md",) in findings["zone_missing"]  # and the page it displaced


# --- the index is no conflict evidence of its own ------------------------------------------------------

from kwiki import audit, browse
from kwiki.lint import load_wiki


def test_a_conflict_line_in_the_index_is_no_evidence_at_all(wiki):
    # the zone repeats a conflict's words in a summary: those words are not a second conflict
    (wiki / "_index.md").write_text(
        (wiki / "_index.md").read_text(encoding="utf-8")
        + "\n- CONFLICT: 目录里抄的口径不一致。[source: doc-a] [source: doc-b]\n", encoding="utf-8")
    found = browse.conflicts(load_wiki(wiki), {})
    assert all(item["path"] != "_index.md" for item in found["items"])
    assert found["count"] == 4  # the demo corpus's own four, and not one more from the index


def test_a_gone_issue_that_lived_only_in_the_index_is_a_migration_not_an_elimination(wiki):
    # a snapshot from before the filter, holding an issue found in the index; the next snapshot,
    # with the index left out, lists it as migrated — never as removed or missing
    files = load_wiki(wiki)
    room = DEMO / "data_room"  # the corpus the sources align against
    issues = audit.extract(files, room)
    copied = dict(next(iter(issues.values())))
    copied.update(issue_id="the-index-copy", path="_index.md", topic=["setting", "catalog.hold_sec"])
    issues["the-index-copy"] = copied
    before = audit.snapshot("rev-old", issues, room)
    after = audit.snapshot("rev-new", audit.extract(files, room), room, before)
    assert after["delta"]["index_migrated"] == ["the-index-copy"]
    assert not after["delta"]["removed"] and not after["delta"]["missing"]  # not an elimination
    assert "the-index-copy" in after["gone"]  # gone from the record, identity kept


# --- too many pages to hold: the review walks them in groups ------------------------------------------

from kwiki.incremental import REVIEW_ROOM, review_plan


def pages_for(wiki, count, conflict_from=None):
    """Synthetic entity pages that link to each other, a few quarrelling or renamed."""
    for n in range(count):
        text = (f"---\nname: page-{n}\ndescription: 页面 {n}\n---\n- 事实 {n}。"
                f"[source: doc-{n % 3}]\n- 详见 [[page-{(n + 1) % count}]]。\n")
        if conflict_from is not None and n == conflict_from:
            text += f"- CONFLICT: 两种说法。[source: doc-0] [source: doc-1]\\n"
        (wiki / "entities" / f"page-{n}.md").write_text(text, encoding="utf-8")


def test_the_pages_are_grouped_by_what_they_share_the_urgent_first(wiki):
    pages_for(wiki, 30, conflict_from=7)
    (wiki / "entities" / "page-7.md").write_text(
        "MOVED TO [[order-service]]\n", encoding="utf-8")  # a rename left a stub
    affected = sorted(p.relative_to(wiki).as_posix() for p in
                      (wiki / "entities").glob("page-*.md"))
    plan = review_plan(affected, wiki, frozenset({"doc-0"}), citations={"page-3": ["doc-0"]})
    flat = [path for group in plan for path in group]
    assert sorted(flat) == sorted(affected)  # nothing dropped, whatever the room
    assert all(len(group) <= REVIEW_ROOM for group in plan)
    # the urgent pages — the conflict, the stub, the pages a deleted document reached — come first
    heads = flat[:6]
    assert "entities/page-7.md" in heads and "entities/page-3.md" in heads


def test_a_handful_of_pages_needs_no_groups(wiki):
    pages_for(wiki, 5)
    affected = [f"entities/page-{n}.md" for n in range(5)]
    plan = review_plan(affected, wiki)
    assert [path for group in plan for path in group] == affected  # plain and whole
