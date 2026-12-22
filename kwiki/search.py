"""Finding where in the published wiki a question is likely answered, before the model is asked.

The question itself is searched for: the lines of the wiki that share its words, ranked by how many
of them and how rare they are. A line of the wiki holds about one fact and carries its own source,
so it is what a search returns, with the path and the line to read around. Retrieval only finds the
way in: the facts, their sources and the conflicts are still the model's to read in the wiki itself.

Nothing here needs a model or a dependency. Chinese is matched by its two-character pieces, English
and identifiers by their words, so a question put in other words than the wiki uses may find
nothing. The question is then answered as it was before, from the index of the wiki.
"""
from __future__ import annotations

import math
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import browse, lint
from .lint import STUB, load_wiki

LEADS = 8  # lines a question is given at most
ROOM = 1500  # characters of them together
LINE_ROOM = 260  # of one line: a lead says where to read, not all that line says
COVER = 1 / 3  # of the question's weight the first lines, with their pages, have to account for
FLOOR = 0.1  # of the best score a line has to have to be a lead at all
DEPTH = 2  # lines one page gives before the others have given their first, when there are others
K1, B = 1.5, 0.4  # BM25: how much a repeated word still adds, and how much a long line gives up
NAMED, TITLE, DESCRIBED, UNDER = 3.5, 1.2, 1.2, 1.15  # what a line gains from its page being named
# in the question, sharing a word with it, being described in the question's words, or lying under a
# heading in them
SUMMARY = 0.2  # what a page's description counts for beside a line of the page that says the same
WIDE = (0.3, 0.7)  # how much of the question a line, with its page, has to account for: the low end
# is what a line gets for one word of it, the high end for all of it

IDENTIFIER = re.compile(r"[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*")
SEAMS = re.compile(r"[._/-]|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])")
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
CITATION = re.compile(r"\[source:[^\]]*\]")  # a line's sources say where it is from, not what it is about
RULE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")  # the row of a table that says how wide its columns are
BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+")  # how a list line begins
# Pieces of a question that ask rather than name: they weigh nothing.
ASKING = {"什么", "怎么", "怎样", "如何", "哪些", "哪个", "哪里", "是否", "有没有", "一下", "请问", "告诉", "介绍",
          "说明", "解释", "这个", "那个", "这些", "那些", "我们", "你们", "他们", "多少", "时候", "大致", "大概"}
# Characters that only hold a sentence together. A piece of a question with one of them weighs less
# than a word; with two, it asks and weighs nothing.
LIGHT = set("的了是吗呢吧啊呀嘛怎哪什么谁何和跟与或")
# English words that only hold a question together.
EMPTY = {"a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "at", "by", "with", "from", "is", "are",
         "was", "were", "be", "been", "it", "its", "this", "that", "these", "those", "what", "which", "who",
         "how", "why", "when", "where", "does", "do", "did", "can", "could", "should", "would", "will",
         "any", "many", "much", "please", "tell", "about", "me", "us", "there"}
ROOT_FACTS = frozenset(lint.ROOT_FILES - {"_index", "_schema", "SKILL"})  # the root files that hold facts;
# the index, the schema and SKILL.md are read, not searched
HEAD = "【按这个问题检索到的候选】相关度从高到低，是知识库里的原句，只是线索：事实、出处和冲突以你读到的 wiki/ 原文为准。"


def words(text: str) -> list[str]:
    """What `text` is made of, to be matched by: English words and identifiers, whole and by their
    parts (`order-service` is `order-service`, `order`, `service`), and the two-character pieces of
    Chinese (`超时策略` is `超时`, `时策`, `策略`)."""
    out = []
    for found in IDENTIFIER.finditer(text):
        out.append(found.group().lower())
        parts = [part.lower() for part in SEAMS.split(found.group()) if len(part) > 1]
        if len(parts) > 1:
            out += parts
    for found in HAN.finditer(text):
        run = found.group()
        out += [run[i:i + 2] for i in range(len(run) - 1)]
    return out


def asked(question: str) -> dict[str, float]:
    """The pieces of a question and what each weighs: a word 1, a piece with one character that only
    holds a sentence together 0.4, a piece that only asks nothing."""
    weights: dict[str, float] = {}
    for found in IDENTIFIER.finditer(question):
        whole = found.group().lower()
        if whole not in EMPTY:
            weights[whole] = 1
        parts = [part.lower() for part in SEAMS.split(found.group()) if len(part) > 1 and part.lower() not in EMPTY]
        if len(parts) > 1:
            for part in parts:
                weights[part] = 1
    for found in HAN.finditer(question):
        run = found.group()
        for i in range(len(run) - 1):
            piece = run[i:i + 2]
            light = sum(char in LIGHT for char in piece)
            weights[piece] = 0 if piece in ASKING or light == 2 else 0.4 if light else 1
    return {piece: weight for piece, weight in weights.items() if weight}


@dataclass(frozen=True)
class Hit:
    """A line of the wiki a question is answered near."""
    path: str
    number: int
    text: str
    section: str
    score: float


