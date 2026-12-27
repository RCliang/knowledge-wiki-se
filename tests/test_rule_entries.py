"""One rule across the entrances. What the REST routes give and what the MCP tools give is the same
reading, fixed under one view lock: no model is made, nothing is written, and who is asking decides
whose decisions are seen. The seven acceptance scenes of the P0 plan, as the interfaces can be asked
about them, and the ways the entrances refuse."""
import contextlib
import json
import shutil
from pathlib import Path

import httpx
import pytest
import yaml

from kwiki import audit, worktree
from kwiki.config import Config
from kwiki.readings import rule_refs
from kwiki.server import create_app
from test_mcp import READ, OPERATE, Caller

DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"
TOKEN = "reviewer-token-0123456789"
SCOPE = "普通订单"
KEY = "order.close_timeout_sec"
PAGE = "entities/order-service.md"
FIELDS = {"knowledge_revision", "decision_seq", "effective_decision_digest", "verification_status"}
RULE = {"issue_id", "topic", "text", "active", "status", "stale", "ambiguous", "change", "seq", "evidence_hash",
        "evidence_status", "requested_scope", "scope_match", "review_reasons", "current_decision",
        "applicable_decision", "occurrences", "sources", "snapshot"}


class Never:
    """The model, for readings that must never reach it: each construction is counted, and fails."""

    made = 0

    def __call__(self, model):
        type(self).made += 1
        raise AssertionError("a reading reached the model")


def library(tmp_path, factory=Never(), **options):
    """A service on a copy of the demo library as an ordinary workspace of its own — not the built-in
    demo, so its decisions are on record for every entrance — with `/mcp` open to the two tokens."""
    for name in ("wiki", "data_room"):
        shutil.copytree(DEMO / name, tmp_path / "ws" / name)
    settings = tmp_path / "config.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "ws"), "mcp_token": READ,
                                        "mcp_operate_token": OPERATE, **options}), encoding="utf-8")
    return create_app(settings, client_factory=factory)


@contextlib.asynccontextmanager
async def running(app):
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
        yield api


def files_of(folder):
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*")
            if path.is_file() and ".git" not in path.parts}


async def issue_of(api, q=KEY):
    """The issue a search for `q` stands at, found by its rule references — never assumed."""
    found = (await api.get("/api/wiki/search", params={"q": q})).json()
    return found["rule_refs"][0]["issue_ids"][0], found


async def rule_of(api, issue, scope=...):
    params = {} if scope is ... else ({"scope": scope} if scope is not None else {})
    response = await api.get(f"/api/wiki/rules/{issue}", params=params)
    assert response.status_code == 200, f"{response.request.url} → {response.text[:200]}"
    return response.json()


async def decide(api, rule, **fields):
    """A ruling on record, sent the way the review page sends it."""
    body = {**dict(revision=rule["snapshot"]["knowledge_revision"], seq=rule["seq"], evidence_hash=rule["evidence_hash"],
                   status="resolved", conclusion="30 分钟", reason="采用产品需求", scope=SCOPE), **fields}
    return await api.post(f"/api/wiki/conflicts/{rule['issue_id']}/events", json=body,
                          headers={"Authorization": f"Bearer {TOKEN}"})


@pytest.fixture
def reviewer(monkeypatch):
    monkeypatch.setenv("KW_AUDIT_TOKENS", json.dumps({"reviewer": TOKEN}))


