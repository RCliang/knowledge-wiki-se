"""One reading of what is decided now (`audit.project`): which decision is in force, whether it
covers the scope asked, what stands in the way, and the version it was read from. Pure functions over
a snapshot and the events visible beside it."""
import shutil
from pathlib import Path

import pytest

from kwiki import audit, lint
from kwiki.config import Config
from kwiki.server import Decision

DEMO = Path(__file__).resolve().parents[1] / "examples/demo_workspace"
SCOPE = "普通订单"


class Library:
    """The demo library in a workspace of its own: its snapshot as the service reads it, and the
    rulings made on it."""

    def __init__(self, workspace):
        self.cfg = Config(workspace=workspace)
        self.pages = lint.load_wiki(self.cfg.wiki_dir)
        self.room = self.cfg.docs_dir.parent
        self.initial = audit.current(self.cfg)

    def key(self, which=0):
        return list(self.initial["issues"])[which]

    def settled(self, snap, key, seq=1, scope=SCOPE, conclusion="30 分钟", status="resolved", reason="采用产品需求"):
        body = Decision(revision=snap["revision"], evidence_hash=snap["issues"][key]["evidence_hash"], seq=0,
                        status=status, conclusion=conclusion if status == "resolved" else "", reason=reason, scope=scope)
        return dict(audit.decision(snap, key, body, "评审人甲"), seq=seq)

    def restated(self, name, files, before, rollback=False):
        """The library republished under another revision: its issues seen afresh against `before`."""
        return audit.snapshot(name, audit.extract(files, self.room), self.room, before, rollback)


@pytest.fixture
def library(tmp_path):
    """The demo library copied into a workspace of its own, with the two conflicts it documents."""
    workspace = tmp_path / "kb"
    for name in ("wiki", "data_room"):
        shutil.copytree(DEMO / name, workspace / name)
    return Library(workspace)


def test_with_nothing_decided_nothing_is_in_force_and_the_reasons_say_so(library):
    read = audit.project(library.initial, [])
    for issue in read["issues"]:
        assert issue["active"] and issue["status"] == "open"
        assert issue["current_decision"] is None and issue["applicable_decision"] is None
        assert issue["scope_match"] == "not_applicable"
        # Both sources are there to be read; the evidence of each still waits to be checked.
        assert issue["evidence_status"] == "pending" and len(issue["sources"]) == 2
        assert issue["review_reasons"] == ["unresolved", "evidence_pending"]
    assert [issue["issue_id"] for issue in read["issues"]] == list(read["by_id"])
    assert read["snapshot"] == {
        "knowledge_revision": library.initial["revision"], "decision_seq": 0,
        "effective_decision_digest": audit.digest([]), "verification_status": "pending"}
    # What `view` always said is said exactly as before, beside the new fields.
    plain = audit.view(library.initial, [])
    assert {key: read[key] for key in plain if key != "issues"} == {key: plain[key] for key in plain if key != "issues"}
    for told, was in zip(read["issues"], plain["issues"]):
        assert {key: told[key] for key in was} == was


def test_a_valid_decision_is_in_force_with_who_made_it_and_when(library):
    key = library.key()
    event = library.settled(library.initial, key)
    read = audit.project(library.initial, [event], SCOPE)
    issue = read["by_id"][key]
    assert issue["active"] and issue["status"] == "resolved" and not issue["stale"]
    assert issue["current_decision"] == {
        "seq": 1, "conclusion": "30 分钟", "reason": "采用产品需求", "scope": SCOPE,
        "actor": "评审人甲", "at": event["at"]}
    assert issue["applicable_decision"] == issue["current_decision"]
    assert (issue["scope_match"], issue["requested_scope"]) == ("exact", SCOPE)
    # The evidence is still the older form: readable, and flagged to be checked against the source.
    assert issue["review_reasons"] == ["evidence_pending"]
    assert issue["evidence_status"] == "pending"


