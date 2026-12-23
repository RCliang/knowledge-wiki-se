from kwiki import prompts
from kwiki.config import load_config
from kwiki.pipeline import Pipeline
from kwiki.vision import Vision


def test_english_profile_build_uses_english_schema_and_preserves_custom_labels(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: personal\nlanguage: en\n"
                    "entity_types:\n  topic: 主题或概念\n  note: My annotations\n", encoding="utf-8")
    cfg = load_config(path, env={})
    pipeline = Pipeline(cfg)
    assert "Write all wiki content in English" in pipeline._lang_block()
    resolved = prompts.resolve_prompts(cfg)
    for name in ("extract_rules", "steering"):
        english = prompts.load(name, prompts.PROMPTS_DIR / "common" / "en")
        assert resolved.load(name).startswith(english)
        assert "个人心得" in resolved.load(name)
    pipeline._seed_schema()
    schema = (cfg.wiki_dir / "_schema.md").read_text(encoding="utf-8")
    assert "Topic or concept" in schema and "My annotations" in schema
    assert cfg.entity_types["topic"] == "主题或概念"
    assert cfg.build_type_labels() == {"topic": "Topic or concept", "note": "My annotations"}


def test_english_build_keeps_user_templates_and_does_not_change_chinese_rules(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("profile: personal\nlanguage: zh\n")
    cfg = load_config(path, env={})
    resolved = prompts.resolve_prompts(cfg)
    for name in ("wiki_schema", "language_en"):
        assert resolved.load(name) == prompts.load(name, prompts.PROMPTS_DIR / "common")
        (tmp_path / f"{name}.md").write_text("Custom")
    cfg = load_config(path, env={"KW_LANGUAGE": "en"})
    override = prompts.resolve_prompts(cfg, tmp_path)
    assert override.load("language_en") == override.load("wiki_schema") == "Custom"


def test_non_engineering_prompts(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: personal\n")
    cfg = load_config(path, env={})
    resolved = prompts.resolve_prompts(cfg)
    for name in ("wiki_schema", "extractor_system", "analyzer_system", "resolver_system",
                 "organizer_system", "qa_system", "image_transcription", "steering", "language_zh"):
        body = resolved.load(name)
        assert "PRD" not in body and "订单服务" not in body and "研发技术知识库" not in body
    assert "个人心得" in resolved.load("qa_system")
    assert "个人心得" in resolved.load("extract_rules")
    Pipeline(cfg)._seed_schema()
    assert "work | note" in (cfg.wiki_dir / "_schema.md").read_text()
    assert "技术文档" not in Vision.from_config(cfg, None).prompt


def test_override_is_local_and_legacy_is_unchanged(tmp_path):
    path = tmp_path / "config.yaml"
    override = tmp_path / "overrides"
    override.mkdir()
    (override / "qa_system.md").write_text("Custom")
    path.write_text(f"profile: research\nprompts_dir: {override}\n")
    cfg = load_config(path, env={})
    assert prompts.resolve_prompts(cfg).load("qa_system") == "Custom"
    assert "观察周期" in prompts.resolve_prompts(cfg).load("extract_rules")
    assert prompts.resolve_prompts(load_config(env={})).load("qa_system") == prompts.load("qa_system")