@pytest.mark.asyncio
async def test_t1_before_a_decision_both_sides_are_shown_and_nothing_is_chosen(tmp_path, reviewer):
    never = Never()
    async with running(library(tmp_path, never)) as api:
        issue, found = await issue_of(api)
        # The lines the search returned that are the issue's place are named, and nothing else is.
        assert found["rule_refs"] == [
            {"path": PAGE, "line": 21, "issue_ids": [issue]}, {"path": "escalations.md", "line": 10, "issue_ids": [issue]}]
        assert set(found["snapshot"]) == FIELDS and found["snapshot"]["decision_seq"] == 0
        # A rule reference is always one of the returned hits, by path and line — and a page listed by
        # its name alone, which has no line, gets none: the caller reads the page for that.
        assert all((ref["path"], ref["line"]) in {(h["path"], h["line"]) for h in found["hits"]}
                   for ref in found["rule_refs"])
        # The page the tester opens: both sides, where each is written in the original, nothing chosen.
        page = (await api.get("/api/wiki/page/" + PAGE)).json()
        assert page["snapshot"] == found["snapshot"] and [i["issue_id"] for i in page["issues"]] == [issue]
        # A page listed by its name alone, which has no line, gets no rule reference.
        assert rule_refs(page["issues"], []) == [] and rule_refs(page["issues"], [{"path": PAGE, "line": 20}]) == []
        one, = page["issues"]
        assert (one["status"], one["active"], one["stale"], one["ambiguous"]) == ("open", True, False, False)
        assert one["current_decision"] is None and one["applicable_decision"] is None
        assert one["scope_match"] == "not_applicable" and one["requested_scope"] is None
        assert one["review_reasons"] == ["unresolved", "evidence_pending"] and one["evidence_status"] == "pending"
        assert [(s["doc_slug"], s["source_line"], s["approximate"]) for s in one["sources"]] == [
            ("prd-order-v2", 9, True), ("design-order-v2", 15, True)]  # the PRD's line, the design's line
        assert [(s["path"], s["line"]) for s in one["occurrences"]] == [(PAGE, 21), ("escalations.md", 10)]
        # The same issue on the escalations page, once, beside the other one.
        summary = (await api.get("/api/wiki/page/escalations.md")).json()
        assert len({i["issue_id"] for i in summary["issues"]}) == len(summary["issues"]) == 2
        assert [i["status"] for i in summary["issues"]] == ["open", "open"]
        # The rule, asked about by itself, for the tester's scope.
        rest = await rule_of(api, issue, SCOPE)
        assert set(rest) == RULE and rest["snapshot"] == found["snapshot"]
        assert rest["topic"] == ["setting", KEY] and "30 分钟" in rest["text"] and "900" in rest["text"]
        assert (rest["active"], rest["status"], rest["scope_match"]) == (True, "open", "not_applicable")
        assert rest["current_decision"] is None and rest["applicable_decision"] is None
        assert rest["requested_scope"] == SCOPE and rest["review_reasons"] == ["unresolved", "evidence_pending"]
        assert rest["occurrences"] == [{"path": PAGE, "line": 21}, {"path": "escalations.md", "line": 10}]
        assert [(s["source_line"], s["approximate"]) for s in rest["sources"]] == [(9, True), (15, True)]
        assert all(s["title"] and s["quote"] and "url" not in s for s in rest["sources"])  # local documents: no link
        assert "30 分钟" in rest["sources"][0]["quote"] and "order.close_timeout_sec=900" in rest["sources"][1]["quote"]

        # The agent's way in gives the same readings, and makes no model.
        caller = Caller(api, READ)
        refused, told = await caller.tool("search_wiki", query=KEY)
        assert not refused and told == found
        refused, told = await caller.tool("read_wiki_page", path=PAGE)
        assert not refused and told == page
        refused, told = await caller.tool("get_rule_context", issue_id=issue, scope=SCOPE)
        assert not refused and told == rest
        refused, status = await caller.tool("get_wiki_status")
        assert not refused and status["decision_seq"] == 0 and status["built"] is True
        assert (await api.get("/api/wiki/revision")).json() == {"revision": rest["snapshot"]["knowledge_revision"], "decision_seq": 0}
        assert never.made == 0


