"""Compute changes against the corpus of the published commit, then run only changed batches."""
import difflib
import re
from pathlib import Path

from . import preprocess, prompts
from .pipeline import Pipeline
from .storage import read_json, write_json
from .tools import Mount
from .worktree import git

CITATION = re.compile(r"\[source:\s*([a-z0-9-]+)\s*(?=[|\]])", re.I)
SINGLE_WRITER = ("relations", "metrics", "open_questions")


def doc_changes(current, previous):
    def docs(directory):
        return {p.stem: p for p in directory.glob("*.txt")} if directory else {}

    now, old = docs(current), docs(previous)
    modified = []
    for slug in sorted(now.keys() & old.keys()):
        a, b = (group[slug].read_text(encoding="utf-8") for group in (now, old))
        if a != b:
            # Revision-only Feishu edits don't change facts or require model work.
            def comparable(text):
                head, _, body = text.partition("\n")
                if " | provider: feishu |" in head:
                    return head.partition(" | provider:")[0], body
                return text
            if comparable(a) != comparable(b):
                modified.append(slug)
    return {"added": sorted(now.keys() - old.keys()), "modified": modified, "deleted": sorted(old.keys() - now.keys())}


class IncrementalPipeline(Pipeline):
    _organize_without_batches = True

    def __init__(self, *args, previous: Path | None, changes: dict, global_organize=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.previous = previous
        self.changes = changes
        self.global_organize = global_organize

    def _prepare_batches(self):
        cfg = self.cfg
        affected = set()
        removed = set(self.changes["deleted"])
        replaced = set(self.changes["modified"]) | removed
        def original(slug):
            return re.sub(r"-part\d+$", "", slug) if slug not in replaced else slug

        for folder in SINGLE_WRITER:
            for path in (cfg.wiki_dir / folder).glob("*.md"):
                if original(path.stem) in replaced:
                    affected.add(path.relative_to(cfg.wiki_dir).as_posix())
                    path.unlink()

        for path in (cfg.wiki_dir / "entities").glob("*.md"):
            text = path.read_text(encoding="utf-8")
            if not any(original(s) in replaced for s in CITATION.findall(text)):
                continue
            affected.add(path.relative_to(cfg.wiki_dir).as_posix())
            if not removed:
                continue
            kept = []
            for line in text.splitlines(keepends=True):
                sources = set(map(original, CITATION.findall(line)))
                if sources and sources <= removed:
                    continue
                kept.append(re.sub(r"\[source:\s*([a-z0-9-]+)\s*(?:\|[^\]]*)?\]",
                                   lambda m: "" if original(m[1]) in removed else m[0], line, flags=re.I))
            content = "".join(kept)
            if not CITATION.search(content):
                path.unlink()
            else:
                path.write_text(content, encoding="utf-8")
        write_json(cfg.workspace / "affected.json", sorted(affected))
        batch_docs = []
        for slug in self.changes["added"] + self.changes["modified"]:
            batch_docs.append(cfg.docs_dir / (slug + ".txt"))
        for slug in self.changes["modified"]:
            old = (self.previous / (slug + ".txt")).read_text(encoding="utf-8").splitlines()
            new = (cfg.docs_dir / (slug + ".txt")).read_text(encoding="utf-8").splitlines()
            diff = difflib.unified_diff(old, new, fromfile=slug+" (old)", tofile=slug+" (new)", lineterm="")
            directory = cfg.workspace / "changes"
            directory.mkdir(exist_ok=True)
            (directory / (slug + ".diff")).write_text("\n".join(diff), encoding="utf-8")
        batches = preprocess.batch_documents(batch_docs, cfg.batch_chars)
        return preprocess.materialize_batches(batches, cfg.batches_dir)

    def task_instructions(self, stage, task, sandbox):
        if stage in ("extract", "analyze"):
            instruction = prompts.load("incremental_update", self.prompts_dir)
            affected = read_json(self.cfg.workspace / "affected.json", [])
            diffs = []
            for part in sandbox.mounts["docs"].base.glob("*.txt"):
                slug = re.sub(r"\.part\d+$", "", part.stem)
                if slug in self.changes["modified"]:
                    directory = self.cfg.workspace / "changes"
                    sandbox.mounts["changes"] = Mount("changes", directory)
                    excerpt = (directory / (slug + ".diff")).read_text(encoding="utf-8")[:4000]
                    diffs.append(f"完整差异位于 changes/{slug}.diff。\n{excerpt}")
            return "\n".join([task, instruction, "需复核旧引用的页面：" + ", ".join(affected), *diffs])
        if stage == "organize" and self.global_organize:
            return task
        changed = set(read_json(self.cfg.workspace / "affected.json", []))
        for args in (("diff", "--name-only", "HEAD"), ("ls-files", "--others", "--exclude-standard")):
            changed.update(git(self.cfg.wiki_dir, *args).splitlines())
        if stage == "organize":
            changed.update(["escalations.md"])
        # the index is the generator's, not the model's: outside the write scope, and outside
        # the read view entirely — not read, not listed, not searched, whatever the prompt says
        changed.discard("_index.md")
        sandbox.mounts["wiki"].allowed_paths = changed
        sandbox.mounts["wiki"].denied_reads = frozenset({"_index.md"})
        return ("仅核对以下变动涉及的页面，更新现行事实及相关索引。\n" +
                prompts.load("prune_deleted", self.prompts_dir) + "\n归档文档：" + ", ".join(self.changes["deleted"])
                + "\n允许编辑的路径：\n" + "\n".join(sorted(changed)))
