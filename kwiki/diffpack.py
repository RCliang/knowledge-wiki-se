"""One document's difference, packaged for a task to work from: the unified diff with its
context, the facts of where it came from, and a budget that counts the whole task — the
difference, the context, the instruction, the affected paths, and the room the model's answer
needs.

A package is never split and never truncated: what a batch cannot hold whole, the batch says so
and the document stands alone. The counts — blocks, characters, the reason a batch broke — are
recorded for the report, so a run can say what it did and why, not merely that it did.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

DIFF_CONTEXT = 5  # the lines of context around each block
PART = re.compile(r"\.part\d+$")  # a batch file's slice of a longer document
HEAD = "---- kwiki diff ----"


@dataclass
class Pack:
    """One document's difference, as a task takes it."""
    slug: str
    text: str            # the packaged difference, header and all
    chars: int           # the complete-task budget it consumes on its own
    blocks: int          # difference blocks
    old_hash: str
    new_hash: str
    affected: list       # the pages the change is expected to touch


def original_of(name: str) -> str:
    """The document a batch file's name stands for: a `.partN` slice maps back to its whole."""
    return PART.sub("", name)


def package(record: dict, old_text: str, new_text: str, affected: list) -> Pack:
    """Writes one document's difference as the plan packages it: a header naming the document,
    its date, its source, its old and new digests, its blocks' line ranges and the pages the
    change touches — and below it the unified diff, five lines of context around each block."""
    diff = list(difflib.unified_diff(old_text.splitlines(), new_text.splitlines(), n=DIFF_CONTEXT,
                                     fromfile=f"{record['slug']} (old)", tofile=f"{record['slug']} (new)",
                                     lineterm=""))
    blocks = [line for line in diff if line.startswith("@@")]
    header = [
        HEAD,
        f"document: {record['slug']}",
        f"old-hash: {record['old_hash']}",
        f"new-hash: {record['new_hash']}",
        f"blocks: {len(blocks)} ({'; '.join(blocks) or 'none'})",
        f"affected: {', '.join(affected) or '(none named)'}",
        f"verify: {', '.join(record.get('verify') or []) or '(none marked)'}",
    ]
    text = "\n".join(header + diff) + "\n"
    return Pack(slug=record["slug"], text=text, chars=len(text) + sum(len(p) for p in affected),
                blocks=len(blocks), old_hash=record["old_hash"], new_hash=record["new_hash"],
                affected=list(affected))


@dataclass
class Batch:
    """A task's worth of packages: whole documents, never slices of them."""
    members: list                 # the slugs, in order
    packs: list
    chars: int                    # the complete-task budget it consumes
    blocks: int
    reason: str = ""              # why the batch broke where it did


def plan_batches(packs: list[Pack], *, batch_chars: int, instruction_chars: int = 2_000,
                 reserve_chars: int = 4_000) -> list[Batch]:
    """Batches the packages by the complete task each one is: the package's own text, the
    instruction that goes with every batch, the affected paths it names, and the room reserved
    for the model's answer. A package is never split — a batch that cannot hold a document whole
    says so, and the document stands as a batch of its own. The order is the order given."""
    room = max(1, batch_chars - instruction_chars - reserve_chars)
    batches: list[Batch] = []
    current, held = [], 0

    def close(reason: str):
        nonlocal current, held
        if current:
            batches.append(Batch(members=[p.slug for p in current], packs=list(current),
                                 chars=held + instruction_chars + reserve_chars,
                                 blocks=sum(p.blocks for p in current), reason=reason))
        current, held = [], 0

    for pack in packs:
        alone = pack.chars > room
        if alone:
            close("文档差异超出批次预算，单独成批")  # never truncated, never split
            batches.append(Batch(members=[pack.slug], packs=[pack], chars=pack.chars + instruction_chars
                                 + reserve_chars, blocks=pack.blocks,
                                 reason="超出常规预算，整文档单独成批"))
            continue
        if held and held + pack.chars > room:
            close("预算已满")
        current.append(pack)
        held += pack.chars
    close("尾批")
    return batches


def write_packages(packs: list[Pack], changes_dir: Path) -> dict:
    """Writes each package as `changes/<slug>.diff`, and returns the slugs by their file — the
    pipeline's parts map back to these, whatever the batching sliced."""
    changes_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    for pack in packs:
        path = changes_dir / (pack.slug + ".diff")
        path.write_text(pack.text, encoding="utf-8", newline="\n")
        written[pack.slug] = path
    return written


