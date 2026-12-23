import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

from kwiki import audit, lint, preview, worktree
from kwiki.config import Config
from kwiki.server import create_app, Decision

DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"


@pytest.fixture
def cfg(tmp_path):
    cfg = Config(workspace=tmp_path / "kb")
    for name in ("wiki", "data_room"):
        shutil.copytree(DEMO / name, cfg.workspace / name)
    return cfg


def test_identity_delta_and_resolution_lifetime(cfg):
    initial = audit.current(cfg)
    assert len(initial["issues"]) == 2
    assert not any(initial["delta"].values())
    first, second = initial["issues"].values()
    assert len(first["occurrences"]) == len(second["occurrences"]) == 2
    assert not first["ambiguous"]
    assert [s.get("source_line") for s in first["sources"]] == [9, 15]
    assert [s.get("source_line") for s in second["sources"]] == [10, 16]
    key = first["issue_id"]
    body = Decision(revision=initial["revision"], evidence_hash=first["evidence_hash"], seq=0,
                    status="resolved", reason="会议决定", conclusion="采用30分钟")
    event = audit.decision(initial, key, body, "Owner")
    audit.save(cfg, event, 0)
    with pytest.raises(audit.StaleDecision):
        audit.save(cfg, event, 0)
    event, = audit.events(cfg)
    pages = lint.load_wiki(cfg.wiki_dir)
    state = audit.view(initial, audit.events(cfg))
    annotated = audit.annotate(pages, state)
    assert "采用30分钟" in annotated["entities/order-service.md"]
    assert "采用30分钟" in annotated["escalations.md"]
    assert "采用30分钟" not in annotated["entities/payment-service.md"]
    assert pages == lint.load_wiki(cfg.wiki_dir)
    room = cfg.docs_dir.parent

    def update(name, files, before, rollback=False):
        return audit.snapshot(name, audit.extract(files, room), room, before, rollback)

    rewrite = {k: v.replace("要求支付回调超时", "明确要求支付回调超时") for k, v in pages.items()}
    same = update("same", rewrite, initial)
    assert not any(same["delta"].values())
    assert audit.view(same, [event])["issues"][0]["status"] == "resolved"
    changed = update("changed", {k: v.replace("=900", "=1200") for k, v in pages.items()}, same)
    assert changed["delta"]["changed"] == [key]
    assert audit.view(changed, [event])["issues"][0]["stale"]
    gone = update("gone", {}, initial)
    assert set(gone["delta"]["missing"]) == set(initial["issues"])
    assert not gone["delta"]["removed"]
    for source in first["sources"]:
        with (cfg.docs_dir / (source["doc_slug"] + ".txt")).open("w", encoding="utf8") as f:
            f.write("order.close_timeout_sec=1800")
    assert update("fixed", {}, initial)["delta"]["removed"] == [key]
    returned = update("return", pages, gone)
    assert key in returned["delta"]["returned"]
    assert audit.view(returned, [event])["issues"][0]["status"] == "open"
    assert audit.view(update("rollback", pages, same, True), [event])["issues"][0]["stale"]


def test_linking_an_old_issue_only_records_its_evidence(cfg):
    room = cfg.docs_dir.parent
    old = audit.current(cfg)
    now = audit.snapshot("new", audit.extract({"a.md": "CONFLICT: revised [source: a] [source: b]"}, room),
                         room, old)
    key, item = next(iter(now["issues"].items()))
    previous = now["delta"]["missing"][0]
    body = Decision(revision="new", evidence_hash=item["evidence_hash"], status="acknowledged", seq=0,
                    related_issue=previous)
    result = audit.decision(now, key, body, "Owner")
    assert result["related_evidence"] == old["issues"][previous]["text"]
    assert result["status"] == "acknowledged" and not result["conclusion"]
    with pytest.raises(ValueError):
        audit.decision(now, key, body.model_copy(update={"related_issue": key}), "Owner")


def test_structured_claims_validate_quotes_and_normalize_units(cfg):
    meta = dict(entity="order", field="timeout", scope="online", claims=[
        dict(source="prd-order-v2", value="30分钟", quote="30 分钟"),
        dict(source="design-order-v2", value="900秒", quote="order.close_timeout_sec=900")])

    def issue():
        text = "CONFLICT: 口径不同 [source: prd-order-v2] [source: design-order-v2] <!-- audit: " + json.dumps(meta) + " -->"
        return next(iter(audit.extract({"a.md": text}, cfg.docs_dir.parent).values()))

    original = issue()
    assert original["verified"] and original["sources"][0]["source_line"] == 9
    meta["claims"].reverse()
    meta["claims"][0]["value"] = "15分钟"
    assert issue()["evidence_hash"] == original["evidence_hash"]
    meta["claims"][0]["value"] = "至少15分钟"
    assert issue()["evidence_hash"] != original["evidence_hash"]
    meta["scope"] = "test"
    assert issue()["issue_id"] != original["issue_id"]
    meta["claims"][0]["quote"] = "不存在的引用"
    assert not issue()["verified"]


