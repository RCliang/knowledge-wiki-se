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
