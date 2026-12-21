from types import SimpleNamespace

from evals.domains.run import audit_evidence, score


def test_evaluation_distinguishes_extraction_retrieval_and_answer():
    item = {"sources": ["a", "b"], "must": ["15 分钟", "30 分钟"], "forbid": []}
    pages = {"a.md": "15 分钟 [source: a]"}
    audit = audit_evidence(item, pages, [SimpleNamespace(path="a.md", text="15 分钟 [source: a]")])
    assert audit["extraction_missing_terms"] == ["30 分钟"]
    assert audit["extraction_missing_sources"] == ["b"]
    assert audit["retrieval_matched_sources"] == ["a"]
    assert score(item, "15 分钟 [source: a] [source: invented]")["unsupported_sources"] == ["invented"]