def test_only_one_added(cfg):
    room = cfg.docs_dir.parent
    def build(n):
        return audit.extract({"a.md": "\n".join(f"CONFLICT: key{i}.timeout=30 [source: a] [source: b]"
                                                 for i in range(n))}, room)
    base = audit.snapshot("A", build(15), room)
    new = audit.snapshot("B", build(16), room, base)
    assert len(new["delta"]["added"]) == 1
    assert sum(map(len, new["delta"].values())) == 1


@pytest.mark.asyncio
async def test_api_optimistic_write_permissions_and_preview_isolation(cfg, tmp_path, monkeypatch):
    settings = tmp_path / "cfg.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(cfg.workspace)}))
    monkeypatch.setenv("KW_AUDIT_TOKENS", '{"reviewer":"example-token"}')
    head = worktree.initialize(cfg.wiki_dir)

    async def create(**kwargs):
        result = [{"id": 0, "kind": "new", "reason": "冲突", "evidence": [0]},
                  {"id": 1, "kind": "new", "reason": "伪造", "evidence": [999]}]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])

    app = create_app(settings, client_factory=lambda _: SimpleNamespace(chat=SimpleNamespace(
        completions=SimpleNamespace(create=create))))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        info = (await c.get("/api/wiki/conflicts")).json()
        assert info["issue_count"] == 2 and info["count"] == 4
        item = info["issues"][0]
        url = "/api/wiki/conflicts/" + item["issue_id"] + "/events"
        fields = dict(revision=info["revision"], seq=0, evidence_hash=item["evidence_hash"],
                      status="resolved", reason="评审", conclusion="采用30分钟")
        assert (await c.post(url, json=fields)).status_code == 403
        c.headers["Authorization"] = "Bearer example-token"
        assert (await c.post(url, json=fields)).status_code == 200
        assert (await c.post(url, json=fields)).status_code == 409
        page = (await c.get("/api/wiki/page/entities/order-service.md")).json()
        assert page["issues"][0]["history"][0]["actor"] == "reviewer"
        before = {p: p.read_bytes() for p in cfg.workspace.rglob("*") if p.is_file() and ".git" not in p.parts}
        result = (await c.post("/api/audits/preview", json={"text": preview.SAMPLE})).json()
        assert result["mode"] == "model" and result["checked"] == 1 and result["unchecked"] == 2
        assert result["rows"][1]["kind"] == "unknown"
        assert (await c.post("/api/audits/preview", json={"text": preview.SAMPLE, "replay": True})).status_code == 400
        assert before == {p: p.read_bytes() for p in cfg.workspace.rglob("*") if p.is_file() and ".git" not in p.parts}
        assert worktree.git(cfg.wiki_dir, "rev-parse", "HEAD") == head

        pinned, v1 = audit.pin(cfg, tmp_path / "pinned")
        assert "采用30分钟" in pinned[item["path"]]
        assert "采用30分钟" not in (cfg.wiki_dir / item["path"]).read_text(encoding="utf8")
        fields.update(status="open", seq=page["issues"][0]["seq"])
        assert (await c.post(url, json=fields)).status_code == 200
        reopened, v2 = audit.pin(cfg, tmp_path / "reopened")
        assert v1 != v2 and "采用30分钟" not in reopened[item["path"]]


def test_first_git_publication_preserves_an_existing_library_decision(cfg):
    before = audit.current(cfg)
    key, item = next(iter(before["issues"].items()))
    body = Decision(revision=before["revision"], seq=0, evidence_hash=item["evidence_hash"],
                    status="resolved", conclusion="结论", reason="评审记录")
    audit.save(cfg, audit.decision(before, key, body, "Owner"), 0)
    head = audit.initialize(cfg)
    state = audit.view(audit.current(cfg), audit.events(cfg))
    assert state["revision"] == "git:" + head and state["issues"][0]["status"] == "resolved"


@pytest.mark.asyncio
async def test_demo_replay_is_explicit_and_only_for_the_sample():
    app = create_app(DEMO.parent / "demo_config.yaml")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        path = "/api/audits/preview"
        report = (await c.post(path, json={"text": preview.SAMPLE, "replay": True})).json()
        assert [r["kind"] for r in report["rows"]] == ["new", "existing", "consistent"]
        assert (await c.post(path, json={"text": "other", "replay": True})).status_code == 400
