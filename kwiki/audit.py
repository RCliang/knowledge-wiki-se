"""Conflict identities and evidence, independent of the generated wiki and its line numbers."""
import hashlib
import json
import re
import sqlite3
import threading
import unicodedata
from collections import defaultdict, OrderedDict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from . import browse, lint, preprocess, worktree
from .storage import read_json, write_json, write_text

META = re.compile(r"<!--\s*audit:\s*(.*?)\s*-->")
ISSUE_ID = re.compile(r"[0-9a-f]{24}")  # a conflict's identity, as `digest` gives it
SCOPE_MAX = 300  # characters a scope is given in, as the decision form allows
SETTING = re.compile(r"([a-zA-Z][\w-]*(?:\.[\w-]+)+)\s*=\s*(\d+(?:\.\d+)?)")
NUMBER = re.compile(r"(不少于|至少|不超过|最多|>=|<=|>|<|=)?\s*(\d+(?:\.\d+)?)\s*(分钟|秒|次|小时|min\b|s\b|ms\b)?")
SCALE = {"分钟": 60, "min": 60, "小时": 3600, "秒": 1, "s": 1, "ms": Decimal(".001")}
GROUPS = ("added", "changed", "removed", "missing", "returned", "index_migrated")
INDEX = "_index.md"  # the file whose conflict copies the filter now leaves out


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r"\s+", " ", text).strip()


def quantity(match):
    op, n, unit = match.groups()
    op = {"不少于": ">=", "至少": ">=", "不超过": "<=", "最多": "<="}.get(op, op or "=")
    number = Decimal(n) * SCALE.get(unit, 1)
    return op + format(number.normalize(), "f") + ("s" if unit in SCALE else unit or "")


def room_for(cfg, run_id):
    return cfg.runs_dir / run_id / "stage/data_room" if run_id else cfg.docs_dir.parent


def references(room):
    refs = read_json(room / "manifest.json", {})
    for slug, title in preprocess.local_sources(room / "docs").items():
        refs.setdefault(slug, {"doc_slug": slug, "title": title, "provider": "local"})
    return refs


def source_lines(room, slug):
    if not re.fullmatch(r"[a-z0-9-]+", slug, re.I):
        return []
    path = room / "docs" / (slug + ".txt")
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


def structured(raw, refs, room):
    """Only accept claims whose independent short quotes occur in the cited source."""
    match = META.search(raw)
    if not match:
        return
    try:
        meta = json.loads(match[1])
        topic = [normalize(meta[k]) for k in ("entity", "field", "scope")]
        claims = meta["claims"]
        if not all(topic) or not isinstance(claims, list) or len(refs) < 2:
            return
        proof = {}
        for c in claims:
            slug, quote = c["source"], c["quote"].strip()
            if slug not in refs or not quote or slug in proof:
                return
            line = next((i for i, s in enumerate(source_lines(room, slug), 1) if quote in s), None)
            if not line:
                return
            value = normalize(c["value"])
            if not value:
                return
            numeric = NUMBER.fullmatch(value)
            proof[slug] = (quantity(numeric) if numeric else value, normalize(c.get("period", "")))
            refs[slug].update(quote=quote, source_line=line, value=c["value"])
        if proof.keys() == refs.keys():
            return topic, proof
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return


def legacy(item, refs):
    """A precise dotted key lets an old risk summary point at the corresponding entity entry."""
    text = normalize(re.sub(r"\[source:[^\]]*\]", "", item["text"], flags=re.I))
    setting = SETTING.search(text)
    if setting and len(refs) >= 2:
        cleaned = re.sub(r"\d{4}-\d\d-\d\d", "", text)
        for slug in refs:
            cleaned = cleaned.replace(slug.casefold(), "")
        values = [quantity(m) for m in NUMBER.finditer(cleaned)]
        # Do not merge the same key in different deployment scopes.
        scope = sorted(set(re.findall(r"生产环境|预发环境|测试环境|开发环境|\b(?:staging|production|sandbox)\b", text)))
        # Keep per-source assignments bound to their source even when the clauses swap places.
        by_source = {slug: normalize(src["value"]) for slug, src in refs.items() if src.get("value")}
        return ["setting", setting[1], *scope], [sorted(refs), sorted(values), by_source]
    # Never transfer a ruling between unrelated free-text statements on the basis of similarity.
    return ["legacy", item["slug"], text], [sorted(refs), text]