@pytest.mark.asyncio
async def test_t2_a_decision_is_read_the_same_way_from_every_entrance(tmp_path, reviewer):
    never = Never()
    async with running(library(tmp_path, never)) as api:
        issue, before = await issue_of(api)
        open_ = await rule_of(api, issue, SCOPE)
        assert (await decide(api, open_)).status_code == 200
        rest = await rule_of(api, issue, SCOPE)
        # Scope, conclusion, reason, who and when: all from the record, and the divergence is still there.
        assert rest["status"] == "resolved" and not rest["stale"] and rest["active"]
        assert rest["current_decision"] == rest["applicable_decision"] == {
            "seq": 1, "conclusion": "30 分钟", "reason": "采用产品需求", "scope": SCOPE,
            "actor": "reviewer", "at": rest["current_decision"]["at"]}
        assert (rest["scope_match"], rest["review_reasons"], rest["evidence_status"]) == ("exact", ["evidence_pending"], "pending")
        assert len(rest["sources"]) == 2 and rest["occurrences"] == open_["occurrences"]
        assert rest["snapshot"]["knowledge_revision"] == before["snapshot"]["knowledge_revision"]
        assert rest["snapshot"]["decision_seq"] == 1
        assert rest["snapshot"]["effective_decision_digest"] != before["snapshot"]["effective_decision_digest"]
        # The 18th minute: a rule of 30 minutes, exact for this scope, is what a caller needs to say
        # it has not run out — and nothing here speaks of a deployment.
        page = (await api.get("/api/wiki/page/" + PAGE)).json()
        assert page["issues"][0]["current_decision"] == rest["current_decision"]
        assert page["issues"][0]["applicable_decision"] is None  # a page asks about no scope
        assert page["snapshot"] == rest["snapshot"]
        conflicts = (await api.get("/api/wiki/conflicts")).json()
        assert conflicts["snapshot"] == rest["snapshot"] and conflicts["decision_version"] == 1
        listed, = [i for i in conflicts["issues"] if i["issue_id"] == issue]
        assert listed["current_decision"] == rest["current_decision"] and len(listed["history"]) == 1
        caller = Caller(api, READ)
        refused, told = await caller.tool("get_rule_context", issue_id=issue, scope=SCOPE)
        assert (not refused) and (told["issue_id"], told["snapshot"], told["current_decision"]) == (
            rest["issue_id"], rest["snapshot"], rest["current_decision"])
        refused, listed_mcp = await caller.tool("list_conflicts")
        assert not refused and [i["current_decision"] for i in listed_mcp["issues"] if i["issue_id"] == issue] == [rest["current_decision"]]
        assert never.made == 0


@pytest.mark.asyncio
async def test_t4_another_scope_or_none_at_all_cannot_borrow_the_decision(tmp_path, reviewer):
    async with running(library(tmp_path)) as api:
        issue, _ = await issue_of(api)
        assert (await decide(api, await rule_of(api, issue, SCOPE))).status_code == 200
        caller = Caller(api, READ)
        for asked, expected in (("特殊订单", "mismatch"), (None, "unspecified"), ("   ", "unspecified")):
            rest = await rule_of(api, issue, asked)
            # The scope the team named stays visible; it is not lent to a wider question.
            assert (rest["scope_match"], rest["applicable_decision"]) == (expected, None)
            assert rest["current_decision"]["scope"] == SCOPE and rest["current_decision"]["conclusion"] == "30 分钟"
            assert rest["review_reasons"] == sorted(["evidence_pending", "scope_" + expected], key=audit.REVIEW_REASONS.index)
            refused, told = await caller.tool("get_rule_context", issue_id=issue, **({} if asked is None else {"scope": asked}))
            assert not refused and told == rest


@pytest.mark.asyncio
async def test_t3_a_draft_is_compared_with_what_is_in_force_and_changes_nothing(tmp_path, reviewer):
    async with running(library(tmp_path)) as api:
        issue, _ = await issue_of(api)
        assert (await decide(api, await rule_of(api, issue, SCOPE))).status_code == 200
        rule = await rule_of(api, issue, SCOPE)
        page = (await api.get("/api/wiki/page/" + PAGE)).json()
        workspace = tmp_path / "ws"
        before = files_of(workspace)
        report = (await api.post("/api/audits/preview", json={"text": "普通订单拟改为 20 分钟", "retrieve_only": True})).json()
        # Retrieval alone: nothing is judged that a model would have judged.
        assert report["mode"] == "retrieval" and {row["kind"] for row in report["rows"]} == {"unknown"}
        assert all("context" not in row and "wiki" not in row for row in report["rows"])
        assert report["revision"] == rule["snapshot"]["knowledge_revision"] and report["decision_version"] == 1
        assert report["snapshot"] == rule["snapshot"]
        # The passage was matched to lines of the wiki; the ones the issue stands at name it, as a
        # candidate — once per issue, at the first of its places that was matched.
        row, = [row for row in report["rows"] if row["rule_candidates"]]
        assert row["claim"] == "普通订单拟改为 20 分钟"
        assert row["rule_candidates"] == [{"issue_id": issue, "path": PAGE, "line": 21}]
        assert report["rules"][issue]["current_decision"] == rule["current_decision"]  # the 30 minutes in force
        assert report["rules"][issue]["applicable_decision"] is None  # a comparison names no scope of its own
        assert "decision" not in report["rules"][issue]  # and nothing is history while the ruling holds
        # Before and after: revision, number, digest, the page and the decision in force are as they were.
        assert await rule_of(api, issue, SCOPE) == rule
        assert (await api.get("/api/wiki/page/" + PAGE)).json() == page
        assert files_of(workspace) == before


