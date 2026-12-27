"""What the reading entrances give: the wiki's revision, a search, a page, the conflicts, and one rule
asked about by its issue. The REST routes and the MCP tools call the same functions here, so there is
one way of reading and one way of refusing.

Every reading is made once, under the builds' view lock: the published revision, the corpus behind it
and the decisions visible to whoever is asking are fixed together, and the body, the standing of each
issue and the version are all computed from that one read. Nothing is stitched on outside the lock.
No reading calls a model, writes a decision, starts a build, or makes the copy an answer is said from.

Readings are kept from one request to the next, apart by all they were read from. A reading is found
again only when the workspace, the reader, the revision and the newest decision's number are the same,
and what a rule asked about is kept apart besides by the issue, the scope asked and the digest of the
decisions in force: a reading behind a changed decision is never found again, and one behind an event
that moved the number alone is not either."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import audit, browse, lint, worktree
from .errors import refused
from .storage import read_json


@dataclass(frozen=True)
class Standing:
    """One fixed read of what is published and what is decided about it."""
    revision: str          # what the wiki is at
    files: dict            # its pages, as read for this revision
    room: Path             # the corpus behind it, where the sources are
    rid: str | None        # the run that corpus came from
    snap: dict             # the audit snapshot of this revision
    read: dict             # `audit.project` of the snapshot and the visible decisions

    @property
    def snapshot(self) -> dict:
        return self.read["snapshot"]

    @property
    def live(self) -> list:
        """The issues of the snapshot as it stands, each with the decision in force on it."""
        return [issue for issue in self.read["issues"] if issue["active"]]


def rule_refs(issues, hits) -> list:
    """Which of the lines a search returned are where a current issue stands. Matched by the issue's
    own path and wiki line, so a page listed by its name alone — a hit with no line — binds nothing:
    the caller reads the page for that. Deduplicated, in the order of path and line."""
    standing = {}
    for issue in issues:
        if not issue["active"]:
            continue
        for place in issue["occurrences"]:
            standing.setdefault((place["path"], place["line"]), set()).add(issue["issue_id"])
    return [{"path": path, "line": line, "issue_ids": sorted(standing[(path, line)])}
            for path, line in sorted({(hit["path"], hit["line"]) for hit in hits} & standing.keys())]


def rule_context(issue, snapshot) -> dict:
    """One issue as a rule is asked about: what is in force on it, whether that covers the scope
    asked, what stands in the way, and where the evidence is. A wiki line (`occurrences`) is where
    the conflict is written in the wiki; `source_line` is a line of the original document, and is
    left empty when nothing located it — never filled in from the wiki. `approximate` marks a
    location the audit estimated for an older document, to be checked against the source."""
    sources = []
    for source in issue["sources"]:
        shown = {key: source[key] for key in ("doc_slug", "title", "url", "revision_id", "run_id", "quote", "value")
                 if source.get(key) is not None}
        shown["source_line"] = source.get("source_line")
        if "approximate" in source:
            shown["approximate"] = bool(source["approximate"])
        sources.append(shown)
    kept = ("issue_id", "topic", "text", "active", "status", "stale", "ambiguous", "change", "seq", "evidence_hash",
            "evidence_status", "requested_scope", "scope_match", "review_reasons", "current_decision",
            "applicable_decision")
    return {**{key: issue[key] for key in kept},
            "occurrences": [{"path": place["path"], "line": place["line"]} for place in issue["occurrences"]],
            "sources": sources, "snapshot": snapshot}


def rule_candidates(standing, places) -> list:
    """The current issues standing at the wiki lines a draft's passage was matched to (`places`:
    the search's hits, each a page `path` and a line `number`). A match is a candidate to compare
    against, never a finding: the reviewer names the issue to compare."""
    at = {}
    for issue in standing.live:
        for place in issue["occurrences"]:
            at.setdefault((place["path"], place["line"]), []).append(issue["issue_id"])
    found = []
    for hit in places:
        for issue_id in at.get((hit["path"], hit["number"]), []):
            if issue_id not in {candidate["issue_id"] for candidate in found}:
                found.append({"issue_id": issue_id, "path": hit["path"], "line": hit["number"]})
    return found


def rule_standing(issue) -> dict:
    """An issue as a draft's comparison shows it: how it stands and the decision in force, without
    the record of how it came to be decided, its sources or its publications. Where the latest
    ruling is no longer in force, that ruling rides along marked `historical`, and as nothing else:
    a comparison shows an old value only as history."""
    kept = {key: value for key, value in issue.items() if key not in ("history", "publications", "sources")}
    last = issue["history"][-1] if issue["history"] else None
    if last is not None and last["status"] == "resolved" and issue.get("current_decision") is None:
        kept["decision"] = {**{key: last[key] for key in ("seq", "conclusion", "reason", "scope", "actor", "at")},
                            "historical": True}
    return kept


class Readings:
    """The reading functions of one service, over its configuration, its builds' view lock, and who
    may see which decisions (`decisions`, called as the answer service calls it)."""

    def __init__(self, *, config, builds, decisions, decision_seq, reader, room_of, references, demo,
                 token_required, sample):
        self._config, self._decisions, self._seq, self._reader = config, decisions, decision_seq, reader
        self._room_of, self._references = room_of, references
        self._demo, self._token_required, self._sample = demo, token_required, sample
        self._lock = builds.view_lock
        self._standings = audit.Kept(32)
        self._rules = audit.Kept(512)

    def _place(self, cfg, request):
        """The workspace and the reader a reading is kept apart by."""
        return str(cfg.workspace.resolve()), self._reader(cfg, request)

    def standing(self, request=None) -> Standing:
        """What is published and what is decided about it, as one read fixed under the view lock.
        Kept from the request before when neither has moved: the revision is asked of the wiki, the
        newest decision's number of the record alone, and only when either moved is the wiki read
        again."""
        cfg = self._config()
        with self._lock:
            revision = browse.revision(cfg.wiki_dir)
            place = self._place(cfg, request)
            found = self._standings.get((*place, revision, self._seq(cfg, request)))
            if found is None:
                files = lint.load_wiki(cfg.wiki_dir)
                room = self._room_of(cfg)
                rid = room.parent.parent.name if room != cfg.docs_dir.parent else None
                snap = audit.current(cfg, files, room)
                read = audit.project(snap, self._decisions(cfg, request))
                found = Standing(revision, files, room, rid, snap, read)
                self._standings.put((*place, revision, read["snapshot"]["decision_seq"]), found)
            return found

    def revision(self, request=None) -> dict:
        """What the wiki is at, for a reader to tell whether what it shows is still current, and —
        once there is a wiki — the newest decision's number beside it, read on its own: a decision
        alone moves that number, and a page can then ask for what it shows again."""
        cfg = self._config()
        with self._lock:
            told = {"revision": browse.revision(cfg.wiki_dir)}
            if cfg.wiki_dir.is_dir():
                told["decision_seq"] = self._seq(cfg, request)
            return told

    def search(self, query, request=None) -> dict:
        """The pages and lines that hold every word of `query`, as before, with the lines that are
        a current issue's place named as rule references, and the version they were read from."""
        standing = self.standing(request)
        found = browse.search(standing.files, query)
        return {**found, "snapshot": standing.snapshot, "rule_refs": rule_refs(standing.live, found["hits"])}

    def page(self, path, request=None) -> dict:
        """One page as before, with the issues standing on it as they are now — each with the
        decision in force on it — and the version they were read from."""
        standing = self.standing(request)
        if path not in standing.files:
            raise refused(404, "wiki.page_not_found", "page not found")
        issues = [issue for issue in standing.live if any(place["path"] == path for place in issue["occurrences"])]
        return {**browse.page(standing.files, path, self._references(standing.room), standing.rid),
                "issues": issues, "snapshot": standing.snapshot}

    def conflicts(self, request=None, revision=None) -> dict:
        """The conflicts as they stand, read by the same projection a page and a rule are; or, for a
        revision since replaced, the evidence as it stood then — with `historical` set, and no
        decision of today applied to it."""
        cfg = self._config()
        with self._lock:
            standing = self.standing(request)
            historical = bool(revision and revision != standing.revision)
            if not historical:
                read = {key: value for key, value in standing.read.items() if key != "by_id"}
                raw = browse.conflicts(standing.files, self._references(standing.room), standing.rid)
            else:
                if not revision.startswith("git:"):
                    raise refused(404, "audit.revision_unavailable", "该历史版本不可用")
                commit = worktree.revision(cfg.wiki_dir, revision[4:])
                snap = read_json(audit.index_path(cfg, "git:" + commit))
                if not snap:
                    raise refused(404, "audit.index_missing", "该历史版本没有审计索引")
                read = {key: value for key, value in audit.project(snap, []).items() if key != "by_id"}
                raw = {"count": 0, "items": [], "escalations": ""}
            demo = self._demo(cfg)
            return {**raw, **read, "historical": historical, "demo": demo,
                    "sample": self._sample if demo else "",
                    "token_required": self._token_required() and not demo}

    def rule(self, issue_id, scope=None, request=None) -> dict:
        """One issue asked about as a rule: the decision in force on it, whether that covers `scope`,
        what stands in the way, where the evidence is written, and the version it was read from.
        Read alone: nothing is decided, built or written. A malformed id or an over-long scope is
        refused as invalid; a well-formed id nothing on record answers to is not found; an issue the
        snapshot still lists as gone is answered, inactive."""
        issue_id = (issue_id or "").strip()
        if not audit.ISSUE_ID.fullmatch(issue_id):
            raise refused(422, "wiki.rule_id_invalid", "issue_id must be 24 lowercase hexadecimal characters")
        scope = scope.strip() if isinstance(scope, str) else scope  # what surrounds the words is not asked
        scope = scope or None
        if scope is not None and len(scope) > audit.SCOPE_MAX:
            raise refused(422, "wiki.scope_too_long", f"scope must be at most {audit.SCOPE_MAX} characters")
        cfg = self._config()
        with self._lock:
            standing = self.standing(request)
            snapshot = standing.snapshot
            key = (*self._place(cfg, request), issue_id, scope, snapshot["knowledge_revision"],
                   snapshot["decision_seq"], snapshot["effective_decision_digest"])
            found = self._rules.get(key)
            if found is None:
                issue = standing.read["by_id"].get(issue_id)
                if issue is None:
                    raise refused(404, "wiki.rule_not_found", "no issue of that id is on record")
                found = rule_context(audit.in_scope(issue, scope), snapshot)
                self._rules.put(key, found)
            return found