def locate_legacy(text, refs, room):
    """Look for each side's own assignment or quantity. Dates and header stamps aren't evidence."""
    text = re.sub(r"\[source:[^\]]*\]|\d{4}-\d\d-\d\d", "", text, flags=re.I)
    slugs = sorted(refs, key=len, reverse=True)
    if not slugs:
        return
    parts = re.split("(" + "|".join(map(re.escape, slugs)) + ")", text)
    for slug, clause in zip(parts[1::2], parts[2::2]):
        setting = SETTING.search(clause)
        numbers = [m for m in NUMBER.finditer(clause) if m[3] or m[1]]
        if not setting and not numbers:
            continue
        value = setting[0] if setting else numbers[0][0].strip()
        needle = re.sub(r"[\s*`]", "", value)
        lines = source_lines(room, slug)
        found = [(n, line) for n, line in enumerate(lines, 1)
                 if not line.startswith("[SOURCE:") and
                 re.search(r"(?<!\d)" + re.escape(needle) + r"(?!\d)", re.sub(r"[\s*`]", "", line))]
        if len(found) == 1:
            n, line = found[0]
            refs[slug].update(source_line=n, quote=line, value=value, approximate=True)


def extract(files, room, run_id=None, refs=None):
    raw = browse.conflicts(files, refs if refs is not None else references(room), run_id)
    groups = {}
    for row in raw["items"]:
        original = row["text"]
        row["text"] = META.sub("", original).strip()
        sources = {r["doc_slug"]: dict(r) for r in row["sources"]}
        detail = structured(original, sources, room)
        if not detail:
            sources = {r["doc_slug"]: dict(r) for r in row["sources"]}
            locate_legacy(row["text"], sources, room)
        topic, proof = detail or legacy(row, sources)
        issue_id = digest(topic)
        place = {"path": row["path"], "line": row["line"]}
        group = groups.setdefault(issue_id, {
            **row, "issue_id": issue_id, "topic": topic, "verified": bool(detail),
            "sources": [], "occurrences": [], "proofs": [], "ambiguous": False,
        })
        group["occurrences"].append(place)
        if not group["entity_type"] and row["entity_type"]:
            group.update(entity_type=row["entity_type"], path=row["path"], slug=row["slug"], text=row["text"])
        if digest(proof) not in group["proofs"]:
            group["proofs"].append(digest(proof))
        for src in sources.values():
            existing = next((s for s in group["sources"] if s["doc_slug"] == src["doc_slug"]), None)
            if not existing:
                group["sources"].append(src)
            elif not existing.get("quote"):
                existing.update(src)
    for issue in groups.values():
        issue["ambiguous"] = len(issue["proofs"]) > 1 or len(issue["sources"]) < 2
        issue["evidence_hash"] = digest(sorted(issue.pop("proofs")))
    return groups


def aligned(issue, room):
    """Conservative disappearance check. Require the same explicit assignment in every source."""
    key = issue["topic"][1]
    if not re.fullmatch(r"[a-z][\w-]*(?:\.[\w-]+)+", key) or issue["ambiguous"]:
        return False
    values = []
    for src in issue["sources"]:
        matches = {m[2] for s in source_lines(room, src["doc_slug"])
                   for m in SETTING.finditer(s) if m[1].casefold() == key}
        if len(matches) != 1:
            return False
        values.extend(matches)
    return len(set(values)) == 1