@dataclass(frozen=True)
class _Page:
    names: tuple[str, ...]  # the page's name and aliases, as written
    title: frozenset[str]  # their words
    described: frozenset[str]  # words of its description

    def named_in(self, question: str) -> bool:
        """Whether the question names the page: a name or an alias of it is written in the question."""
        asked = question.lower()
        edge = r"(?<![a-z0-9_-]){}(?![a-z0-9_-])"  # `order` is not named in `orders`, `oms` is in `OMS 的`
        return any(re.search(edge.format(re.escape(name.lower())), asked) for name in self.names if name)


class Index:
    """The lines of one version of the wiki by their words, a page's description among them: it is
    where a page says what it is about."""

    def __init__(self, pages: dict[str, str]):
        self.lines: list[tuple[str, int, str, str]] = []  # path, number, text, section
        self.page_of: list[int] = []
        self.under: list[frozenset[str]] = []  # words of the heading each line is under
        self.length: list[int] = []
        self.postings: dict[str, list[tuple[int, int]]] = {}
        self.pages: list[_Page] = []
        self.about: list[int | None] = []  # the line that holds each page's description
        total = 0

        def take(path: str, number: int, text: str, section: str, page: int) -> None:
            nonlocal total
            counted = Counter(words(CITATION.sub("", BULLET.sub("", text))))
            index = len(self.lines)
            self.lines.append((path, number, text, section))
            self.page_of.append(page)
            self.under.append(frozenset(words(section)))
            self.length.append(sum(counted.values()))
            total += self.length[-1]
            for word, times in counted.items():
                self.postings.setdefault(word, []).append((index, times))

        for path, text in sorted(pages.items()):
            stem = PurePosixPath(path).stem
            if "/" not in path and stem not in ROOT_FACTS:
                continue
            front = browse.frontmatter(text)
            aliases = front.get("aliases") or []
            aliases = [aliases] if isinstance(aliases, str) else aliases
            description = str(front.get("description") or "").strip()
            names = tuple([stem, *map(str, aliases)])
            self.pages.append(_Page(names, frozenset(words(" ".join(names))), frozenset(words(description))))
            self.about.append(None)
            page = len(self.pages) - 1
            every = text.splitlines()
            body = every
            for first, line in enumerate(every):
                if first and line.strip() == "---":
                    body = every[first + 1:]
                    break
                if description and line.startswith("description:") and self.about[page] is None:
                    take(path, first + 1, description, "", page)
                    self.about[page] = len(self.lines) - 1
            section, fenced = "", False
            for number, raw in enumerate(body, len(every) - len(body) + 1):
                line = raw.strip()
                if line.startswith("```") or line.startswith("~~~"):
                    fenced = not fenced
                    continue
                if fenced or not line:
                    continue
                if line.startswith("#"):
                    section = line.lstrip("#").strip()
                    continue
                if RULE.match(line) or len(line) < 6 or STUB.match(line):
                    continue
                take(path, number, line, section, page)
        self.average = total / max(len(self.lines), 1)

    def search(self, question: str, limit: int = LEADS) -> list[Hit]:
        """The lines that best account for `question`, best first and at most `limit` of them.
        Nothing when the words of the question are not the wiki's."""
        pieces = asked(question)
        if not pieces or not self.lines:
            return []
        # What of the question's wording each line has (`evidence`: the more of it and the rarer, the
        # more) and which pieces (`found`).
        evidence: dict[int, float] = {}
        found: dict[int, set[str]] = {}
        for piece, worth in pieces.items():
            posted = self.postings.get(piece)
            if not posted:
                continue
            rarity = math.log(1 + (len(self.lines) - len(posted) + 0.5) / (len(posted) + 0.5))
            for line, times in posted:
                within = times * (K1 + 1) / (times + K1 * (1 - B + B * self.length[line] / self.average))
                evidence[line] = evidence.get(line, 0.0) + worth * rarity * within
                found.setdefault(line, set()).add(piece)
        if not evidence:
            return []
        worth_all = sum(pieces.values())
        full = {piece for piece, worth in pieces.items() if worth >= 1}  # the words, as against the filler
        named = {number for number, page in enumerate(self.pages) if page.named_in(question)}
        runs = [[run[i:i + 2] for i in range(len(run) - 1)] for run in HAN.findall(question)]
        whole = [token.lower() for token in IDENTIFIER.findall(question) if len(SEAMS.split(token)) > 1]
        of_page: dict[int, list[int]] = defaultdict(list)
        for line in evidence:
            of_page[self.page_of[line]].append(line)
        # A page named in the question whose lines only repeat what it is named says nothing on the
        # question but what it is: the page itself is the lead, and its description is where to start.
        alone = {number for number, lines in of_page.items() if number in named and self.about[number] in lines
                 and not any(found[line] - self.pages[number].title for line in lines if line != self.about[number])}
        scores: dict[int, float] = {}
        for line, weight in evidence.items():
            number = self.page_of[line]
            page = self.pages[number]
            summary = line == self.about[number]
            # A page named in the question is the one to answer it, and so are its lines; a page sharing
            # a word with it is the more likely. A description says what a page is about, and counts for
            # less than a line of it that says something.
            standing = NAMED if number in named else TITLE if page.title & pieces.keys() else 1
            gain = (NAMED if number in alone else SUMMARY * standing) if summary else \
                standing * (DESCRIBED if page.described & full else 1) * (UNDER if self.under[line] & full else 1)
            # A stretch of the question that the line has word for word counts for more, the longer the more.
            phrase = max([0, *(len(token) for token in whole if token in found[line]),
                          *(stretch(run, found[line]) for run in runs)])
            if phrase >= 4 and not summary:
                gain *= min(1 + 0.15 * (phrase - 3), 2)
            # The more of the question a line, with its page, accounts for, the more likely it answers all of it.
            accounted = found[line] | page.title | page.described
            breadth = sum(worth for piece, worth in pieces.items() if piece in accounted) / worth_all
            scores[line] = weight * gain * (WIDE[0] + (WIDE[1] - WIDE[0]) * breadth)
        ranked = []
        for number, lines in of_page.items():
            # A line that only repeats what its page is named says nothing on it. When no line of the
            # page says more, the page itself is the lead: its description is where to start reading.
            title, summary = self.pages[number].title, self.about[number]
            saying = [line for line in lines if line != summary and found[line] - title]
            spoken = set().union(*(found[line] for line in saying)) if saying else set()
            if summary in lines and (not saying or not found[summary] - title <= spoken):
                saying.insert(0, summary)  # it speaks of a part of the question no line of the page does
            ranked += saying
        ranked.sort(key=lambda line: (-scores[line], self.lines[line][:2]))
        # Whether the wiki speaks of what is asked at all: the first lines, with their pages, have to
        # stand for a fair part of the question, or what matched were words shared by accident.
        seen: set[str] = set()
        for line in ranked[:5]:
            page = self.pages[self.page_of[line]]
            seen |= found[line] | page.title | page.described
        if sum(worth for piece, worth in pieces.items() if piece in seen) < COVER * worth_all:
            return []
        chosen, held, per_page = [], [], Counter()
        for line in ranked:
            if scores[line] < FLOOR * scores[ranked[0]]:
                break  # far below the best, a line shares the question's words by chance
            number = self.page_of[line]
            if per_page[number] >= DEPTH and len(chosen) < limit // 2:
                held.append(line)  # the other pages give their best first
                continue
            per_page[number] += 1
            chosen.append(line)
            if len(chosen) == limit:
                break
        chosen += held[:limit - len(chosen)]  # what a page held back still has its place when others ran short
        return [Hit(*self.lines[line], scores[line]) for line in chosen]


