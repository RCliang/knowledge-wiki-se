"""What the browser reads to show the wiki: the table of contents with page names, the revision the
wiki is at, and the lines a search finds."""
from collections import Counter

import pytest

from kwiki import browse, worktree
from test_pipeline_e2e import ScriptedLLM
from test_question_answering import session

ORDER = (
    "---\nname: 订单服务\ndescription: 下单与履约\naliases: [\"OMS\", \"order-service\"]\nmetadata:\n  type: service\n---\n"
    "## 当前概览\n订单服务负责下单。超时为 3s。\n"
    "- 创建订单接口的读超时为 3s，整条链路预算 800ms。[source: design | as-of: 2026-04-01]\n"
    "- 支付回调失败后最多重试 5 次。\n"
)
WIKI = {
    "_index.md": "## 阅读指引\n- [[order-service]] — 订单服务：创建订单接口的读超时\n",
    "entities/order-service.md": ORDER,
    "metrics/order-service.md": "---\nname: 订单指标\ndescription: 超时\n---\n| 指标 | 值 |\n| --- | --- |\n| 读超时 | 3s |\n",
}


def test_the_table_of_contents_carries_each_page_s_name_and_aliases():
    pages = {page["path"]: page for group in browse.tree(WIKI)["groups"] for page in group["pages"]}
    assert pages["entities/order-service.md"] == {
        "path": "entities/order-service.md", "slug": "order-service", "entity_type": "service",
        "name": "订单服务", "aliases": ["OMS", "order-service"], "description": "下单与履约",
    }
    # A page without frontmatter goes by its slug, and says nothing else.
    assert (pages["_index.md"]["name"], pages["_index.md"]["aliases"], pages["_index.md"]["description"]) == (
        "_index", [], "")


def test_the_revision_changes_with_the_wiki(tmp_path):
    assert browse.revision(tmp_path / "nowhere") == "files:0:0"
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "a.md").write_text("a", encoding="utf-8")
    without_git = browse.revision(wiki)
    assert without_git.startswith("files:1:")

    head = worktree.initialize(wiki)
    assert browse.revision(wiki) == f"git:{head}"
    (wiki / "b.md").write_text("b", encoding="utf-8")
    worktree.git(wiki, "add", "-A")
    worktree.git(wiki, "commit", "-q", "-m", "b")
    assert browse.revision(wiki) not in (f"git:{head}", without_git)


def test_frontmatter_end():
    assert browse.frontmatter_end(ORDER) == 7
    assert browse.frontmatter_end("# heading\n---\n") == 0
    assert browse.frontmatter_end("---\nname: x\n") == 0  # never closed


def test_a_search_finds_the_lines_that_hold_every_word():
    found = browse.search(WIKI, "订单 超时")
    assert found["pages"] == ["_index.md", "entities/order-service.md"]
    assert [(hit["path"], hit["line"]) for hit in found["hits"]] == [
        ("_index.md", 2), ("entities/order-service.md", 9), ("entities/order-service.md", 10)]
    assert found["hits"][2]["text"] == "- 创建订单接口的读超时为 3s，整条链路预算 800ms。[source: design | as-of: 2026-04-01]"
    assert found["truncated"] is False


def test_a_page_whose_name_or_path_matches_is_listed_without_a_line_to_jump_to():
    # "OMS" is an alias, which sits in the frontmatter the page does not show.
    found = browse.search(WIKI, "oms")
    assert found["pages"] == ["entities/order-service.md"] and found["hits"] == []
    assert browse.search(WIKI, "Metrics")["pages"] == ["metrics/order-service.md"]  # the path counts too


def test_a_search_cuts_what_it_returns_and_says_so():
    many = {f"entities/p{i}.md": "---\nname: p\n---\n" + "\n".join(f"- 超时 第 {n} 条" for n in range(8))
            for i in range(50)}
    found = browse.search(many, "超时")
    assert len(found["pages"]) == 50  # every page is still listed...
    assert len(found["hits"]) == browse.SEARCH_LINE_LIMIT and found["truncated"] is True  # ...but not every line
    per_page = Counter(hit["path"] for hit in found["hits"])
    assert len(per_page) == browse.SEARCH_LINE_LIMIT // browse.SEARCH_PER_PAGE
    assert set(per_page.values()) == {browse.SEARCH_PER_PAGE}
    few = browse.search(dict(list(many.items())[:3]), "超时")
    assert few["truncated"] is False and len(few["hits"]) == 3 * browse.SEARCH_PER_PAGE


def test_a_blank_search_finds_nothing():
    assert browse.search(WIKI, "  ") == {"pages": [], "hits": [], "truncated": False}


@pytest.mark.asyncio
async def test_the_service_tells_the_browser_what_it_is_showing(tmp_path):
    async with session(tmp_path, ScriptedLLM()) as api:
        tree = (await api.get("/api/wiki/tree")).json()
        revision = (await api.get("/api/wiki/revision")).json()["revision"]
        assert tree["revision"] == revision and revision.startswith("git:")
        assert all({"path", "slug", "entity_type", "name", "aliases", "description"} <= set(page)
                   for group in tree["groups"] for page in group["pages"])
        blank = (await api.get("/api/wiki/search", params={"q": "   "})).json()
        assert (blank["pages"], blank["hits"], blank["truncated"], blank["rule_refs"]) == ([], [], False, [])
        assert set(blank["snapshot"]) == {"knowledge_revision", "decision_seq", "effective_decision_digest",
                                          "verification_status"}
        first = tree["groups"][0]["pages"][0]
        by_slug = (await api.get("/api/wiki/search", params={"q": first["slug"]})).json()
        assert first["path"] in by_slug["pages"]
        assert set(by_slug) == {"pages", "hits", "truncated", "snapshot", "rule_refs"}
        # The build put no conflict anywhere: no line is a rule's place, and nothing is decided.
        assert by_slug["rule_refs"] == [] and by_slug["snapshot"]["decision_seq"] == 0
        assert by_slug["snapshot"]["knowledge_revision"] == revision