READ_REACH = 50  # the lines around a cited line a diff task may read


class BeyondWindow(Exception):
    """A read the fence refuses: outside the reach of every difference the task is about. The
    task degrades to the whole document — it never reaches around the fence."""


def windows_of(page: str, slug: str) -> list:
    """The stretches of a page a diff task for `slug` may read: fifty lines above and below every
    line that cites the document — the places its change lands. A page that never cites it has
    no window at all."""
    lines = page.splitlines()
    cited = [index for index, line in enumerate(lines, 1) if slug in _CITED.findall(line)]
    return [(max(1, at - READ_REACH), min(len(lines), at + READ_REACH)) for at in cited]


_CITED = __import__("re").compile(r"\[source:\s*([a-z0-9-]+)", re.I)


class ReadGuard:
    """The fence around a diff task's reads, enforced by the tool layer: only the lines within
    reach of a citation the task is about may be read, on the pages that carry one. Nothing
    walks outside it, and no series of calls pieces a whole page back together — what the fence
    refuses is a degradation, not a retry."""

    def __init__(self, windows: dict):
        self._windows = {path: spans for path, spans in windows.items() if spans}

    def allows(self, path: str, start: int, end: int) -> bool:
        spans = self._windows.get(path)
        if not spans:
            return False
        return any(start >= low and end <= high for low, high in spans)

    def check(self, path: str, start: int, end: int) -> None:
        if not self.allows(path, start, end):
            raise BeyondWindow(f"{path} 的 {start}-{end} 行在差异触达范围之外：降级为全文处理")

    def pages(self) -> list:
        return sorted(self._windows)


def validate_result(answer: dict, batch: Batch, records: dict, *, doc_dir: Path,
                    pages: dict = None) -> dict:
    """Checks a model's answer against what it was given and what it wrote: every document of the
    batch answered, nothing answered that was not given, every write on a page the plan allowed,
    the documents unchanged since they were packaged, every source a document that exists, and no
    old value still standing as a current fact where the answer says it was replaced. The model's
    own word that it is done proves nothing — what passes, passes because it was checked.

    `pages` maps the written pages' paths to their texts as they now stand; what it leaves out,
    the old-value check leaves out too."""
    import hashlib
    problems = []
    by_slug = {item.get("slug"): item for item in (answer.get("documents") or [])}

    members = set(batch.members)
    answered = set(by_slug)
    for slug in sorted(members - answered):
        problems.append(f"{slug} 未作答：输入未覆盖")
    for slug in sorted(answered - members):
        problems.append(f"{slug} 不在本批输入中")

    for slug in sorted(members & answered):
        item = by_slug[slug]
        record = records.get(slug) or {}
        status = item.get("status")
        if status not in ("patched", "needs_full_extract"):
            problems.append(f"{slug} 的状态 {status!r} 不是合法值")
        if status == "patched" and item.get("needs_full_extract"):
            problems.append(f"{slug} 状态为 patched 却又要求全文")
        # the document as it stands is still the document that was packaged
        text = (doc_dir / (slug + ".txt")).read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]
        if record.get("new_hash") and digest != record["new_hash"]:
            problems.append(f"{slug} 的内容在打包后发生了变化：哈希不一致")
        # every write on a page the plan allowed
        allowed = set(record.get("expected_paths") or [])
        for path in item.get("writes") or []:
            if path not in allowed:
                problems.append(f"{slug} 写入了计划外的路径 {path}")
        # every source a document that exists
        known = {p.stem for p in doc_dir.glob("*.txt")}
        for change in item.get("changes") or []:
            if change.get("source") not in known:
                problems.append(f"{slug} 引用了不存在的来源 {change.get('source')!r}")
            # an old value replaced must not still stand as a current fact
            if change.get("action") == "replaced" and change.get("was") and pages:
                said = change["was"]
                for path, page_text in pages.items():
                    if path not in (item.get("writes") or []):
                        continue
                    if said in page_text and f"was {said}" not in page_text:
                        problems.append(f"{slug} 的旧值「{said}」仍列为现行事实")
    return {"ok": not problems, "problems": problems}


__all__ = ["Batch", "BeyondWindow", "Pack", "ReadGuard", "original_of", "package",
           "plan_batches", "validate_result", "windows_of", "write_packages"]
