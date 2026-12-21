from pathlib import Path
import pytest

from kwiki.config import DEFAULT_ENTITY_TYPES, load_config
from kwiki.profiles import load_profile, ProfileSpec


def test_explicit_profile_and_legacy(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("profile: personal\nprofile_version: 1\n")
    cfg = load_config(path, env={})
    assert cfg.profile == "personal"
    assert cfg.entity_type_names == ("topic", "person", "work", "note")
    assert "service" not in cfg.entity_types
    assert load_config(env={}).entity_types == DEFAULT_ENTITY_TYPES
    overridden = load_config(path, env={"KW_ENTITY_TYPES": "work|person"})
    assert overridden.entity_type_names == ("work", "person")


def test_profile_validation():
    assert load_profile("research", 1).id == "research"
    with pytest.raises(ValueError):
        load_profile("../research", 1)
    with pytest.raises(ValueError):
        load_profile("research", 99)
    with pytest.raises(ValueError):
        ProfileSpec.model_validate({
            "schema_version": 1, "id": "example", "version": 1, "title": "Example",
            "entity_types": {"person": "Person"},
            "relations": {"owns": {"from": ["person"], "to": ["missing"]}},
        })


def test_explicit_profile_config_rejects_duplicate_keys(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("profile: personal\nprofile: general\n")
    with pytest.raises(ValueError, match="duplicate YAML key"):
        load_config(path, env={})
    cfg = load_config(path, env={}, allow_invalid_profile=True)
    assert cfg.profile_error and cfg.profile_spec is None