def snapshot(revision, issues, room, previous=None, rollback=False):
    old = previous["issues"] if previous else {}
    seen = set(previous["seen"]) if previous else set()
    delta = {key: [] for key in GROUPS}
    gone = {}
    for key, item in issues.items():
        before = old.get(key)
        unchanged = before and before["evidence_hash"] == item["evidence_hash"]
        # A resolution is only valid for one uninterrupted lifetime of the same evidence.
        item["epoch"] = before["epoch"] if unchanged and not rollback else revision
        if previous:
            if not before:
                delta["returned" if key in seen or rollback else "added"].append(key)
            elif not unchanged or rollback:
                delta["changed"].append(key)
    for key, item in old.items():
        if key not in issues:
            gone[key] = item
            if item.get("path") == INDEX:
                # the issue stood only in the index, and the filter left the index out: the world
                # did not change — the telling of it did. Listed as a migration, never as an
                # elimination
                delta["index_migrated"].append(key)
            else:
                delta["removed" if aligned(item, room) else "missing"].append(key)
    history = dict(previous.get("history", {})) if previous else {}
    changes = {key: kind for kind, keys in delta.items() for key in keys}
    for key, issue in (issues | gone).items():
        if key in changes or key not in history:
            entry = dict(revision=revision, change=changes.get(key, "baseline"), evidence=issue["text"],
                         at=datetime.now(timezone.utc).isoformat(), rollback=rollback)
            history[key] = [*history.get(key, []), entry]
    return dict(revision=revision, base_revision=previous["revision"] if previous else None,
                issues=issues, gone=gone, seen=sorted(seen.union(issues)), delta=delta, rollback=rollback,
                history=history)


def index_path(cfg, revision):
    return cfg.workspace / "audit/revisions" / (digest(revision) + ".json")


def current(cfg, files=None, room=None, *, revision=None):
    revision = revision or browse.revision(cfg.wiki_dir)
    cached = read_json(index_path(cfg, revision))
    if cached:
        return cached
    rid = worktree.corpus_id(cfg.wiki_dir, revision[4:]) if revision.startswith("git:") else None
    room = room or room_for(cfg, rid)
    files = files if files is not None else lint.load_wiki(cfg.wiki_dir)
    previous, rollback = None, False
    if rid:
        # Recover a missing index from the parent publication, never the run reused by rollback.
        parents = worktree.git(cfg.wiki_dir, "show", "-s", "--format=%P", revision[4:]).split()
        if parents:
            previous = read_json(index_path(cfg, "git:" + parents[0]))
            rollback = worktree.git(cfg.wiki_dir, "show", "-s", "--format=%s", revision[4:]).startswith("rollback:")
    return snapshot(revision, extract(files, room, rid), room, previous, rollback)


def initialize(cfg):
    """The first Git commit can wrap a previously served, adjudicated Markdown library."""
    wiki = cfg.wiki_dir
    before = None
    if not (wiki / ".git").exists() and any(wiki.rglob("*.md")):
        before = current(cfg)
    head = worktree.initialize(wiki)
    if before:
        # Initializing Git didn't change any evidence. Preserve the original event epochs.
        before["revision"] = "git:" + head
        write_json(index_path(cfg, before["revision"]), before)
    return head


def prepare(cfg, previous, revision, wiki, room, rid=None, rollback=False):
    issues = extract(lint.load_wiki(wiki), room, rid)
    result = snapshot(revision, issues, room, previous, rollback)
    write_json(index_path(cfg, revision), result)
    return result


def report_for(snap):
    return {"revision": snap["revision"], "base_revision": snap["base_revision"],
            "conflict_delta": snap["delta"], "issue_count": len(snap["issues"])}


class StaleDecision(ValueError):
    pass


def events(cfg):
    path = cfg.workspace / "audit/decisions.sqlite3"
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
            return []
        return [dict(json.loads(data), seq=seq) for seq, data in db.execute("SELECT seq,data FROM events ORDER BY seq")]

def latest_seq(cfg) -> int:
    """The number of the newest decision on record, read on its own: what a page polls to tell
    whether the decisions moved, without loading the log or reading the wiki. 0 when none is."""
    path = cfg.workspace / "audit/decisions.sqlite3"
    if not path.is_file():
        return 0
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT MAX(seq) FROM events").fetchone()[0] or 0
    except sqlite3.Error:  # a store with no table of events yet
        return 0


