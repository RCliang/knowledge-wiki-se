"""Local profile drafts and previews. Only Builds can publish a selected profile."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from . import browse, lint, publication, worktree
from .profiles import ProfileSpec, digest, load_profile
from .incremental import doc_changes
from .storage import read_json, write_json


def draft_path(cfg, draft_id):
    if not re.fullmatch(r"[0-9a-f]{32}", draft_id):
        raise LookupError("unknown profile draft")
    return cfg.workspace / "profiles/drafts" / f"{draft_id}.json"


def get_draft(cfg, draft_id):
    value = read_json(draft_path(cfg, draft_id))
    if value is None:
        raise LookupError("unknown profile draft")
    return value


def save_draft(cfg, draft):
    write_json(draft_path(cfg, draft["draft_id"]), draft)
    return draft


def draft_in_use(cfg, draft, active_run_id=None):
    applied = draft.get("applied")
    if not applied:
        return False
    job = read_json(cfg.runs_dir / applied["run_id"] / "job.json", {})
    return job.get("status") == "completed" or applied["run_id"] == active_run_id


def latest_draft(cfg, active_run_id=None):
    paths = sorted((cfg.workspace / "profiles/drafts").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    record = read_json(paths[0]) if paths else None
    return record if record and not draft_in_use(cfg, record, active_run_id) else None


def create_draft(cfg, profile_id, version):
    active = publication.active_state(cfg.wiki_dir)
    selected = active["profile"] if active else None
    spec = (ProfileSpec.model_validate(selected) if selected and
            (selected["id"], selected["version"]) == (profile_id, version) else load_profile(profile_id, version))
    return save_draft(cfg, {"draft_id": uuid.uuid4().hex, "revision": 1,
                            "profile": spec.payload(), "corpus_digest": publication.corpus_digest(cfg)})


def revised_draft(cfg, draft, profile):
    spec = ProfileSpec.model_validate(profile)
    if (spec.id, spec.version) != (draft["profile"]["id"], draft["profile"]["version"]):
        raise ValueError("create a fresh draft to switch the base profile")
    draft = {**draft, "profile": spec.payload(), "revision": draft["revision"] + 1,
             "corpus_digest": publication.corpus_digest(cfg)}
    draft.pop("preview", None)
    draft.pop("applied", None)
    draft.pop("discovery", None)
    return draft


def update_draft(cfg, draft, profile):
    return save_draft(cfg, revised_draft(cfg, draft, profile))


def without_suggestions(draft):
    """Undo only unchanged recommendations; keep explicit edits outside those suggestions."""
    profile = ProfileSpec.model_validate(draft["profile"]).payload()
    proposal = draft.get("proposal")
    if not proposal or "base_profile" not in proposal:
        return ProfileSpec.model_validate(profile)
    original, proposed = proposal["base_profile"], proposal["recommended_profile"]
    for field in ("entity_types", "relations"):
        for key in proposed[field].keys() - original[field].keys():
            if profile[field].get(key) == proposed[field][key]:
                profile[field].pop(key, None)
    types = profile["entity_types"].keys()
    profile["relations"] = {key: value for key, value in profile["relations"].items()
                            if set(value["from"] + value["to"]) <= types}
    profile["templates"] = {key: value for key, value in profile["templates"].items() if key in types}
    return ProfileSpec.model_validate(profile)


def reset_suggestions(cfg, draft):
    profile = without_suggestions(draft)
    updated = revised_draft(cfg, draft, profile.payload())
    updated.pop("proposal", None)
    return save_draft(cfg, updated)


def preview_draft(cfg, draft):
    spec = ProfileSpec.model_validate(draft["profile"])
    active = publication.active_state(cfg.wiki_dir)
    conflicts = publication.choice_conflicts(cfg, spec)
    candidate = None
    if not conflicts and not cfg.profile_error:
        _, candidate = publication.build_profile(cfg, spec)
    pages = lint.load_wiki(cfg.wiki_dir)
    existing = bool(pages)
    types = {lint.entity_type_of(text) for path, text in pages.items() if path.startswith("entities/")}
    docs = sorted(cfg.docs_dir.glob("*.txt"))
    chars = sum(p.stat().st_size for p in docs)
    texts = [p.read_text(encoding="utf-8", errors="replace") for p in docs]
    actual_chars = sum(map(len, texts))
    # Each reason is kept as the message it always was, and named beside it for a page that says it
    # in the reader's language. The names are not part of what the preview id is made of.
    blockers, named_reasons = [], []

    def block(code, message, **params):
        blockers.append(message)
        named_reasons.append({"code": code, "message": message, "params": params})

    for key in conflicts:
        block("blocker.config_conflict", f"领域选择与显式配置 {key} 不一致，请在高级配置中调整或在草稿中保留相同的值", key=key)
    if cfg.profile_error:
        block("blocker.invalid_profile", f"领域配置无效，请先修正配置：{cfg.profile_error}", error=cfg.profile_error)

    def readable(text):
        return any(line.strip() for line in text.splitlines() if not line.startswith("[SOURCE:"))
    proposal = draft.get("proposal", {})
    if proposal.get("evidence") and (proposal.get("corpus_digest") != publication.corpus_digest(cfg)
                                      or proposal.get("base") != browse.revision(cfg.wiki_dir)
                                      or proposal.get("runtime_digest") != publication.runtime_digest(cfg)):
        block("blocker.discovery_stale", "推荐使用的资料、版本或模型配置已变化，请重新推荐或恢复推荐前结构")
    if draft.get("discovery", {}).get("status") == "running":
        block("blocker.discovery_running", "结构推荐仍在进行")
    if not any(readable(text) for text in texts):
        block("blocker.no_documents", "没有可用于构建的资料")
    if not cfg.git_snapshots:
        block("blocker.git_required", "领域配置需要 Git 版本管理")
    previous_id = worktree.corpus_id(cfg.wiki_dir) if (cfg.wiki_dir / ".git").exists() else None
    previous = cfg.runs_dir / previous_id / "stage/data_room/docs" if previous_id else None
    changes = doc_changes(cfg.docs_dir, previous if previous and previous.is_dir() else None)
    plan = publication.plan_update(active, candidate, changes, approved=True, existing=existing) if candidate else publication.UpdatePlan("full")
    if previous and not previous.is_dir():
        plan = publication.UpdatePlan("full", ("previous source snapshot unavailable",))

    payload = {"draft_id": draft["draft_id"], "revision": draft["revision"],
               "base": browse.revision(cfg.wiki_dir), "corpus_digest": publication.corpus_digest(cfg),
               "fingerprint": candidate["fingerprint"] if candidate else digest(spec.payload()), "runtime_digest": publication.runtime_digest(cfg), "mode": plan.mode,
               "documents": len(docs), "input_bytes": chars,
               "estimated_input_tokens": int(actual_chars / cfg.chars_per_token),
               "affected_pages": len(pages),
               "removed_types": sorted(types - spec.entity_types.keys()),
               "blockers": blockers}
    return {**payload, "preview_id": digest(payload), "blocker_codes": named_reasons}


def prepare_application(cfg, draft, preview, key):
    """Persist the chosen run ID before launching it so a repeated request can recover after a crash."""
    run_id = digest([draft["draft_id"], draft["revision"], preview["preview_id"], key])[:32]
    draft = {**draft, "applied": {"key": key, "preview_id": preview["preview_id"], "run_id": run_id}}
    save_draft(cfg, draft)
    approval = {name: preview[name] for name in ("base", "corpus_digest", "runtime_digest", "fingerprint")}
    return run_id, approval


def model_failure(exc) -> str:
    """Why a request to the model did not succeed, as a page can name it: the credentials, the
    model's name, the way to it, its silence, or anything else."""
    status = getattr(exc, "status_code", None)
    name = type(exc).__name__
    if status in (401, 403):
        return "model.auth"
    if status == 404:
        return "model.not_found"
    if "Timeout" in name or "timeout" in str(exc).lower():
        return "model.timeout"
    if "Connection" in name or "ConnectError" in name:
        return "model.unreachable"
    return "model.request_failed"


