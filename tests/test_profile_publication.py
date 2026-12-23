from dataclasses import replace
from pathlib import Path

import pytest

from kwiki import prompts
from kwiki.config import load_config
from kwiki.profiles import effective_config, load_profile
from kwiki.publication import build_profile, published_config, publish_state, plan_update


def test_approved_draft_survives_original_config_and_rollback(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\n")
    original = load_config(path, env={})
    original.wiki_dir.mkdir(parents=True)
    (original.wiki_dir / "_index.md").write_text("old")
    selected = load_profile("personal")
    cfg, state = build_profile(original, selected)
    assert cfg.profile == "personal"
    assert plan_update(None, state, {}, approved=True).mode == "full"
    publish_state(original.wiki_dir, state)
    assert published_config(original).profile == "personal"
    follow, next_state = build_profile(original)
    assert follow.profile == "personal"
    assert next_state == state
    assert plan_update(state, next_state, {}, approved=False).mode == "skip"
    (original.wiki_dir / ".profile/active.json").unlink()
    assert published_config(original).profile == ""


def test_old_wiki_uses_legacy_until_approved(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: research\n")
    cfg = load_config(path, env={})
    cfg.wiki_dir.mkdir(parents=True)
    (cfg.wiki_dir / "_index.md").write_text("old")
    assert published_config(cfg).profile == ""
    _, candidate = build_profile(cfg)
    with pytest.raises(ValueError, match="preview"):
        plan_update(None, candidate, {}, approved=False, existing=True)


def test_qa_only_change_and_resume_fingerprint(tmp_path):
    path = tmp_path / "config.yaml"
    override = tmp_path / "prompts"
    override.mkdir()
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: general\nprompts_dir: {override}\n")
    cfg = load_config(path, env={})
    _, state = build_profile(cfg)
    publish_state(cfg.wiki_dir, state)
    (override / "qa_system.md").write_text("Changed")
    _, newer = build_profile(cfg)
    assert state["fingerprint"] != newer["fingerprint"]
    assert plan_update(state, newer, {}, approved=False).mode == "metadata"
    assert prompts.resolve_prompts(published_config(cfg)).load("qa_system") != "Changed"

@pytest.mark.asyncio
@pytest.mark.parametrize("profile_id,entity_type,rule", [
    ("personal", "work", "个人心得"), ("research", "paper", "观察周期"),
    ("engineering", "service", "生产证据"), ("general", "topic", "假设"),
])
async def test_builds_publish_and_keep_selected_profile(tmp_path, profile_id, entity_type, rule):
    from types import SimpleNamespace
    from kwiki.builds import Builds
    from kwiki.storage import read_json
    from test_pipeline_e2e import _resp, _tc

    class Model:
        async def create(self, messages, **kwargs):
            system = messages[0]["content"]
            if not any(m["role"] == "tool" for m in messages):
                if "文档提取 Agent" in system:
                    assert rule in system
                    return _resp(tool_calls=[_tc("write_file", {"path": "wiki/entities/book.md",
                        "content": f"---\nname: book\ndescription: Book\nmetadata:\n  type: {entity_type}\n---\n- A fact [source: book]\n"})])
                if "全局整理 Agent" in system:
                    return _resp(tool_calls=[_tc("write_file", {"path": "wiki/_index.md", "content": "[[book]]"})])
            return _resp("{}")

    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\n")
    cfg = load_config(path, env={})
    cfg.docs_dir.mkdir(parents=True)
    (cfg.docs_dir / "book.txt").write_text("Book")
    model = SimpleNamespace(chat=SimpleNamespace(completions=Model()))
    builds = Builds(lambda _: model)
    run = await builds.start(cfg, "full", profile=load_profile(profile_id))
    await builds.active
    job = read_json(cfg.runs_dir / run["run_id"] / "job.json")
    assert job["status"] == "completed", job
    assert published_config(cfg).profile == profile_id
    run = await builds.start(cfg, "incremental")
    await builds.active
    assert read_json(cfg.runs_dir / run["run_id"] / "report.json")["skipped"]


def test_cli_profile_preview_is_read_only(tmp_path, capsys):
    from kwiki.__main__ import main
    import json
    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: personal\n")
    cfg = load_config(path, env={})
    cfg.docs_dir.mkdir(parents=True)
    (cfg.docs_dir / "book.txt").write_text("Book")
    assert main(["-c", str(path), "profile", "preview"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["mode"] == "full" and preview["preview_id"]
    assert not cfg.wiki_dir.exists()


@pytest.mark.asyncio
async def test_legacy_prepared_run_cannot_resume_under_new_profile(tmp_path):
    from kwiki.builds import Builds
    from kwiki.storage import write_json, read_json
    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: general\n")
    cfg = load_config(path, env={})
    run = "a" * 32
    folder = cfg.runs_dir / run
    folder.mkdir(parents=True)
    write_json(folder / "job.json", {"run_id": run, "mode": "full", "label": "legacy",
                                    "prepared": True, "status": "failed"})
    builds = Builds()
    await builds.start(cfg, "full", resume=run)
    await builds.active
    job = read_json(folder / "job.json")
    assert job["status"] == "failed" and "legacy" in job["error"]
    assert not (folder / "inputs.json").exists()


def test_explicit_types_do_not_disappear_on_profile_choice(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("entity_types: [topic]\n")
    cfg = load_config(path, env={})
    with pytest.raises(ValueError, match="entity_types"):
        build_profile(cfg, load_profile("personal"))


def test_cli_snapshot_reads_one_committed_revision(tmp_path):
    from kwiki import worktree
    from kwiki.publication import pin_wiki

    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\nprofile: personal\n")
    cfg = load_config(path, env={})
    cfg.wiki_dir.mkdir(parents=True)
    (cfg.wiki_dir / "_index.md").write_text("Published")
    _, state = build_profile(cfg)
    publish_state(cfg.wiki_dir, state)
    head = worktree.initialize(cfg.wiki_dir)
    (cfg.wiki_dir / "_index.md").write_text("Uncommitted")
    snapshot, revision = pin_wiki(cfg, tmp_path / "query")
    assert revision == head
    assert (snapshot.wiki_dir / "_index.md").read_text() == "Published"
    assert snapshot.profile == "personal"


@pytest.mark.asyncio
async def test_approved_inputs_cannot_change_before_worker_starts(tmp_path):
    from kwiki import browse
    from kwiki.builds import Builds
    from kwiki.publication import corpus_digest, runtime_digest
    from kwiki.storage import read_json

    path = tmp_path / "config.yaml"
    path.write_text(f"workspace: {tmp_path}/ws\n")
    cfg = load_config(path, env={})
    cfg.docs_dir.mkdir(parents=True)
    (cfg.docs_dir / "a.txt").write_text("Old")
    spec = load_profile("personal")
    _, state = build_profile(cfg, spec)
    approval = {"base": browse.revision(cfg.wiki_dir), "corpus_digest": corpus_digest(cfg),
                "runtime_digest": runtime_digest(cfg), "fingerprint": state["fingerprint"]}
    (cfg.docs_dir / "a.txt").write_text("New")
    builds = Builds()
    run = await builds.start(cfg, "full", profile=spec, approval=approval)
    await builds.active
    job = read_json(cfg.runs_dir / run["run_id"] / "job.json")
    assert job["status"] == "failed" and "approved" in job["error"]
    assert not cfg.wiki_dir.joinpath(".profile/active.json").exists()