@pytest.mark.asyncio
async def test_t5_evidence_that_moves_takes_the_decision_with_it(tmp_path, reviewer):
    workspace = tmp_path / "ws"
    app = library(tmp_path)
    head = worktree.initialize(workspace / "wiki")  # published under Git, as a build leaves it
    cfg = Config(workspace=workspace)
    async with running(app) as api:
        issue, _ = await issue_of(api)
        assert (await decide(api, await rule_of(api, issue, SCOPE))).status_code == 200
        decided = await rule_of(api, issue, SCOPE)

        def publish(message, *changes):
            """A publication as a build makes it: the candidate is indexed against what stood before
            it, and the switch is made under the view lock."""
            wiki = workspace / "wiki"
            with app.state.builds.view_lock:
                before = audit.current(cfg)
                for path, change in changes:
                    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")
                worktree.git(wiki, "add", "-A")
                worktree.git(wiki, "commit", "-q", "-m", message)
                audit.prepare(cfg, before, "git:" + worktree.git(wiki, "rev-parse", "HEAD"), wiki, workspace / "data_room")

        def restated(path):
            return lambda text: "\n".join(line for line in text.split("\n") if "CONFLICT:" not in line)

        # The design's figure moves on this page alone: the two places that state the issue now say
        # different things, which is a reason to review before anything else.
        publish("evidence moved on one page", (workspace / "wiki" / PAGE, lambda text: text.replace("=900", "=1200")))
        unclear = await rule_of(api, issue, SCOPE)
        assert unclear["ambiguous"] and unclear["current_decision"] is None and unclear["change"] == "changed"
        assert unclear["review_reasons"] == ["stale", "ambiguous", "evidence_pending"]
        # The same figure moves everywhere the issue is stated, and in the document behind it.
        publish("evidence moved everywhere",
                (workspace / "wiki" / PAGE, lambda text: text.replace("=900", "=1200")),
                (workspace / "wiki" / "escalations.md", lambda text: text.replace("=900", "=1200")))
        design = workspace / "data_room/docs/design-order-v2.txt"
        design.write_text(design.read_text(encoding="utf-8").replace("=900", "=1200"), encoding="utf-8")
        moved = await rule_of(api, issue, SCOPE)
        assert moved["stale"] and moved["active"] and moved["status"] == "open"
        assert moved["current_decision"] is None and moved["applicable_decision"] is None
        assert moved["review_reasons"] == ["stale", "evidence_pending"]
        assert moved["snapshot"]["knowledge_revision"] != decided["snapshot"]["knowledge_revision"]
        assert moved["snapshot"]["effective_decision_digest"] == audit.digest([])
        # A new copy for an answer does not get the old ruling written into it.
        pinned = audit.pin_view(cfg, workspace / "copy", audit.events(cfg))
        assert pinned.decisions == [] and "采用产品需求" not in pinned.pages[PAGE]
        assert pinned.snapshot["effective_decision_digest"] == audit.digest([])
        # The page tells the reader to review first, and keeps the old ruling only as history.
        shown, = [i for i in (await api.get("/api/wiki/page/" + PAGE)).json()["issues"]]
        assert shown["stale"] and shown["current_decision"] is None and len(shown["history"]) == 1
        # A draft checked now is compared with no decision in force; the old ruling is offered as
        # history alone, and nothing else of the record travels with it.
        report = (await api.post("/api/audits/preview", json={"text": "普通订单拟改为 20 分钟", "retrieve_only": True})).json()
        standing = report["rules"][issue]
        assert standing["stale"] and standing["current_decision"] is None
        assert standing["decision"]["historical"] and standing["decision"]["conclusion"] == "30 分钟"
        assert not {"history", "sources", "publications"} & set(standing)
        # The issue gone from the wiki altogether is answered as inactive, not as not found.
        publish("issue gone", (workspace / "wiki" / PAGE, restated(PAGE)),
                (workspace / "wiki" / "escalations.md",
                 lambda text: "\n".join(line for line in text.split("\n") if "order.close_timeout_sec" not in line)))
        gone = await rule_of(api, issue, SCOPE)
        assert gone["active"] is False and gone["change"] == "missing"
        assert gone["current_decision"] is None and gone["review_reasons"][0] == "inactive"
        assert len(gone["sources"]) == 2  # its evidence is still readable as it was
        # Rolled back: the issue returns, and the record of it is not picked up again.
        rolled = await api.post("/api/wiki/rollback", json={"sha": head})
        assert rolled.status_code == 200 and rolled.json()["sha"]
        back = await rule_of(api, issue, SCOPE)
        assert back["active"] and back["change"] == "returned" and back["stale"]
        assert back["current_decision"] is None and back["review_reasons"] == ["stale", "evidence_pending"]
        listed = (await api.get("/api/wiki/conflicts")).json()
        assert listed["rollback"] is True
        assert listed["issues"][0]["review_reasons"] == ["stale", "evidence_pending"]

