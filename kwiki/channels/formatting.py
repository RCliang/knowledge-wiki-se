"""What an answer looks like in a chat: the answer, its citations, its pages, its conflicts and its
decisions, shaped once for every channel.

The card itself — Feishu's JSON, Slack's Block Kit — is each adapter's own; what goes into it is
not. `FormattedAnswer` is that shared part: the body as a card can show it, the sources numbered as
the body cites them, the pages named with links that open the wiki as it stands now, and the
conflicts and settled decisions the reader should know the answer stands among. What is trimmed
when a card runs out of room is decided here too: the body gives way, the conflicts, the decisions
and the sources do not.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from ..query import unanswered

TITLE_ROOM = 60  # characters of a question its card has room to name
CITED = re.compile(r"\[source:\s*([a-z0-9-]+)\s*(?:\|[^\]]*)?\]", re.I)  # a citation as the agent writes it
WIKILINK = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")  # a page named in an answer
HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*#*\s*$")
ROW = re.compile(r"^\s*\|.*\|\s*$")
NOTE_WHEN_CUT = "（回答太长，卡片里只放得下前面这一部分。）"


def for_card(markdown: str) -> str:
    """An answer as the markdown of a card can show it: a heading becomes a bold line, a table stays
    in a code block the card would otherwise leave out, and a page an answer links to is named
    plainly. A code block is left as it is."""
    out, table, code = [], False, False
    lines = markdown.split("\n")
    for index, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            if table:
                out.append("```")  # the table ends where the block begins
                table = False
            code = not code
            out.append(line)
            continue
        if code:
            out.append(line)
            continue
        # A row is one of a table while one is going on, or when the next line says how wide its columns are.
        next_is_rule = (index + 1 < len(lines) and ROW.match(lines[index + 1])
                        and set(lines[index + 1].strip()) <= set("|-: "))
        row = bool(ROW.match(line)) and (table or next_is_rule)
        if row and not table:
            out.append("```")
        elif not row and table:
            out.append("```")
        table = row
        if not row:
            heading = HEADING.match(line)
            if heading:
                line = f"**{heading.group(1)}**"
            line = WIKILINK.sub(lambda linked: linked.group(2) or linked.group(1).strip(), line)
        out.append(line)
    if table:
        out.append("```")
    return "\n".join(out)


def title_of(question: str) -> str:
    question = " ".join(question.split())
    return question if len(question) <= TITLE_ROOM else question[:TITLE_ROOM - 1] + "…"


def cleaned(url: str) -> str:
    """A `public_url` as links can be built on it, or "" when it is not one to build on. The address
    the service is reached under is not guessed from a chat's own address: it is named in the
    configuration, and it is the one an outside link may use."""
    if not url:
        return ""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.username or parts.password:
        return ""
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


@dataclass(frozen=True)
class ShownSource:
    """A document the answer cites, numbered as the body names it. `url` is the document's own
    address when it has one — the wiki's page for it, not a card's."""
    number: int
    name: str
    url: str = ""


@dataclass(frozen=True)
class ShownPage:
    """A page the answer names. `url` opens the wiki as it stands now, which is not necessarily the
    version the answer was said from — the note beside the pages says so."""
    name: str
    url: str = ""


@dataclass(frozen=True)
class FormattedAnswer:
    """An answer as any chat can show it, with nothing of any platform in it."""
    title: str
    body: str                 # the answer as card markdown, its citations numbered
    state: str                # answered / unanswered / failed
    truncated: bool           # the body was cut to fit
    sources: list             # ShownSource, in the order the body cites them
    pages: list               # ShownPage, in the order the body names them
    pages_note: str           # "查看当前版本" when the links open the wiki as it now stands
    conflicts: list           # a line each: what conflicts, where, on whose word
    decisions: list           # a line each: what was settled, and how
    seconds: object = None    # how long the answer took, when the event says
    steps: int = 0
    knowledge_revision: str = ""
    verification_status: str = ""


def conflict_lines(conflicts: list) -> list:
    """A conflict a reader can take in in a line: what it is about, where, and the sides it is
    between. Both sides are named — a conflict is not resolved by leaving one out."""
    lines = []
    for carried in conflicts:
        where = "、".join(Path(path).stem for path in carried.get("paths") or [])
        names = " 与 ".join(str(s.get("title") or s.get("doc_slug")) for s in carried.get("sources") or [])
        lines.append(f"⚠️ {carried.get('topic', '')}（{where}）{('：' + names) if names else ''}")
    return lines


def decision_lines(decisions: list) -> list:
    """A settled decision in a line: what it settled, and what was concluded."""
    lines = []
    for carried in decisions:
        said = carried.get("decision") or {}
        why = f"（{said.get('reason')}）" if said.get("reason") else ""
        lines.append(f"✅ {carried.get('topic', '')}：{said.get('conclusion', '')}{why}")
    return lines


def format_answer(question: str, event: dict, public_url: str = "", room: int = 6000,
                  steps: int = 0) -> FormattedAnswer:
    """Shapes one answer event, as it left the answer service, into what a chat shows. The body gives
    way when there is not room; the conflicts, the decisions and the sources never do. `steps` is
    how many steps the answer took, as the one iterating its events has counted them."""
    text, status = event.get("text") or "", event.get("status") or "ok"
    base = cleaned(public_url)
    answer = text if len(text) <= room else text[:room] + "\n\n" + NOTE_WHEN_CUT
    place = {source["doc_slug"]: n for n, source in enumerate(event.get("sources") or [], 1)}

    def number(cited) -> str:
        slug = cited.group(1)
        base_slug = re.sub(r"-part\d+$", "", slug)
        return f"[{place.get(slug) or place.get(base_slug) or '?'}]"

    body = for_card(CITED.sub(number, answer)) if text else ""
    sources = [ShownSource(n, str(source.get("title") or source.get("doc_slug") or source["doc_slug"]),
                           str(source.get("url") or ""))
               for n, source in enumerate(event.get("sources") or [], 1)]
    pages = [ShownPage(Path(path).stem, f"{base}/#/wiki/{quote(path)}" if base else "")
             for path in event.get("pages") or []]
    usage = event.get("usage") or {}
    return FormattedAnswer(
        title=title_of(question),
        body=body,
        state="failed" if status == "failed" else ("unanswered" if unanswered(text) else "answered"),
        truncated=len(text) > room,
        sources=sources,
        pages=pages,
        pages_note="查看当前版本" if pages and base else "",
        conflicts=conflict_lines(event.get("conflicts") or []),
        decisions=decision_lines(event.get("decisions") or []),
        seconds=usage.get("seconds"),
        steps=steps,
        knowledge_revision=event.get("knowledge_revision") or "",
        verification_status=event.get("verification_status") or "")
