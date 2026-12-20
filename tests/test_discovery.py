from pathlib import Path

import pytest

from kwiki.discovery import sample_documents, validate_proposal
from kwiki.profiles import load_profile


def test_sample_is_deterministic_and_bounded(tmp_path):
    for i in range(18):
        (tmp_path / f"doc-{i}.txt").write_text(f"Unique text {i} " + str(i) * 3000)
    (tmp_path / "dup.txt").write_text((tmp_path / "doc-1.txt").read_text())
    first = sample_documents(tmp_path)
    assert first == sample_documents(tmp_path)
    assert len(first) <= 12
    assert sum(len(doc.text) for doc in first) <= 12000
    assert len({doc.text for doc in first}) == len(first)


def test_discovery_is_advisory(tmp_path):
    (tmp_path / "book.txt").write_text("This novel was written by Lin.")
    sample = sample_documents(tmp_path)
    payload = {"entity_types": {"character": "Fictional character"}, "evidence": [
        {"kind": "type", "id": "character", "name": "Lin", "doc_slug": "book", "quote": "written by Lin"}]}
    candidate = validate_proposal(payload, sample, load_profile("personal"))
    assert candidate["profile"]["entity_types"]["character"] == "Fictional character"
    payload["evidence"][0]["quote"] = "fabricated"
    with pytest.raises(ValueError, match="evidence"):
        validate_proposal(payload, sample, load_profile("personal"))
    payload["evidence"][0]["quote"] = "written by Lin"
    payload["tools"] = ["write_file"]
    with pytest.raises(ValueError):
        validate_proposal(payload, sample, load_profile("personal"))


def test_proposals_cannot_overwrite_types_or_add_unsupported_relations(tmp_path):
    (tmp_path / "book.txt").write_text("Lin cites another author.")
    sample = sample_documents(tmp_path)
    base = load_profile("personal")
    with pytest.raises(ValueError):
        validate_proposal({"entity_types": {"topic": "override"}, "evidence": []}, sample, base)
    with pytest.raises(ValueError):
        validate_proposal({"entity_types": {"character": "Person"}, "evidence": [
            {"kind": "type", "id": "character", "name": "Lin", "doc_slug": "book", "quote": " "}]}, sample, base)
    with pytest.raises(ValueError):
        validate_proposal({"entity_types": {"character": "Person"}, "relations": {
            "cites": {"from": ["person"], "to": ["person"]}}, "evidence": [
            {"kind": "type", "id": "character", "name": "Lin", "doc_slug": "book", "quote": "Lin cites"}]}, sample, base)
    candidate = validate_proposal({"entity_types": {}, "relations": {
        "cites": {"from": ["person"], "to": ["person"]}}, "evidence": [
        {"kind": "relation", "id": "cites", "name": "Lin", "doc_slug": "book", "quote": "Lin cites another author"}]}, sample, base)
    assert candidate["profile"]["relations"]["cites"]["to"] == ["person"]