@pytest.mark.asyncio
async def test_t6_a_decision_changed_elsewhere_is_read_anew_without_a_rebuild(tmp_path, reviewer):
    async with running(library(tmp_path)) as api:
        issue, _ = await issue_of(api)
        first = await rule_of(api, issue, SCOPE)
        assert (await decide(api, first)).status_code == 200
        second = await rule_of(api, issue, SCOPE)
        # Another window rules differently; the wiki is not rebuilt.
        assert (await decide(api, second, seq=second["seq"], conclusion="25 分钟")).status_code == 200
        third = await rule_of(api, issue, SCOPE)
        assert third["current_decision"]["conclusion"] == "25 分钟" and third["current_decision"]["seq"] == 2
        assert third["snapshot"]["knowledge_revision"] == second["snapshot"]["knowledge_revision"]
        assert third["snapshot"]["decision_seq"] == 2
        assert third["snapshot"]["effective_decision_digest"] != second["snapshot"]["effective_decision_digest"]
        assert (await api.get("/api/wiki/revision")).json() == {
            "revision": second["snapshot"]["knowledge_revision"], "decision_seq": 2}
        # The page is where it was, told with the new ruling; what was read before is not served again.
        page = (await api.get("/api/wiki/page/" + PAGE)).json()
        assert page["markdown"].count("CONFLICT:") == 1 and page["issues"][0]["current_decision"]["conclusion"] == "25 分钟"
        assert page["snapshot"] == third["snapshot"]
        caller = Caller(api, READ)
        assert (await caller.tool("get_rule_context", issue_id=issue, scope=SCOPE))[1] == third
        # An acknowledgement elsewhere moves the number alone: the digest holds, the reading is still new.
        other, = [i for i in (await api.get("/api/wiki/conflicts")).json()["issues"] if i["issue_id"] != issue]
        body = dict(revision=third["snapshot"]["knowledge_revision"], seq=other["seq"], evidence_hash=other["evidence_hash"],
                    status="acknowledged", reason="已知悉", conclusion="", scope="")
        assert (await api.post(f"/api/wiki/conflicts/{other['issue_id']}/events", json=body,
                               headers={"Authorization": f"Bearer {TOKEN}"})).status_code == 200
        fourth = await rule_of(api, issue, SCOPE)
        assert fourth["snapshot"]["decision_seq"] == 3
        assert fourth["snapshot"]["effective_decision_digest"] == third["snapshot"]["effective_decision_digest"]
        assert {k: v for k, v in fourth.items() if k != "snapshot"} == {k: v for k, v in third.items() if k != "snapshot"}
        # Ruling against a record that moved underneath is refused; it is never written over.
        stale = await decide(api, second)
        assert stale.status_code == 409 and "刷新" in stale.json()["detail"]
        assert (await rule_of(api, issue, SCOPE))["current_decision"]["conclusion"] == "25 分钟"


