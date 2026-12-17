"""The plan between knowing what changed and doing something about it: which modified documents
may be applied from their difference alone, which must be read whole, and why.

The admission is the plan's four checks, in order — a baseline to stand on, a size of change the
difference can speak for, a structure the difference has not moved, and a meaning that can be
located — and every refusal names its reason, so a report can say why a document went whole. The
outside world still hears `added / modified / deleted` as it always did; the split into small and
full is the pipeline's own business.

Nothing here reads a model or guesses a meaning: the checks are on the text as it stands, and
what they cannot decide, they refuse — a document whose impact cannot be located goes whole, not
half-guessed.
"""
from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path

DIFF_CONTEXT = 5  # the lines of context a difference carries around each of its blocks
CITATION = re.compile(r"\[source:\s*([a-z0-9-]+)\s*(?:\|[^\]]*)?\]", re.I)
HEADING = re.compile(r"^#{1,6}\s")
TABLE = re.compile(r"^\s*\|.*\|\s*$")
CODE = re.compile(r"^```")

#: The words a change of meaning turns on: the plan names them for verification, never skips them.
SEMANTIC = {
    "权限": ("权限", "鉴权", "allowed", "denied", "可写", "只读", "授权"),
    "否定": ("不得", "禁止", "不再", "取消", "移除", "无需", "不", "未"),
    "契约": ("契约", "必传", "返回", "接口", "字段", "错误码", "幂等"),
    "单位": ("ms", "毫秒", "秒", "分钟", "小时", "天", "%", "GB", "MB", "QPS"),
    "依赖": ("依赖", "调用", "上游", "下游", "强一致", "最终一致"),
    "裁决": ("裁决", "已确认", "复核", "CONFLICT:"),
}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _changed_lines(old: str, new: str) -> tuple[list[str], list[str], list[str]]:
    """The lines a difference carries — added, removed, and the context around them — with the
    difference's own headers left out: what is counted is content, never the file's plumbing."""
    added, removed, context = [], [], []
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), n=DIFF_CONTEXT,
                                     lineterm=""):
        if line.startswith(("+++", "---", "@@")):
            continue  # the difference's own header, not content
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
        else:
            context.append(line[1:] if line.startswith(" ") else line)
    return added, removed, context


def _content_of(lines: list[str]) -> str:
    """The characters a line's change is worth: its words without the blank ends — trailing
    whitespace is not a change of content, and a difference that is only blank ends is only a
    format's touch, counted as nothing."""
    return "\n".join(line.rstrip() for line in lines)


def _equivalent_format(added: list[str], removed: list[str]) -> bool:
    """Whether the whole difference is a format's touch: every changed line says the same words
    after its blank ends are taken off — a proven-equivalent change, skipped as the plan allows.
    Nothing broader: whole-document whitespace folding is refused, not assumed."""
    if len(added) != len(removed):
        return False
    return all(a.rstrip() == r.rstrip() for a, r in zip(added, removed))


def _reindented(added: list[str], removed: list[str]) -> bool:
    """Whether a changed line kept its words but moved its leading blank: an indent change — the
    shape a code block or a list turns on, beyond a line difference to speak for."""
    for removed_line in removed:
        for added_line in added:
            same_words = added_line.strip() == removed_line.strip()
            blanks_moved = added_line.rstrip() != removed_line.rstrip()
            if same_words and blanks_moved:  # leading blank moved: trailing was already equal
                return True
    return False


def _structure_moved(added: list[str], removed: list[str]) -> str:
    """Whether the difference has moved the document's shape: a heading added or taken away, a
    table's columns changed, code re-indented — the shapes a patch cannot be trusted to speak
    for, named for the report."""
    if any(HEADING.match(line) for line in added + removed):
        return "标题层级变化"

    def columns(lines: list[str]) -> list:
        return [line.count("|") for line in lines if TABLE.match(line)]

    if columns(added) and columns(removed) and sorted(columns(added)) != sorted(columns(removed)):
        return "表格结构变化"

    fences = [index for index, line in enumerate(removed + added) if CODE.match(line.strip())]
    if fences:  # code fences themselves moved — their shape is beyond a line difference to judge
        return "代码块变化"
    if _reindented(added, removed):
        return "缩进变化"
    return ""


def _meanings(added: list[str], removed: list[str]) -> list:
    """The categories of meaning the changed lines turn on — the plan's words for what a change
    of permissions, a negation, a contract, a unit, a dependency or a settled conflict is: named
    for verification, never skipped."""
    said = "\n".join(added + removed)
    return [name for name, words in SEMANTIC.items() if any(word in said for word in words)]


def _expected_paths(slug: str, wiki: Path) -> list:
    """The pages the document's change is expected to touch: the entities that cite it, and the
    supporting pages under its own name — read before written, written as the change lands."""
    cited = []
    for path in sorted(wiki.rglob("*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if slug in CITATION.findall(text) or slug in {m for m in CITATION.findall(text)}:
            cited.append(path.relative_to(wiki).as_posix())
    return cited


def plan_changes(cfg, changes: dict, previous: Path | None) -> dict:
    """The plan for one incremental run: `added` and `deleted` pass through as they are, and each
    `modified` document is judged — small, to be applied from its difference; or full, to be read
    whole, with the reason it was refused. The outside report keeps `modified` as the union; the
    pipeline takes the split. A baseline that is missing sends everything whole, as it always has."""
    planned = {"added": list(changes["added"]), "deleted": list(changes["deleted"]),
               "modified": list(changes["modified"]), "small": [], "full": []}
    for slug in changes["modified"]:
        old_text = (previous / (slug + ".txt")).read_text(encoding="utf-8") if previous else ""
        new_text = (cfg.docs_dir / (slug + ".txt")).read_text(encoding="utf-8")
        record = {"slug": slug, "new_hash": _digest(new_text), "old_hash": _digest(old_text),
                  "expected_paths": _expected_paths(slug, cfg.wiki_dir), "reason": "",
                  "diff_chars": 0, "ratio": 0.0, "verify": []}
        refusal = ""

        if previous is None:
            refusal = "基线快照缺失"
        if not refusal:
            added, removed, _ = _changed_lines(old_text, new_text)
            moved_chars = len(_content_of(added)) + len(_content_of(removed))
            record["diff_chars"] = moved_chars
            record["ratio"] = moved_chars / max(1, len(new_text))
            if _equivalent_format(added, removed):
                moved_chars = 0  # a proven-equivalent format change: no content moved at all
                record["diff_chars"] = 0
                record["ratio"] = 0.0
            if len(new_text) < cfg.diff_only_min_doc_chars:
                refusal = f"文档不足 {cfg.diff_only_min_doc_chars} 字符"
            elif moved_chars > cfg.diff_only_max_chars:
                refusal = f"差异内容 {moved_chars} 超过 {cfg.diff_only_max_chars} 字符"
            elif record["ratio"] > cfg.diff_only_max_ratio:
                refusal = f"差异占比 {record['ratio']:.0%} 超过 {cfg.diff_only_max_ratio:.0%}"
            if not refusal:
                structural = _structure_moved(added, removed)
                if structural:
                    refusal = f"结构变化：{structural}"
            if not refusal:
                record["verify"] = _meanings(added, removed)
                if CITATION.search("\n".join(added + removed)) and not CITATION.findall(old_text):
                    refusal = "新增出处无法定位旧事实"  # cannot say what the old fact was: whole

        record["track"] = "full" if refusal else "small"
        record["reason"] = refusal
        planned["full" if refusal else "small"].append(record)
    return planned


__all__ = ["plan_changes"]