@pytest.mark.parametrize("asked, declared, expected", [
    ("普通订单", "普通订单", "exact"),
    ("  普通订单 ", " 普通订单", "exact"),  # what surrounds the words is not part of them
    ("普通订单", "特殊订单", "mismatch"),
    ("普通订单", "普通订单、特殊订单", "mismatch"),  # a wider scope does not cover it by inference
    ("普通订单", "", "unspecified"),
    ("普通订单", "   ", "unspecified"),
    ("", "普通订单", "unspecified"),
    (None, "普通订单", "unspecified"),
    ("普通订单", None, "unspecified"),
])
def test_whether_a_decision_covers_a_scope_is_a_whole_text_comparison(asked, declared, expected):
    decision = {"scope": declared}
    assert audit.scope_match(decision, asked) == expected
    assert audit.scope_match(None, asked) == "not_applicable"


def test_a_decision_out_of_scope_stays_readable_but_is_not_applicable(library):
    key = library.key()
    event = library.settled(library.initial, key)
    for asked, reason in (("特殊订单", "scope_mismatch"), (None, "scope_unspecified"), ("  ", "scope_unspecified")):
        issue = audit.project(library.initial, [event], asked)["by_id"][key]
        assert issue["scope_match"] == "unspecified" if reason == "scope_unspecified" else issue["scope_match"] == "mismatch"
        assert issue["applicable_decision"] is None
        # The team's decision is still told in full: it is for the caller to see what scope it named.
        assert issue["current_decision"]["conclusion"] == "30 分钟" and issue["current_decision"]["scope"] == SCOPE
        assert reason in issue["review_reasons"] and "unresolved" not in issue["review_reasons"]
    # A decision that named no scope cannot be confirmed to cover any.
    event = library.settled(library.initial, key, scope="")
    issue = audit.project(library.initial, [event], SCOPE)["by_id"][key]
    assert (issue["scope_match"], issue["applicable_decision"]) == ("unspecified", None)
    assert "scope_unspecified" in issue["review_reasons"]
    # The page, which asks about no scope in particular, shows the decision within the one it declared.
    page = audit.project(library.initial, [event])["by_id"][key]
    assert page["current_decision"] and page["requested_scope"] is None and page["applicable_decision"] is None


def test_evidence_that_moved_under_a_decision_makes_it_history_not_a_fallback(library):
    key = library.key()
    first, second = library.settled(library.initial, key), library.settled(library.initial, key, seq=2, conclusion="25 分钟")
    pages = library.pages
    same = library.restated("same", {k: v.replace("要求支付回调超时", "明确要求支付回调超时") for k, v in pages.items()}, library.initial)
    assert audit.project(same, [first, second])["by_id"][key]["current_decision"]["seq"] == 2
    changed = library.restated("changed", {k: v.replace("=900", "=1200") for k, v in pages.items()}, same)
    issue = audit.project(changed, [first, second])["by_id"][key]
    assert issue["stale"] and issue["status"] == "open"  # as `view` always read it
    assert issue["current_decision"] is None and issue["applicable_decision"] is None
    assert issue["review_reasons"] == ["stale", "evidence_pending"]
    # The rulings are kept as what they were, never presented as in force.
    assert [event["conclusion"] for event in issue["history"]] == ["30 分钟", "25 分钟"]
    assert issue["history"][-1]["epoch"] != issue["epoch"]
    # What an answer carries says of the latest record that it is history.
    carried = audit._carried(issue)
    assert carried["current_decision"] is None and carried["decision"]["historical"] is True
    # A rollback resets the terms of the evidence the same way.
    rolled = library.restated("rollback", pages, same, True)
    assert audit.project(rolled, [first])["by_id"][key]["current_decision"] is None


