"""Tests for custom entity_types (mapping/list/env + strict validation) and prompts_dir override."""

import pytest

from kwiki import lint, prompts
from kwiki.config import load_config, parse_entity_types
from kwiki.tools import Mount, Sandbox, ToolError


def test_parse_entity_types_formats(tmp_path):
    assert parse_entity_types(["rfc", "runbook"]) == {"rfc": "", "runbook": ""}
    assert parse_entity_types("svc | db | mq") == {"svc": "", "db": "", "mq": ""}
    assert parse_entity_types({"rfc": "技术提案", "runbook": "运维手册"}) == {
        "rfc": "技术提案",
        "runbook": "运维手册",
    }

    cfg_yaml = tmp_path / "config.yaml"
    cfg_yaml.write_text(
        "prompts_dir: custom_prompts\n"
        "strict_entity_types: true\n"
        "entity_types:\n"
        "  rfc: 架构提案文档\n"
        "  runbook: 线上排障手册\n",
        encoding="utf-8",
    )
    cfg = load_config(cfg_yaml, env={})
    assert cfg.prompts_dir.name == "custom_prompts"
    assert cfg.entity_type_names == ("rfc", "runbook")
    assert cfg.format_entity_types_enum() == "rfc | runbook"
    assert "`rfc`：架构提案文档" in cfg.format_entity_types_guide()


def test_strict_entity_type_validation_in_tools_and_lint(tmp_path):
    wiki = tmp_path / "wiki"
    allowed = frozenset({"rfc", "runbook"})
    sb = Sandbox.of(Mount("wiki", wiki, writable=True, validate_markdown=True, allowed_entity_types=allowed))

    # unknown type rejected at write time
    with pytest.raises(ToolError, match="rfc \\| runbook"):
        sb.write_file(
            "wiki/entities/auth-v2.md",
            "---\nname: auth-v2\ndescription: 鉴权改造\nmetadata:\n  type: unknown_type\n---\n- x\n",
        )

    # missing type rejected at write time
    with pytest.raises(ToolError, match="invalid or missing metadata.type"):
        sb.write_file(
            "wiki/entities/auth-v2.md",
            "---\nname: auth-v2\ndescription: 鉴权改造\n---\n- x\n",
        )

    # listed type accepted
    res = sb.write_file(
        "wiki/entities/auth-v2.md",
        "---\nname: auth-v2\ndescription: 鉴权改造\nmetadata:\n  type: rfc\n---\n- x\n",
    )
    assert "created" in res

    # non-entity directory (e.g. relations/) is not required to carry an entity type
    sb.write_file(
        "wiki/relations/doc-1.md",
        "---\nname: doc-1\ndescription: 关系\n---\n[[auth-v2]] | 依赖 | [[auth-v2]]\n",
    )

    # wiki_lint also flags bad_entity_types
    findings = lint.wiki_lint(
        {
            "_index.md": "- [[a]]\n- [[b]]\n",
            "entities/a.md": "---\nname: a\ndescription: ok\nmetadata:\n  type: rfc\n---\n",
            "entities/b.md": "---\nname: b\ndescription: bad\nmetadata:\n  type: bogus\n---\n",
        },
        allowed_entity_types=allowed,
    )
    assert findings["bad_entity_types"] == [("entities/b.md", "bogus")]


def test_prompts_dir_partial_override_with_fallback(tmp_path):
    custom = tmp_path / "my_prompts"
    custom.mkdir()
    (custom / "qa_system.md").write_text("自定义问答提示词", encoding="utf-8")

    # overridden file comes from custom dir
    assert prompts.load("qa_system", custom) == "自定义问答提示词"
    # non-overridden file falls back cleanly to built-in prompts/
    assert "核心规则" in prompts.load("extractor_system", custom)
