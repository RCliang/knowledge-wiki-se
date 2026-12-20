from pathlib import Path

import pytest

from kwiki import browse, lint, prompts, search
from kwiki.config import DEFAULT_ENTITY_TYPES, load_config

FIXTURES = Path(__file__).parent / "fixtures/domains"
DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace/wiki"


def test_legacy_config_without_profile(tmp_path):
    config = load_config(tmp_path / "missing.yaml", env={})
    assert config.entity_types == DEFAULT_ENTITY_TYPES
    assert "研发技术知识库" in prompts.load("qa_system")
    assert not (tmp_path / "wiki").exists()
    source = tmp_path / "config.yaml"
    source.write_text("entity_types: [concept, work]\n", encoding="utf-8")
    assert load_config(source, env={}).entity_type_names == ("concept", "work")


def test_demo_baseline():
    files = lint.load_wiki(DEMO)
    result = browse.conflicts(files, {})
    assert result["count"] == 4
    assert {item["path"] for item in result["items"]} == {
        "entities/order-service.md", "entities/payment-service.md", "escalations.md"}
    hits = search.Index(files).search("ORD_409_DUPLICATE")
    assert hits[0].path == "entities/order-service.md"
    # A miss is only a retrieval result, not an incorrect final answer.
    assert isinstance(search.Index(files).search("订单没付钱多久会被取消？"), list)


@pytest.mark.parametrize("domain", ["personal", "research", "engineering"])
def test_fixture_has_original_and_change(domain):
    fixture = FIXTURES / domain
    assert list((fixture / "raw").iterdir())
    assert list((fixture / "changes").iterdir())
    assert (fixture / "expected.yaml").is_file()