class Kept:
    """Readings kept from one request to the next, apart by all they were read from. A reading goes
    under every dimension that could change it — the workspace, who is asking, the issue, the scope
    asked, the revision, the newest event's number and the digest of the decisions in force — so one
    behind a changed decision is not found again, nor one behind an event that moved the number
    alone. The newest stay; the oldest give way."""

    def __init__(self, size=256):
        self._size, self._entries, self._lock = size, OrderedDict(), threading.Lock()

    def get(self, key):
        with self._lock:
            if key not in self._entries:
                return None
            self._entries.move_to_end(key)
            return self._entries[key]

    def put(self, key, value):
        with self._lock:
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self._size:
                self._entries.popitem(last=False)

    def clear(self):
        with self._lock:
            self._entries.clear()


def decision(snap, key, body, actor):
    item = snap["issues"].get(key)
    if not item or body.revision != snap["revision"] or body.evidence_hash != item["evidence_hash"]:
        raise StaleDecision("知识库或证据已变化，请刷新后重新核对")
    related = snap["gone"].get(body.related_issue)
    if body.related_issue and body.related_issue not in snap["delta"]["missing"]:
        raise ValueError("只能关联本次未检出的历史议题")
    if body.status == "resolved":
        if item["ambiguous"]:
            raise ValueError("证据不完整或存在多个取值组合，请先核对来源")
        if not body.conclusion.strip() or not body.reason.strip():
            raise ValueError("裁决需要结论和依据")
    return dict(issue_id=key, revision=snap["revision"], epoch=item["epoch"], actor=actor,
                related_issue=body.related_issue, related_evidence=related["text"] if related else None,
                evidence_hash=item["evidence_hash"], at=datetime.now(timezone.utc).isoformat(),
                status=body.status, conclusion=body.conclusion.strip() if body.status == "resolved" else "",
                reason=body.reason.strip(), scope=body.scope.strip(), evidence=item["text"])


def save(cfg, event, expected):
    path = cfg.workspace / "audit/decisions.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, issue TEXT, data TEXT)")
        key = event["issue_id"]
        last = db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE issue=?", (key,)).fetchone()[0]
        if last != expected:
            raise StaleDecision("处理记录已更新，请刷新后重试")
        db.execute("INSERT INTO events(issue,data) VALUES(?,?)", (key, json.dumps(event, ensure_ascii=False)))


def view(snap, history):
    grouped = defaultdict(list)
    for event in history:
        grouped[event["issue_id"]].append(event)
    issues = []
    for key, item in (snap["issues"] | snap["gone"]).items():
        log = grouped[key]
        last = log[-1] if log else {}
        stale = bool(last and (last["epoch"] != item["epoch"] or last["evidence_hash"] != item["evidence_hash"]))
        status = "open" if stale else last.get("status", "open")
        change = next((k for k, ids in snap["delta"].items() if key in ids), None)
        issues.append(dict(item, status=status, stale=stale, history=log, seq=last.get("seq", 0), change=change,
                           publications=snap.get("history", {}).get(key, [])))
    return {**report_for(snap), "issues": issues, "rollback": snap["rollback"],
            "summary": {k: len(v) for k, v in snap["delta"].items()},
            "decision_version": history[-1]["seq"] if history else 0}


IN_FORCE = ("seq", "conclusion", "reason", "scope", "actor", "at")  # what a decision in force is read by
REVIEW_NOTE = "[裁决待复核]"  # marks, in an answer's private copy, a ruling that no longer holds
REVIEW_REASONS = ("inactive", "stale", "ambiguous", "unresolved", "scope_unspecified", "scope_mismatch",
                  "evidence_pending", "evidence_unknown")


def scope_match(decision, requested):
    """Whether a decision in force covers what was asked: `exact` when both scopes are given and
    equal as whole texts, `mismatch` when they differ, `unspecified` when either is missing or blank.
    Nothing is inferred — no synonym, no wider or narrower term — so a mismatch means cover cannot be
    confirmed. With no decision in force it is `not_applicable`."""
    if not decision:
        return "not_applicable"
    wanted, declared = (requested or "").strip(), (decision.get("scope") or "").strip()
    if not wanted or not declared:
        return "unspecified"
    return "exact" if wanted == declared else "mismatch"


def evidence_status_of(item):
    """How the evidence of one issue stands: checked in the structured form the audit reads
    (`standard`), waiting to be (`pending`), or of a record from before the flag was kept (`unknown`)."""
    if "verified" not in item:
        return "unknown"
    return "standard" if item["verified"] else "pending"


