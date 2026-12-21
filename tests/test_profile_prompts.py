from kwiki import prompts
from kwiki.config import load_config
from kwiki.pipeline import Pipeline
from kwiki.vision import Vision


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
