"""Versioned, declarative domain presets. User documents never select or load code."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

PROFILES_DIR = Path(__file__).resolve().parent.parent / "profiles"
PROFILE_IDS = ("general", "personal", "research", "engineering")
ID = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


class UniqueKeys(yaml.SafeLoader):
    """YAML mappings must not silently overwrite a previous field."""


def _mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if key in result:
            raise ValueError(f"duplicate YAML key: {key}")
        result[key] = loader.construct_object(value_node)
    return result


UniqueKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


class RelationSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, frozen=True)
    subject_types: list[str] = Field(alias="from", min_length=1, max_length=64)
    object_types: list[str] = Field(alias="to", min_length=1, max_length=64)


class ProfileSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    id: str
    version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=100)
    domain_context: str = Field(default="", max_length=2000)
    entity_types: dict[str, Annotated[str, Field(max_length=1000)]]
    relations: dict[str, RelationSpec] = Field(default_factory=dict)
    rules: list[Annotated[str, Field(max_length=2000)]] = Field(default_factory=list, max_length=30)
    templates: dict[str, str] = Field(default_factory=dict)
    examples: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def validate_references(self):
        if not self.entity_types or len(self.entity_types) > 64:
            raise ValueError("entity_types must contain 1–64 types")
        if any(not ID.fullmatch(key) for key in [self.id, *self.entity_types, *self.relations]):
            raise ValueError("invalid profile, type or relation ID")
        for key, value in self.relations.items():
            missing = set(value.subject_types + value.object_types) - self.entity_types.keys()
            if missing:
                raise ValueError(f"relation {key} refers to unknown types: {sorted(missing)}")
        for key, value in self.templates.items():
            path = Path(value)
            if key not in self.entity_types or path.is_absolute() or ".." in path.parts:
                raise ValueError(f"invalid template reference: {key}")
        return self

    def payload(self):
        return self.model_dump(mode="json", by_alias=True)


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def load_profile(profile_id: str, version: int = 1) -> ProfileSpec:
    if profile_id not in PROFILE_IDS:
        raise ValueError(f"unknown profile: {profile_id}")
    root = PROFILES_DIR / profile_id
    path = root / "profile.yaml"
    if path.is_symlink() or not path.resolve().is_relative_to(PROFILES_DIR.resolve()) or path.stat().st_size > 128_000:
        raise ValueError(f"invalid profile file: {profile_id}")
    value = ProfileSpec.model_validate(yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeys))
    if value.id != profile_id or value.version != version:
        raise ValueError(f"unsupported profile version: {profile_id}@{version}")
    return value


def catalog(lang: str | None = None):
    """The built-in profiles. With `lang`, each carries a `display`: its title, type descriptions
    and example questions as a reader of that language is shown them."""
    out = []
    for name in PROFILE_IDS:
        payload = load_profile(name).payload()
        if lang is not None:  # not asked for a language: the profiles as they always were
            payload["display"] = display_of(ProfileSpec.model_validate(payload), lang)
        out.append(payload)
    return out


LANGUAGES = ("zh", "en")


def language_of(tag: str | None) -> str | None:
    """The language a request asks for, `zh` or `en`, from a tag such as `en-US`; None for any other."""
    base = (tag or "").lower().replace("_", "-").split("-")[0]
    return base if base in LANGUAGES else None


def display_of(spec: ProfileSpec, lang: str | None):
    """What a reader is shown of a profile in `lang`: its title, type descriptions and example
    questions, by the ids they are saved under. Only the built-in defaults are translated — a
    description the reader wrote stays in their words — and nothing here is what is saved or built
    with: switching the language of the page never changes a draft."""
    if lang is None:
        return None
    shown = {"title": spec.title, "entity_types": dict(spec.entity_types), "examples": list(spec.examples)}
    if lang == "zh":
        return shown  # what profile.yaml is written in
    path = PROFILES_DIR / spec.id / "i18n" / f"{lang}.yaml"
    if path.is_symlink() or not path.resolve().is_relative_to(PROFILES_DIR.resolve()) or not path.is_file():
        return shown
    try:
        text = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeys) or {}
        built_in = load_profile(spec.id, spec.version)
    except (ValueError, OSError, yaml.YAMLError):
        return shown
    if not isinstance(text, dict):
        return shown

    def words(value):
        return value.strip() if isinstance(value, str) and value.strip() else None

    if spec.title == built_in.title and words(text.get("title")):
        shown["title"] = words(text["title"])
    translated = text.get("entity_types") if isinstance(text.get("entity_types"), dict) else {}
    for key, description in spec.entity_types.items():
        if built_in.entity_types.get(key) == description and words(translated.get(key)):
            shown["entity_types"][key] = words(translated[key])
    examples = text.get("examples")
    if (spec.examples == built_in.examples and isinstance(examples, list) and len(examples) == len(spec.examples)
            and all(words(example) for example in examples)):
        shown["examples"] = [words(example) for example in examples]
    return shown


def with_types(spec: ProfileSpec, types: dict[str, str], context: str) -> ProfileSpec:
    """An explicit type selection also removes suggestions using excluded types."""
    payload = spec.payload()
    payload.update(entity_types=types, domain_context=context)
    payload["relations"] = {key: value for key, value in payload["relations"].items()
                            if set(value["from"] + value["to"]) <= types.keys()}
    payload["templates"] = {key: value for key, value in payload["templates"].items() if key in types}
    return ProfileSpec.model_validate(payload)


def effective_config(cfg, spec: ProfileSpec):
    from dataclasses import replace

    return replace(cfg, profile=spec.id, profile_version=spec.version, profile_spec=spec,
                   entity_types=spec.entity_types, domain_context=spec.domain_context)


def rules_text(spec: ProfileSpec) -> str:
    lines = [f"领域：{spec.title}{spec.domain_context}", *spec.rules]
    if spec.relations:
        lines.append("如有原文依据，优先使用以下有方向的关系：")
        lines.extend(f"- {key}: {' / '.join(rel.subject_types)} → {' / '.join(rel.object_types)}"
                     for key, rel in spec.relations.items())
    return "\n".join(lines)