@pytest.mark.asyncio
async def test_t7_the_rule_speaks_of_the_team_and_the_documents_of_nothing_else(tmp_path, reviewer):
    async with running(library(tmp_path)) as api:
        issue, _ = await issue_of(api)
        assert (await decide(api, await rule_of(api, issue, SCOPE))).status_code == 200
        rest = await rule_of(api, issue, SCOPE)
        # The direct reading is the team's ruling and the documentary evidence — no deployment, no
        # runtime state, no other condition of an order; the set of fields is the contract.
        assert set(rest) == RULE
        assert set(rest["current_decision"]) == {"seq", "conclusion", "reason", "scope", "actor", "at"}
        assert not any(word in json.dumps(rest, ensure_ascii=False) for word in ("deployed", "已上线", "生产实测"))
        assert [s["doc_slug"] for s in rest["sources"]] == ["prd-order-v2", "design-order-v2"]


# --- how the entrances refuse -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_what_is_malformed_is_refused_and_what_is_unknown_is_not_found(tmp_path, reviewer):
    async with running(library(tmp_path)) as api:
        issue, _ = await issue_of(api)
        caller = Caller(api, READ)
        for bad in ("abc", "Z" * 24, issue.upper(), issue + "0"):
            response = await api.get(f"/api/wiki/rules/{bad}", params={"scope": SCOPE})
            assert response.status_code == 422 and response.json()["code"] == "wiki.rule_id_invalid"
            refused, said = await caller.tool("get_rule_context", issue_id=bad, scope=SCOPE)
            assert refused and "issue_id" in said  # the tool says which argument was wrong
        assert (await api.get("/api/wiki/rules/")).status_code == 404  # no id at all reaches no route
        assert (await caller.tool("get_rule_context", issue_id=""))[0]  # ...and the tool's own rules refuse it
        response = await api.get(f"/api/wiki/rules/{issue}", params={"scope": "长" * 301})
        assert response.status_code == 422 and response.json()["code"] == "wiki.scope_too_long"
        refused, said = await caller.tool("get_rule_context", issue_id=issue, scope="长" * 301)
        assert refused and "scope" in said.lower()
        unknown = "0" * 24
        missing = await api.get(f"/api/wiki/rules/{unknown}")
        assert missing.status_code == 404 and missing.json()["code"] == "wiki.rule_not_found"
        refused, said = await caller.tool("get_rule_context", issue_id=unknown)
        assert refused and "no issue of that id" in said
        # A scope as long as allowed is a question like any other.
        assert (await api.get(f"/api/wiki/rules/{issue}", params={"scope": "长" * 300})).status_code == 200


@pytest.mark.asyncio
async def test_the_reading_token_reads_rules_and_changes_nothing(tmp_path, reviewer):
    never = Never()
    async with running(library(tmp_path, never)) as api:
        issue, _ = await issue_of(api)
        rule = await rule_of(api, issue, SCOPE)
        before = files_of(tmp_path / "ws")
        caller = Caller(api, READ)
        # No tool of the reading token decides, builds or syncs: there is none to call, and the rest refuse.
        names = [tool["name"] for tool in (await caller.call("tools/list"))["result"]["tools"]]
        assert not {"decide", "start_decide"} & set(names) and "get_rule_context" in names
        for name in ("start_build", "sync_feishu"):
            assert (await caller.tool(name))[0]
        assert (await caller.tool("get_rule_context", issue_id=issue, scope=SCOPE))[1] == rule
        # Nor does the token open the review's own route: it is not a reviewer's token.
        body = dict(revision=rule["snapshot"]["knowledge_revision"], seq=rule["seq"], evidence_hash=rule["evidence_hash"],
                    status="resolved", conclusion="30 分钟", reason="采用产品需求", scope=SCOPE)
        assert (await api.post(f"/api/wiki/conflicts/{issue}/events", json=body, headers={"Authorization": f"Bearer {READ}"})).status_code == 403
        assert (await api.post(f"/api/wiki/conflicts/{issue}/events", json=body)).json()["code"] == "auth.audit_token_required"
        _, runs = await caller.tool("list_runs")
        assert runs["runs"] == []  # nothing was started by any reading
        # and nothing was written: no copy for an answer either — only what the service keeps for
        # itself: its lock, and the store it keeps tellings in.
        assert {path.name for path in (tmp_path / "ws").iterdir()} == {"wiki", "data_room", "notify", ".kwiki-server.lock"}
        assert never.made == 0
        assert (await rule_of(api, issue, SCOPE)) == rule  # still undecided


