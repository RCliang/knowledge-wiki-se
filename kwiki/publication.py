"""Domain inputs follow the published Git revision, not the editable configuration."""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path

from . import lint, prompts, worktree
from .config import DEFAULT_ENTITY_TYPES
from .profiles import ProfileSpec, digest, effective_config
from .storage import read_json, write_json, write_text

ACTIVE = ".profile/active.json"
QA_PROMPTS = {"qa_system", "qa_history"}


def active_state(wiki: Path):
    return read_json(wiki / ACTIVE)


def publish_state(wiki: Path, state):
    if state is not None:
        write_json(wiki / ACTIVE, state)


_CURRENT = object()


def published_config(cfg, state=_CURRENT, *, built=None):
    if state is _CURRENT:
        state = active_state(cfg.wiki_dir)
    if built is None:
        built = (cfg.wiki_dir / "_index.md").exists()
    if state:
        result = effective_config(cfg, ProfileSpec.model_validate(state["profile"]))
        return replace(result, strict_entity_types=state["strict"], language=state["language"],
                       prompt_snapshot=state["prompts"])
    if cfg.profile and built:
        # A pre-profile Git revision must continue to be read with its historical protocol.
        return replace(cfg, profile="", profile_spec=None, entity_types=cfg.profile_overrides.get("entity_types", DEFAULT_ENTITY_TYPES))
    return cfg


def pin_wiki(cfg, destination: Path):
    """Materialize a single committed view for a CLI question or evaluation."""
    root = cfg.wiki_dir
    if not root.is_dir():
        raise FileNotFoundError("wiki has not been built")
    revision = None
    state = None
    if (root / ".git").exists():
        revision = worktree.git(root, "rev-parse", "HEAD")
        listed = worktree.git(root, "ls-tree", "-r", "-z", revision).split("\x00")
        files = {}
        for entry in filter(None, listed):
            metadata, name = entry.split("\t", 1)
            if not metadata.startswith(("100644 blob ", "100755 blob ")):
                continue
            if name == ACTIVE:
                state = json.loads(worktree.git(root, "show", f"{revision}:{name}"))
            elif name.endswith(".md") and not any(part.startswith(".") for part in Path(name).parts):
                files[name] = worktree.git(root, "show", f"{revision}:{name}")
    else:
        files = lint.load_wiki(root)
        state = active_state(root)
    if state or cfg.profile:
        cfg = replace(cfg, prompts_dir=cfg.prompts_dir or cfg.workspace / "prompts")
    effective = published_config(cfg, state, built="_index.md" in files)
    snapshot = replace(effective, workspace=destination)
    snapshot.wiki_dir.mkdir(parents=True)
    for name, content in files.items():
        write_text(snapshot.wiki_dir / name, content)
    return snapshot, revision


def _selection(cfg):
    return digest({
        "profile": cfg.profile_spec.payload() if cfg.profile_spec else None,
        "types": cfg.entity_types, "context": cfg.domain_context,
        "strict": cfg.strict_entity_types, "language": cfg.language,
    })


def choice_conflicts(cfg, selected: ProfileSpec):
    return [key for key, value in cfg.profile_overrides.items() if getattr(selected, key) != value]


def build_profile(cfg, selected: ProfileSpec | None = None):
    if cfg.profile_error:
        raise ValueError(f"invalid domain configuration: {cfg.profile_error}")
    previous = active_state(cfg.wiki_dir)
    selection = _selection(cfg)
    requested = digest({"selection": selection, "prompt_hash": prompts.resolve_prompts(cfg).fingerprint})
    if selected:
        conflicts = choice_conflicts(cfg, selected)
        if conflicts:
            raise ValueError(f"profile choice conflicts with explicit configuration: {', '.join(conflicts)}")
        cfg = effective_config(cfg, selected)
    elif previous and previous["input_digest"] == requested:
        cfg = effective_config(cfg, ProfileSpec.model_validate(previous["profile"]))
        cfg = replace(cfg, strict_entity_types=previous["strict"], language=previous["language"],
                      prompt_snapshot=previous["prompts"])
        return cfg, previous
    elif previous and previous.get("input_selection") == selection:
        cfg = effective_config(cfg, ProfileSpec.model_validate(previous["profile"]))
    if not cfg.profile_spec:
        if previous:
            raise ValueError("choose a profile in preview before replacing the published profile")
        return cfg, None
    resolved = prompts.resolve_prompts(cfg)
    snapshot = {}
    for name, value in resolved.texts.items():
        item = {"digest": digest(value), "origin": resolved.origins[name]}
        if item["origin"] == "builtin":
            item["text"] = value
        snapshot[name] = item
    state = {"profile": cfg.profile_spec.payload(), "strict": cfg.strict_entity_types,
             "language": cfg.language, "input_digest": requested, "input_selection": selection, "prompts": snapshot}
    state["fingerprint"] = digest(state)
    return replace(cfg, prompt_snapshot=snapshot), state


@dataclass(frozen=True)
class UpdatePlan:
    mode: str
    reasons: tuple[str, ...] = ()


def _build_rules(state):
    if not state:
        return None
    spec = state["profile"]
    return {
        "types": spec["entity_types"], "id": spec["id"], "version": spec["version"],
        "relations": spec["relations"], "rules": spec["rules"], "context": spec["domain_context"],
        "strict": state["strict"], "language": state["language"],
        "prompts": {k: v["digest"] for k, v in state["prompts"].items() if k not in QA_PROMPTS},
    }


def plan_update(previous, requested, changes, *, approved=False, existing=False):
    changed = previous != requested
    if changed and _build_rules(previous) != _build_rules(requested):
        if (previous or existing) and not approved:
            raise ValueError("domain rules changed; preview and explicitly apply the profile first")
        return UpdatePlan("full", ("domain rules changed",))
    if any(changes.values()):
        return UpdatePlan("incremental", ("corpus changed",))
    if changed:
        return UpdatePlan("metadata", ("profile metadata or question rules changed",))
    return UpdatePlan("skip")


def corpus_digest(cfg):
    return digest({"docs": {p.name: digest(p.read_text(encoding="utf-8", errors="replace"))
                            for p in sorted(cfg.docs_dir.glob("*.txt"))},
                   "manifest": read_json(cfg.docs_dir.parent / "manifest.json", {})})


def runtime_digest(cfg):
    return digest({"models": {role: {key: value for key, value in asdict(model).items() if key != "api_key"}
                              for role, model in cfg.models.items()},
                   "limits": asdict(cfg.limits), "batch_tokens": cfg.batch_tokens,
                   "chars_per_token": cfg.chars_per_token, "max_concurrency": cfg.max_concurrency,
                   "retries": cfg.retries, "resolve_limit": cfg.resolve_limit})