def in_force(item, active):
    """The decision in force on an issue, or None. Only the latest event counts, and only while the
    issue is current, its evidence and epoch are the ones the event was made against, and the evidence
    is not ambiguous: a record that no longer meets them is history, never a fallback to an earlier
    ruling."""
    last = item["history"][-1] if item["history"] else None
    if not active or last is None or last["status"] != "resolved" or item["stale"] or item["ambiguous"]:
        return None
    return {**{key: last[key] for key in IN_FORCE}, "seq": last.get("seq", 0)}


def review_reasons(item, match):
    """Why what is in force cannot simply be applied, each reason that holds. The scope reasons are
    about a decision in force alone. An empty list means: a decision in force, exact for the scope
    asked, on checked evidence."""
    reasons = []
    if not item["active"]:
        reasons.append("inactive")
    if item["stale"]:
        reasons.append("stale")
    if item["ambiguous"]:
        reasons.append("ambiguous")
    if item["active"] and not item["stale"] and not item["ambiguous"] and not item["current_decision"]:
        reasons.append("unresolved")
    if item["current_decision"] and match in ("unspecified", "mismatch"):
        reasons.append("scope_" + match)
    if item["evidence_status"] in ("pending", "unknown"):
        reasons.append("evidence_" + item["evidence_status"])
    return reasons


def in_scope(item, scope):
    """The same issue, read for a question about `scope`: whether the decision in force applies to it,
    and what still stands in the way."""
    current = item["current_decision"]
    match = scope_match(current, scope)
    return dict(item, requested_scope=scope, scope_match=match,
                applicable_decision=current if match == "exact" else None,
                review_reasons=review_reasons(item, match))


def project(snap, history, scope=None):
    """The one reading of what is decided now, from one snapshot and the events visible beside it:
    `audit.view` as it always was, and on every issue the decision in force and whether it applies to
    `scope`. Page, single issue, answer annotation and digest all read this, so none tells of a
    ruling the others do not.

    `active` says whether the issue is in the current snapshot: one that is gone, or only in a
    revision since replaced, keeps its history and is never settled. `by_id` indexes the issues.
    `snapshot` names what the reading was made from: the knowledge revision, the newest event's
    number, a digest of the decisions in force, and how the evidence stands over the whole library."""
    state = view(snap, history)
    by_id, settled = {}, []
    for item in state["issues"]:
        active = item["issue_id"] in snap["issues"]
        read = dict(item, active=active, evidence_status=evidence_status_of(item),
                    current_decision=in_force(item, active))
        read = in_scope(read, scope)
        by_id[item["issue_id"]] = read
        if read["current_decision"]:
            settled.append(read)
    settled.sort(key=lambda issue: issue["issue_id"])
    seq = max((event.get("seq", 0) for event in history), default=0)
    snapshot = {"knowledge_revision": snap["revision"], "decision_seq": seq,
                "effective_decision_digest": digest([(issue["issue_id"], issue["history"]) for issue in settled]),
                "verification_status": _verification(state["issues"])}
    return {**state, "issues": list(by_id.values()), "by_id": by_id, "snapshot": snapshot}


def annotate(pages, state):
    """Project current decisions only into a private copy. Keep original line numbers intact. A
    ruling that no longer holds is marked for review by its state alone — its terms are not written,
    so nothing in the copy can be mistaken for a decision in force."""
    # Only our own projection can create these markers, including on pages without an active decision.
    pages = {path: body.replace("[人工裁决]", "[原文备注]").replace(REVIEW_NOTE, "[原文备注]")
             for path, body in pages.items()}
    edits = defaultdict(dict)
    for item in state["issues"]:
        active = item["active"] if "active" in item else item["change"] not in ("removed", "missing")
        current = item.get("current_decision")
        if current is None and "current_decision" not in item:
            # A bare `view`: the rule it was read by, for a caller that has not moved to `project`.
            current = in_force(item, active)
        last = item["history"][-1] if item["history"] else None
        if current is not None:
            note = "[人工裁决] " + json.dumps({k: current[k] for k in ("conclusion", "reason", "scope", "actor", "at")},
                                            ensure_ascii=False)
        elif active and last is not None and last["status"] == "resolved":
            note = REVIEW_NOTE + " " + json.dumps(
                {"status": "stale" if item["stale"] else "ambiguous",
                 "note": "旧裁决已失效，仅作历史记录；须复核证据后重新裁决，不要采用"}, ensure_ascii=False)
        else:
            continue
        for pos in item["occurrences"]:
            edits[pos["path"]][pos["line"]] = note
    for path, lines in edits.items():
        body = pages[path].splitlines(keepends=True)
        for n, note in lines.items():
            body[n-1] = body[n-1].rstrip("\r\n") + " " + note + "\n"
        pages[path] = "".join(body)
    return pages