@pytest.mark.asyncio
async def test_the_past_is_read_as_it_stood_with_no_decision_of_today(tmp_path, reviewer):
    workspace = tmp_path / "ws"
    app = library(tmp_path)
    worktree.initialize(workspace / "wiki")
    head = worktree.git(workspace / "wiki", "rev-parse", "HEAD")
    # The audit index a publication leaves beside its revision: without one there is no reading of it.
    audit.prepare(Config(workspace=workspace), None, "git:" + head, workspace / "wiki", workspace / "data_room")
    async with running(app) as api:
        issue, _ = await issue_of(api)
        now = (await api.get("/api/wiki/conflicts")).json()
        assert (await decide(api, await rule_of(api, issue, SCOPE))).status_code == 200
        page = workspace / "wiki" / PAGE
        page.write_text(page.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        worktree.git(workspace / "wiki", "add", "-A")
        worktree.git(workspace / "wiki", "commit", "-q", "-m", "later")
        later = (await api.get("/api/wiki/conflicts")).json()
        assert later["historical"] is False and later["snapshot"]["decision_seq"] == 1
        # The revision before: its evidence as it stood, no ruling of today laid over it.
        past = (await api.get("/api/wiki/conflicts", params={"revision": now["revision"]})).json()
        assert past["historical"] is True and past["revision"] == now["revision"]
        assert [i["issue_id"] for i in past["issues"]] == [i["issue_id"] for i in now["issues"]]
        assert all(i["current_decision"] is None and i["history"] == [] for i in past["issues"])
        assert all(i["review_reasons"] == ["unresolved", "evidence_pending"] for i in past["issues"])
        assert past["snapshot"]["decision_seq"] == 0 and past["count"] == 0 and past["items"] == []
        assert past["escalations"] == "" and past["token_required"] is True  # read-only, as it was then
        # A revision named that is no Git revision at all is refused by name.
        assert (await api.get("/api/wiki/conflicts", params={"revision": "files:x"})).status_code == 404
        refused, told = await Caller(api, READ).tool("list_conflicts")
        assert not refused and told["historical"] is False and told["snapshot"] == later["snapshot"]


@pytest.mark.asyncio
async def test_on_the_demo_each_browser_decides_alone_and_a_reader_without_a_cookie_sees_none(tmp_path):
    """The built-in demo keeps its decisions per browser session. A request without the session's
    cookie — an agent at `/mcp`, which carries none — reads through the same functions with no
    request, and sees none of them; the static sample pages, read from the sample alone, carry no
    decision at all. The service is not started here: the demo workspace may be in use."""
    before = files_of(DEMO / "wiki") | files_of(DEMO / "data_room")
    app = create_app(DEMO.parent / "demo_config.yaml", client_factory=Never())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as one, \
            httpx.AsyncClient(transport=transport, base_url="http://localhost") as two, \
            httpx.AsyncClient(transport=transport, base_url="http://localhost") as nobody:
        issue, _ = await issue_of(one)
        first = await rule_of(one, issue, SCOPE)
        assert (await decide(one, first)).status_code == 200
        assert one.cookies.get("kwiki_demo")
        mine = (await one.get("/api/wiki/page/" + PAGE)).json()
        assert mine["issues"][0]["current_decision"]["actor"] == "演示用户" and mine["snapshot"]["decision_seq"] == 1
        for other in (two, nobody):
            yours = (await other.get("/api/wiki/page/" + PAGE)).json()
            assert yours["issues"][0]["current_decision"] is None and yours["snapshot"]["decision_seq"] == 0
            assert (await other.get("/api/wiki/revision")).json()["decision_seq"] == 0
        assert (await one.get("/api/wiki/revision")).json()["decision_seq"] == 1
        # Deciding again against the record as it was is refused in a session too: nothing is written over.
        again = await decide(one, first)
        assert again.status_code == 409 and "刷新" in again.json()["detail"]
        # The static sample is read from the sample's own files: no decisions, and none looked up.
        static = (await one.get("/api/demo/engineering/wiki/page/" + PAGE)).json()
        assert "issues" not in static and "snapshot" not in static and "CONFLICT:" in static["markdown"]
        sample = (await one.get("/api/demo/engineering/wiki/search", params={"q": KEY})).json()
        assert set(sample) == {"pages", "hits", "truncated"}
    assert files_of(DEMO / "wiki") | files_of(DEMO / "data_room") == before  # the sample is never written to
