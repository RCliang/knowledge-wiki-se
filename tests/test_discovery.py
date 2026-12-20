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


@pytest.mark.asyncio
async def test_deepseek_discovery_disables_default_thinking_and_uses_model_budget(tmp_path):
    from dataclasses import replace
    import json
    from types import SimpleNamespace

    from kwiki.config import Config, ModelConfig
    from kwiki.discovery import SampleDoc, propose

    model = ModelConfig(base_url="https://api.deepseek.com", model="deepseek-flash", max_tokens=4096)
    cfg = replace(Config(), models={"extract": model})
    seen = []

    async def create(**kwargs):
        seen.append(kwargs)
        if kwargs.get("extra_body", {}).get("thinking") != {"type": "disabled"}:
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason="length",
                message=SimpleNamespace(content="", reasoning_content="reasoning"))], usage=None)
        payload = {"entity_types": {}, "relations": {}, "evidence": []}
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop",
            message=SimpleNamespace(content=json.dumps(payload)))], usage=None)

    result = await propose(cfg, load_profile("personal"), [SampleDoc("a", "Some text")],
                           lambda _: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    assert result["profile"]["id"] == "personal"
    assert len(seen) == 1
    assert seen[0]["max_tokens"] == 4096
    assert seen[0]["response_format"] == {"type": "json_object"}
    assert model.extra_body == {}


@pytest.mark.asyncio
async def test_discovery_retries_truncated_or_empty_output_and_accepts_surrounding_text():
    from types import SimpleNamespace
    from kwiki.config import Config
    from kwiki.discovery import SampleDoc, propose

    calls = []
    async def create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason="length",
                message=SimpleNamespace(content="", reasoning_content="reasoning"))], usage=None)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop",
            message=SimpleNamespace(content='<think>ignore this</think>\n结果：\n```json\n{"entity_types":{},"relations":{},"evidence":[]}\n```'))], usage=None)

    result = await propose(Config(), load_profile("general"), [SampleDoc("a", "Some text")],
                           lambda _: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    assert result["usage"]["requests"] == 2
    assert result["profile"]["id"] == "general"


@pytest.mark.asyncio
async def test_discovery_falls_back_when_endpoint_rejects_json_mode():
    from types import SimpleNamespace
    from kwiki.config import Config
    from kwiki.discovery import SampleDoc, propose

    class UnsupportedFormat(Exception):
        status_code = 400

    calls = []
    async def create(**kwargs):
        calls.append(kwargs)
        if "response_format" in kwargs:
            raise UnsupportedFormat("response_format is not supported")
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop",
            message=SimpleNamespace(content='{"entity_types":{},"relations":{},"evidence":[]}'))], usage=None)

    result = await propose(Config(), load_profile("general"), [SampleDoc("a", "Some text")],
                           lambda _: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    assert result["profile"]["id"] == "general"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_discovery_reports_exhausted_budget_instead_of_json_decode_error():
    from types import SimpleNamespace
    from kwiki.config import Config
    from kwiki.discovery import SampleDoc, propose

    async def create(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="length",
            message=SimpleNamespace(content="", reasoning_content="reasoning"))], usage=None)

    with pytest.raises(ValueError, match="Token"):
        await propose(Config(), load_profile("general"), [SampleDoc("a", "Some text")],
                      lambda _: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