@dataclass(frozen=True)
class Pinned:
    """What one answer is said from: the pages as it will see them, and the versions of what they
    hold. The knowledge revision and the decision digest together are the `version` the retrieval
    index is keyed by."""

    pages: dict                 # the wiki pages, the settled decisions applied into them
    knowledge_revision: str     # the published snapshot the pages were pinned from, e.g. "git:<commit>"
    decision_version: str       # a stable digest of the decisions in force as the pages were pinned
    verification_status: str    # "standard" nothing waits to be checked, "pending" something does,
                                # "unknown" records from before the flag was kept
    conflicts: list             # the issues not settled, for whoever shows the answer
    decisions: list             # the issues settled, as they were applied
    snapshot: dict = field(default_factory=dict)  # what the view was pinned from, as `project` names it

    @property
    def version(self) -> str:
        """The key the retrieval index keeps: the knowledge and its decisions in one string."""
        return f"{self.knowledge_revision}:{self.decision_version}"


def _verification(issues) -> str:
    """Whether anything in the pinned view still waits to be checked: its evidence was not read in
    the structured form the audit works from."""
    if any("verified" not in issue for issue in issues):
        return "unknown"
    return "pending" if any(not issue["verified"] for issue in issues) else "standard"


def _carried(issue) -> dict:
    """An issue as an answer event can carry it: where it is and what it says, with the decision in
    force beside the latest record of handling — which is history once it is no longer in force."""
    carried = {key: issue[key] for key in ("issue_id", "topic", "text", "status", "stale", "active",
                                            "ambiguous", "evidence_status", "current_decision")}
    carried["paths"] = sorted({place["path"] for place in issue["occurrences"]})
    carried["sources"] = [{key: source[key] for key in
                           ("doc_slug", "title", "url", "quote", "source_line", "approximate")
                           if key in source} for source in issue["sources"]]
    if issue["history"]:
        last = issue["history"][-1]
        carried["decision"] = {key: last.get(key) for key in
                               ("status", "conclusion", "reason", "scope", "actor", "at")}
        if not issue["current_decision"]:
            carried["decision"]["historical"] = True
    return carried


def pin_view(cfg, destination, history=None, *, pages=None, revision=None) -> Pinned:
    """Pins the wiki as one answer will see it: the pages written out with the settled decisions
    applied, and the versions and issues that went with them."""
    if not cfg.wiki_dir.is_dir():
        raise FileNotFoundError(f"wiki directory does not exist: {cfg.wiki_dir}")
    pages = lint.load_wiki(cfg.wiki_dir) if pages is None else pages
    snap = current(cfg, pages, revision=revision)
    state = project(snap, events(cfg) if history is None else history)
    pages = annotate(pages, state)
    destination.mkdir(parents=True, exist_ok=True)
    for name, value in pages.items():
        write_text(destination / name, value)
    live = [issue for issue in state["issues"] if issue["active"]]
    return Pinned(pages, snap["revision"],
                  state["snapshot"]["effective_decision_digest"],
                  state["snapshot"]["verification_status"],
                  [_carried(issue) for issue in live if not issue["current_decision"]],
                  [_carried(issue) for issue in live if issue["current_decision"]],
                  state["snapshot"])


def pin(cfg, destination, history=None):
    """The pages an answer is said from, and the version of what they hold: the pair the wiki is
    pinned under. The same pinning in full is `pin_view`."""
    pinned = pin_view(cfg, destination, history)
    return pinned.pages, pinned.version