def test_an_issue_that_is_gone_keeps_its_history_and_is_never_settled(library):
    key = library.key()
    event = library.settled(library.initial, key)
    gone = library.restated("gone", {}, library.initial)
    read = audit.project(gone, [event])
    issue = read["by_id"][key]
    assert not issue["active"] and issue["change"] == "missing"
    assert issue["current_decision"] is None and issue["applicable_decision"] is None
    assert issue["scope_match"] == "not_applicable"
    assert issue["review_reasons"] == ["inactive", "evidence_pending"]
    assert issue["history"] == [event]  # kept, and not counted as a resolution
    assert read["snapshot"]["effective_decision_digest"] == audit.digest([])
    # The issue that stands only in the index is a migration, which is no settlement either.
    elsewhere = {**library.initial, "issues": {}, "gone": {key: {**library.initial["issues"][key], "path": audit.INDEX}},
                 "delta": {**library.initial["delta"], "index_migrated": [key]}}
    moved = audit.project(elsewhere, [event])["by_id"][key]
    assert not moved["active"] and moved["change"] == "index_migrated" and moved["current_decision"] is None


def test_ambiguous_or_unrecorded_evidence_never_carries_a_decision(library):
    key, item = library.key(), library.initial["issues"][library.key()]
    event = library.settled(library.initial, key)
    unclear = {**library.initial, "issues": {**library.initial["issues"], key: {**item, "ambiguous": True}}}
    issue = audit.project(unclear, [event])["by_id"][key]
    assert issue["current_decision"] is None and issue["review_reasons"] == ["ambiguous", "evidence_pending"]
    # A record from before the evidence was flagged says it is unknown, never that it was checked.
    older = {**library.initial, "issues": {**library.initial["issues"], key: {k: v for k, v in item.items() if k != "verified"}}}
    issue = audit.project(older, [event])["by_id"][key]
    assert issue["evidence_status"] == "unknown" and "evidence_unknown" in issue["review_reasons"]
    assert issue["current_decision"]["conclusion"] == "30 分钟"  # still readable, with the reason to check it
    checked = {**library.initial, "issues": {**library.initial["issues"], key: {**item, "verified": True}}}
    issue = audit.project(checked, [event], SCOPE)["by_id"][key]
    assert issue["evidence_status"] == "standard" and issue["review_reasons"] == []
    assert audit.project(checked, [event])["snapshot"]["verification_status"] == "pending"  # the other issue waits
    both = {**checked, "issues": {**checked["issues"], library.key(1): {**library.initial["issues"][library.key(1)], "verified": True}}}
    assert audit.project(both, [event])["snapshot"]["verification_status"] == "standard"


def test_the_version_moves_with_a_decision_and_with_a_number_alone(library):
    key, other = library.key(), library.key(1)
    event = library.settled(library.initial, key)
    first = audit.project(library.initial, [event])["snapshot"]
    # An acknowledgement on another issue moves the newest number and nothing else.
    noted = dict(library.settled(library.initial, other, seq=2, status="acknowledged", scope=""), seq=2)
    second = audit.project(library.initial, [event, noted])["snapshot"]
    assert second["decision_seq"] == 2 and second["effective_decision_digest"] == first["effective_decision_digest"]
    # A new ruling in place of the old one moves the digest.
    replaced = library.settled(library.initial, key, seq=3, conclusion="20 分钟")
    third = audit.project(library.initial, [event, noted, replaced])["snapshot"]
    assert third["decision_seq"] == 3 and third["effective_decision_digest"] != first["effective_decision_digest"]
    # So does taking the ruling back.
    reopened = dict(library.settled(library.initial, key, seq=4, status="open"), seq=4)
    fourth = audit.project(library.initial, [event, noted, replaced, reopened])["snapshot"]
    assert fourth["decision_seq"] == 4 and fourth["effective_decision_digest"] == audit.digest([])
    # Every issue in force is digested by its id, whichever order the rulings came in.
    one, two = library.settled(library.initial, key), library.settled(library.initial, other, seq=2)
    together = audit.project(library.initial, [one, two])
    assert (together["snapshot"]["effective_decision_digest"]
            == audit.project(library.initial, [two, one])["snapshot"]["effective_decision_digest"]
            == audit.digest(sorted((issue["issue_id"], issue["history"]) for issue in together["by_id"].values()
                                   if issue["current_decision"])))
    assert (audit.project(library.initial, [one])["snapshot"]["effective_decision_digest"]
            != audit.project(library.initial, [two])["snapshot"]["effective_decision_digest"])
    assert first["knowledge_revision"] == library.initial["revision"]