async def check_model(cfg, client_factory):
    from .pipeline import default_client_factory

    model = cfg.model_for("extract")
    client = None
    result = {"model": model.model, "text": "unknown", "tools": "unknown",
              "vision": "unknown", "streaming": "unknown"}
    args = {"model": model.model, "max_tokens": min(model.max_tokens, 128), "temperature": 0}
    if model.extra_body:
        args["extra_body"] = model.extra_body
    try:
        client = client_factory(model)
        response = await client.chat.completions.create(**args, messages=[{"role": "user", "content": "Reply OK."}])
        result["text"] = "ok" if response.choices[0].message.content else "failed"
        tool = {"type": "function", "function": {"name": "probe", "description": "Return a test value",
                                                  "parameters": {"type": "object", "properties": {}, "required": []}}}
        messages = [{"role": "user", "content": "Call the probe function now, then repeat the exact value it returns."}]
        response = await client.chat.completions.create(**args, messages=messages, tools=[tool], tool_choice="auto")
        calls = response.choices[0].message.tool_calls or []
        if calls and calls[0].function.name == "probe":
            call = calls[0]
            import json
            if json.loads(call.function.arguments) != {}:
                raise ValueError("probe returned unexpected arguments")
            messages.extend([{"role": "assistant", "tool_calls": [{"id": call.id, "type": "function",
                "function": {"name": "probe", "arguments": call.function.arguments}}]},
                {"role": "tool", "tool_call_id": call.id, "content": "KWIKI_TOOL_PROBE_RESULT"}])
            final = await client.chat.completions.create(**args, messages=messages)
            result["tools"] = "ok" if "KWIKI_TOOL_PROBE_RESULT" in (final.choices[0].message.content or "") else "failed"
        else:
            result["tools"] = "failed"
    except Exception as exc:
        result["error_code"] = model_failure(exc)
        result["error"] = f"{type(exc).__name__}: 模型请求未成功，请检查模型地址、凭据或工具调用支持"
        key = "tools" if result["text"] == "ok" else "text"
        result[key] = "failed"
    finally:
        if client is not None and client_factory is default_client_factory:
            await client.close()
    return result


