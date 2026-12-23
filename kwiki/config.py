"""Configuration: model endpoints per role, batching, concurrency and paths.

Precedence (lowest -> highest): dataclass defaults < config.yaml < environment variables.
Environment variables use the KW_ prefix, e.g. KW_BASE_URL, KW_MODEL_EXTRACT, KW_MAX_CONCURRENCY.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Literal

import yaml

from .profiles import ProfileSpec, UniqueKeys, display_of, load_profile, with_types

ROLES = ("extract", "resolve", "analyze", "organize", "qa", "vision")
Role = Literal["extract", "resolve", "analyze", "organize", "qa"]

DEFAULT_ENTITY_TYPES: dict[str, str] = {
    "system": "完整业务系统或子平台",
    "service": "独立部署的后端服务/微服务",
    "module": "服务内部核心模块或组件",
    "feature": "业务功能/需求特性",
    "api": "对外或跨服务核心接口",
    "data_model": "核心数据表、消息结构或领域模型",
    "decision": "重要架构或方案决策（ADR）",
    "team": "研发/产品/运维团队",
    "person": "负责人/Owner",
    "milestone": "关键版本或上线里程碑",
}


def parse_entity_types(raw) -> dict[str, str]:
    """Normalize entity_types from YAML/env into {type_name: description}.

    Accepts a mapping {name: desc}, a list [name, ...], or a string separated by '|' or ','.
    """
    if raw is None:
        return dict(DEFAULT_ENTITY_TYPES)
    if isinstance(raw, dict):
        out = {str(k).strip(): str(v or "").strip() for k, v in raw.items() if str(k).strip()}
    elif isinstance(raw, (list, tuple)):
        out = {str(x).strip(): "" for x in raw if str(x).strip()}
    elif isinstance(raw, str):
        sep = "|" if "|" in raw else ","
        out = {part.strip(): "" for part in raw.split(sep) if part.strip()}
    else:
        raise ValueError(f"unsupported entity_types format: {type(raw).__name__}")
    if not out:
        raise ValueError("entity_types cannot be empty")
    return out


@dataclass(frozen=True)
class ModelConfig:
    """One OpenAI-compatible endpoint + model. Each pipeline role may point somewhere different
    (e.g. a fast non-thinking model for extract/analyze/qa, a stronger one for resolve/organize)."""

    base_url: str = "http://localhost:8000/v1"
    api_key: str = "EMPTY"
    model: str = "qwen3-32b"
    temperature: float = 0.2
    max_tokens: int = 4096  # per completion
    timeout_s: float = 600.0
    # extra body passed through to the server, e.g. {"chat_template_kwargs": {"enable_thinking": False}}
    extra_body: dict = field(default_factory=dict)


@dataclass(frozen=True)
class RunnerLimits:
    max_steps: int = 40  # tool-use turns per agent task before a forced wrap-up
    repeat_threshold: int = 3  # identical (tool, args) calls in a row before we interrupt
    max_json_errors: int = 2  # consecutive unparseable tool-argument payloads tolerated
    tool_result_max_chars: int = 12_000  # a single tool result is truncated beyond this
    # When the conversation grows past this many characters, the oldest tool results are elided
    # (replaced by a one-line note). Only then, because rewriting history defeats prefix caching.
    context_budget_chars: int = 140_000
    keep_recent_tool_results: int = 6  # never elide the most recent N tool results


@dataclass(frozen=True)
class Config:
    workspace: Path = Path("workspace")
    raw_dir: Path | None = None  # original corpus (PDF/Word/...); defaults to workspace/raw

    # batching: the plan targets 15K-30K tokens of source text per batch
    batch_tokens: int = 22_000
    chars_per_token: float = 2.0  # rough; ~1.5 for Chinese prose, ~3.5 for English

    max_concurrency: int = 3  # asyncio.Semaphore size; size it to GPU KV-cache headroom
    concurrency_mode: Literal["overlay", "shared_lock"] = "overlay"  # shared_lock: TODO (Phase 2)
    retries: int = 1  # extra attempts for a failed extractor / analyzer
    abort_on_analyzer_failure: bool = False
    resolve_limit: int = 10  # open questions the resolver works per build
    runs_retention: int = 20  # runs that keep their staging area, corpus snapshot and transcripts
    git_snapshots: bool = True
    language: Literal["zh", "en"] = "zh"
    # Pictures in source documents (scanned pages, diagrams, screenshots) are sent to models.vision
    transcribe_images: bool = True
    max_images_per_doc: int = 50  # pictures per document; the rest are reported as not transcribed
    # questions
    qa_stream: bool = True  # send the answer to the page as it is written; endpoints that cannot stream
    # get plain requests instead, detected on the first question
    qa_concurrency: int = 4  # questions answered at a time; the others wait in order of arrival
    qa_history_turns: int = 5  # earlier question/answer pairs sent along with a follow-up question...
    qa_history_chars: int = 20_000  # ...that together stay within this many characters, oldest dropped first
    qa_retrieve: bool = True  # look up the question's words in the wiki first and hand the answering agent
    # the lines found as leads; off, the agent starts from the index of the wiki as before
    # Feishu bot: answers what is sent to the app's bot in a private chat, as the page answers, over a
    # long connection the service opens itself. It connects as the app named under sync.feishu.
    feishu_bot: bool = False
    public_url: str = ""  # where the web pages are reached, e.g. https://kb.example.com: for links sent outside
    # MCP: the knowledge base as tools at /mcp, for a bot or an assistant that speaks the Model Context
    # Protocol. A request brings one of these as a bearer token. Without either the endpoint stays closed.
    mcp_token: str = ""  # asks, reads and looks
    mcp_operate_token: str = ""  # the same, and starts builds and syncs
    # Diff-only: a small change to a large document may be applied from its difference alone.
    # Off by default; the standard incremental path reads the whole document, as it always has.
    incremental_diff_only: bool = False
    diff_only_min_doc_chars: int = 6000  # the document must be at least this long to qualify
    diff_only_max_chars: int = 4000  # added and removed content, together, at most this much
    diff_only_max_ratio: float = 0.15  # and at most this share of the new document
    # corpus-specific wording and custom prompt/entity settings
    profile: str = ""  # absent means legacy engineering behavior
    profile_version: int = 1
    profile_spec: ProfileSpec | None = None
    profile_overrides: dict = field(default_factory=dict)
    profile_error: str = ""
    prompt_snapshot: dict | None = None
    prompts_dir: Path | None = None  # optional override dir; missing files fall back to built-in prompts/
    domain_context: str = ""  # e.g. "，面向研发团队的技术文档（PRD/方案设计/接口文档）与会议纪要"
    entity_types: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ENTITY_TYPES))
    strict_entity_types: bool = True  # reject writes to entities/ with an unlisted metadata.type

    limits: RunnerLimits = field(default_factory=RunnerLimits)
    models: dict[str, ModelConfig] = field(default_factory=lambda: {r: ModelConfig() for r in ROLES})
    sync: dict = field(default_factory=dict)
    channels: dict = field(default_factory=dict)  # channel settings, as channels.settings reads them
    notifications: dict = field(default_factory=dict)  # notification targets, as notify.settings reads them

    @property
    def entity_type_names(self) -> tuple[str, ...]:
        return tuple(self.entity_types.keys())

    def format_entity_types_enum(self) -> str:
        return " | ".join(self.entity_types.keys())

    def build_type_labels(self) -> dict[str, str]:
        """Use the workspace language for built-in labels without changing the saved profile."""
        if self.language == "en" and self.profile_spec:
            return display_of(self.profile_spec, "en")["entity_types"]
        return dict(self.entity_types)

    def format_entity_types_guide(self) -> str:
        if self.language == "en" and self.profile_spec:
            return "    Allowed metadata.type values\n" + "\n".join(
                f"    - `{k}` — {v}" for k, v in self.build_type_labels().items() if v
            )
        lines = [f"    - `{k}`：{v}" for k, v in self.entity_types.items() if v]
        if not lines:
            return ""
        return "    允许的 `metadata.type` 类型说明：\n" + "\n".join(lines)

    # --- derived paths -------------------------------------------------------------------------
    @property
    def docs_dir(self) -> Path:
        return self.workspace / "data_room" / "docs"

    @property
    def batches_dir(self) -> Path:
        return self.workspace / "data_room" / "batches"

    @property
    def drafts_dir(self) -> Path:
        return self.workspace / "wiki_drafts"

    @property
    def wiki_dir(self) -> Path:
        return self.workspace / "wiki"

    @property
    def runs_dir(self) -> Path:
        return self.workspace / "runs"

    @property
    def raw(self) -> Path:
        return self.raw_dir or self.workspace / "raw"

    @property
    def batch_chars(self) -> int:
        return int(self.batch_tokens * self.chars_per_token)

    def model_for(self, role: str) -> ModelConfig:
        return self.models[role]


# --- loading ---------------------------------------------------------------------------------------

_SCALARS = {f.name for f in fields(Config)} - {"limits", "models", "entity_types", "sync", "channels", "notifications", "profile_spec", "profile_overrides", "profile_error", "prompt_snapshot"}


def _coerce(value: str, like):
    if isinstance(like, bool):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(like, int):
        return int(value)
    if isinstance(like, float):
        return float(value)
    if isinstance(like, Path) or like is None:
        return Path(value)
    return value


def load_config(path: str | Path | None = None, env: dict | None = None, *, allow_invalid_profile=False) -> Config:
    """Build a Config from an optional YAML file and KW_* environment variables.

    YAML shape (all keys optional):
        workspace: workspace
        prompts_dir: my_prompts
        batch_tokens: 22000
        max_concurrency: 3
        entity_types:
          service: 独立部署的后端服务
          api: 核心接口
        strict_entity_types: true
        limits: {max_steps: 40}
        default_model: {base_url: http://gpu:8000/v1, model: qwen3-32b}
        models:
          organize: {model: qwen3-235b-a22b, max_tokens: 8192}
    """
    env = dict(os.environ if env is None else env)
    try:  # a .env next to the working directory is honoured if python-dotenv is installed
        from dotenv import dotenv_values

        env = {**dotenv_values(".env"), **env}
    except ImportError:
        pass

    data: dict = {}
    raw_config = ""
    path = path or env.get("KW_CONFIG")
    if path and Path(path).exists():
        raw_config = Path(path).read_text(encoding="utf-8")
        data = yaml.safe_load(raw_config) or {}

    cfg = Config()
    scalars = {k: v for k, v in data.items() if k in _SCALARS}
    for key in list(scalars):
        if key in ("workspace", "raw_dir", "prompts_dir") and scalars[key] is not None:
            scalars[key] = Path(scalars[key])
    for name in _SCALARS:
        env_val = env.get(f"KW_{name.upper()}")
        if env_val is not None:
            if name == "profile_version":
                # Version validity belongs to the domain parser, including its read-only recovery.
                scalars[name] = int(env_val) if str(env_val).isdigit() else env_val
            else:
                scalars[name] = _coerce(env_val, getattr(cfg, name))
    raw_et = env.get("KW_ENTITY_TYPES") if env.get("KW_ENTITY_TYPES") is not None else data.get("entity_types")
    try:
        if scalars.get("profile") and raw_config:
            yaml.load(raw_config, Loader=UniqueKeys)
        overrides = {}
        if raw_et is not None:
            overrides["entity_types"] = parse_entity_types(raw_et)
        if "domain_context" in scalars:
            overrides["domain_context"] = scalars["domain_context"]
        scalars["profile_overrides"] = overrides
        if scalars.get("profile"):
            spec = load_profile(scalars["profile"], scalars.get("profile_version", 1))
            types = overrides.get("entity_types", spec.entity_types)
            context = overrides.get("domain_context", spec.domain_context)
            scalars.update(entity_types=types, domain_context=context, profile_spec=with_types(spec, types, context))
        elif raw_et is not None:
            scalars["entity_types"] = overrides["entity_types"]
    except (ValueError, TypeError, OSError, yaml.YAMLError) as exc:
        if not allow_invalid_profile:
            raise
        scalars["profile_error"] = str(exc)
        # Keep unrelated settings available so an existing published Wiki can still be read.
        scalars["profile_version"] = 1
    cfg = replace(cfg, **scalars)

    limits = replace(cfg.limits, **(data.get("limits") or {}))
    for f in fields(RunnerLimits):
        env_val = env.get(f"KW_{f.name.upper()}")
        if env_val is not None:
            limits = replace(limits, **{f.name: _coerce(env_val, getattr(limits, f.name))})

    default = replace(ModelConfig(), **(data.get("default_model") or {}))
    for key, attr in (("KW_BASE_URL", "base_url"), ("KW_API_KEY", "api_key"), ("KW_MODEL", "model")):
        if env.get(key):
            default = replace(default, **{attr: env[key]})
    models = {}
    for role in ROLES:
        m = replace(default, **((data.get("models") or {}).get(role) or {}))
        if env.get(f"KW_MODEL_{role.upper()}"):
            m = replace(m, model=env[f"KW_MODEL_{role.upper()}"])
        if env.get(f"KW_BASE_URL_{role.upper()}"):
            m = replace(m, base_url=env[f"KW_BASE_URL_{role.upper()}"])
        models[role] = m

    return replace(cfg, limits=limits, models=models, sync=data.get("sync", {}),
                   channels=data.get("channels") or {}, notifications=data.get("notifications") or {})