def stretch(pieces: list[str], found: set[str]) -> int:
    """How long a stretch of the question, in characters, the line has piece after piece."""
    best = run = 0
    for piece in pieces:
        run = run + 1 if piece in found else 0
        best = max(best, run)
    return best + 1 if best else 0


def block(hits: list[Hit]) -> str:
    """The hits as they go under the question the model is asked: what they are, then where each is
    and what it says, within about ROOM characters in all. Nothing for no hits."""
    out, size = [], 0
    for hit in hits:
        text = hit.text[:LINE_ROOM] + ("…" if len(hit.text) > LINE_ROOM else "")
        if out and size + len(text) > ROOM:
            break
        note = f"（{hit.section}）" if hit.section else ""
        out.append(f"{len(out) + 1}. wiki/{hit.path}:{hit.number}{note} {text}")
        size += len(text)
    return "\n".join([HEAD, *out]) if out else ""


class Retrieval:
    """The index of the published wiki for the questions of one service, built again when what is
    published changes. `built` counts the times, for whoever keeps an eye on it."""

    def __init__(self, limit: int = LEADS):
        self.limit = limit
        self.built = 0
        self._version, self._index = None, None
        self._lock = threading.Lock()  # questions are answered together, and each comes here off the loop

    def hits(self, version: str, pages: dict[str, str], question: str) -> list[Hit]:
        """Where `question` is likely answered in the wiki at `version`, whose pages are `pages`.
        To be called off the loop: building an index takes a moment."""
        with self._lock:  # one build at a time; a search runs on the index it was handed
            if version != self._version:
                self._index, self._version = Index(pages), version
                self.built += 1
            index = self._index
        return index.search(question, self.limit)

    def for_dir(self, wiki_dir: Path, question: str) -> list[Hit]:
        """For a wiki read from its directory, as the command line reads it."""
        return self.hits(browse.revision(wiki_dir), load_wiki(wiki_dir), question)


def found(hits: list[Hit]) -> dict:
    """What a search came up with, as facts: how many passages, and the closest of them. A page says
    it in its reader's language; `told` says it in Chinese, for the transcript and for a client that
    reads no further."""
    return {"count": len(hits), "best": f"wiki/{hits[0].path}:{hits[0].number}"} if hits else {"count": 0}


def told(hits: list[Hit]) -> str:
    """What the trace of a question says of its search."""
    if not hits:
        return "没有匹配：知识库里没有和问题用词相近的句子"
    return f"{len(hits)} 条候选，最相关的是 wiki/{hits[0].path}:{hits[0].number}"