def overview(cfg):
    files = lint.load_wiki(cfg.wiki_dir)
    tree = browse.tree(files)
    entries = []
    names = {Path(name).stem: name for name in files if name.startswith("entities/")}
    for slug in lint.WIKILINK.findall(files.get("_index.md", "")):
        if slug in names and names[slug] not in entries:
            entries.append(names[slug])
    available = [page for group in tree["groups"] for page in group["pages"] if page["path"].startswith("entities/")]
    by_path = {page["path"]: page for page in available}
    selected = [by_path[path] for path in entries[:5]] or available[:5]
    conflicts = browse.conflicts(files, {})
    change = None
    if (cfg.wiki_dir / ".git").exists():
        try:
            sha, date, subject = worktree.git(cfg.wiki_dir, "log", "-1", "--format=%H%n%cI%n%s").split("\n", 2)
            change = {"sha": sha, "date": date, "subject": subject}
        except ValueError:
            pass
    return {"revision": browse.revision(cfg.wiki_dir), "entries": selected,
            "groups": [{"type": key, "count": sum((page["entity_type"] or "unknown") == key for page in available)}
                       for key in sorted({page["entity_type"] or "unknown" for page in available})],
            "entity_count": len(available), "conflict_mentions": conflicts["count"], "latest_change": change,
            "open_questions": [path for path in files if path.startswith("open_questions/")]}


def edit_model_yaml(text: str, values: dict[str, str]) -> str:
    """Replace only the selected default-model values in the original YAML."""
    import json
    import yaml
    from yaml.nodes import MappingNode, ScalarNode

    root = yaml.compose(text)
    if root is not None and not isinstance(root, MappingNode):
        raise ValueError("configuration must be a mapping")
    node = next((value for key, value in root.value if key.value == "default_model"), None) if root else None
    if node is None:
        if root and root.flow_style:
            raise ValueError("use a block mapping in the configuration page")
        return text.rstrip("\n") + "\ndefault_model:\n" + "".join(
            f"  {key}: {json.dumps(value, ensure_ascii=False)}\n" for key, value in values.items())
    if not isinstance(node, MappingNode):
        raise ValueError("default_model must be a mapping")
    if node.flow_style:
        original = yaml.safe_load(text).get("default_model", {})
        replacement = yaml.safe_dump({**original, **values}, default_flow_style=True, allow_unicode=True).strip()
        return text[:node.start_mark.index] + replacement + text[node.end_mark.index:]
    changes = []
    pending = dict(values)
    for key, value in node.value:
        if key.value in pending:
            if not isinstance(value, ScalarNode):
                raise ValueError(f"default_model.{key.value} must be a scalar")
            changes.append((value.start_mark.index, value.end_mark.index,
                            json.dumps(pending.pop(key.value), ensure_ascii=False)))
    if pending:
        first = node.value[0][0].start_mark
        index = first.index - first.column
        addition = "".join(f"{' ' * first.column}{key}: {json.dumps(value, ensure_ascii=False)}\n"
                           for key, value in pending.items())
        changes.append((index, index, addition))
    for start, end, replacement in sorted(changes, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text