def test_the_newest_number_is_read_without_the_log(library):
    assert audit.latest_seq(library.cfg) == 0  # nothing on record
    key = library.key()
    event = library.settled(library.initial, key)
    audit.save(library.cfg, event, 0)
    assert audit.latest_seq(library.cfg) == 1 == len(audit.events(library.cfg))
    audit.save(library.cfg, dict(library.settled(library.initial, key, seq=2, status="open"), seq=2), 1)
    assert audit.latest_seq(library.cfg) == 2
    assert audit.project(library.initial, audit.events(library.cfg))["snapshot"]["decision_seq"] == 2
    # A store that holds no table of events yet is no error: there are none.
    (library.cfg.workspace / "audit/decisions.sqlite3").write_bytes(b"not a database")
    assert audit.latest_seq(library.cfg) == 0


def test_what_an_answer_is_pinned_to_applies_only_what_is_in_force(library, tmp_path):
    key, other = library.key(), library.key(1)
    event, acknowledged = library.settled(library.initial, key), library.settled(library.initial, other, seq=2, status="acknowledged")
    pinned = audit.pin_view(library.cfg, tmp_path / "pinned", [event, acknowledged])
    assert "采用产品需求" in pinned.pages["entities/order-service.md"]
    assert pinned.snapshot["decision_seq"] == 2 and pinned.decision_version == pinned.snapshot["effective_decision_digest"]
    assert pinned.verification_status == pinned.snapshot["verification_status"] == "pending"
    assert [issue["issue_id"] for issue in pinned.decisions] == [key]
    assert [issue["issue_id"] for issue in pinned.conflicts] == [other]
    assert pinned.conflicts[0]["evidence_status"] == "pending" and pinned.conflicts[0]["current_decision"] is None
    assert pinned.conflicts[0]["decision"]["historical"] is True  # acknowledged, which is no ruling
    assert {k: pinned.decisions[0][k] for k in ("status", "active", "stale", "ambiguous")} == {
        "status": "resolved", "active": True, "stale": False, "ambiguous": False}
    assert "source_line" in pinned.decisions[0]["sources"][0] and "approximate" in pinned.decisions[0]["sources"][0]
    assert pinned.decisions[0]["decision"].get("historical") is None
    wiki = library.cfg.wiki_dir
    assert "采用产品需求" not in (wiki / "entities/order-service.md").read_text(encoding="utf8")  # never written back
    # Once the evidence has moved, the same record is no longer applied to the answer's pages.
    moved = {k: v.replace("=900", "=1200") for k, v in library.pages.items()}
    stale = audit.pin_view(library.cfg, tmp_path / "stale", [event, acknowledged], pages=moved, revision="moved")
    assert stale.decisions == [] and "采用产品需求" not in stale.pages["entities/order-service.md"]
    assert [issue["issue_id"] for issue in stale.conflicts] == [key, other]
    assert stale.decision_version == audit.digest([])
    assert {issue["decision"]["historical"] for issue in stale.conflicts} == {True}


def test_kept_readings_stay_apart_and_the_oldest_give_way():
    kept = audit.Kept(size=2)
    assert kept.get(("a",)) is None
    for key in ("a", "b", "c"):
        kept.put((key, 1), key)
    assert kept.get(("a", 1)) is None and kept.get(("b", 1)) == "b" and kept.get(("c", 1)) == "c"
    assert kept.get(("c", 2)) is None  # another number is another reading
    kept.get(("b", 1))
    kept.put(("d", 1), "d")
    assert kept.get(("c", 1)) is None and kept.get(("b", 1)) == "b"  # the one asked for lately stayed
    kept.clear()
    assert kept.get(("b", 1)) is None
