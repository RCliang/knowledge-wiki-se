"""Local sandboxed file tools exposed to agents (replaces the Managed Agents toolset + memory store).

Agents see a small virtual tree of *mounts*:

    docs/   read-only source documents (one batch, or the whole corpus)
    wiki/   the knowledge wiki; writable in build stages, read-only for Q&A

A mount may carry an *overlay* directory (copy-on-write): reads fall through overlay -> base,
writes land only in the overlay. Concurrent stages give each batch its own overlay, so peers can
never overwrite each other; kwiki.merge folds the overlays back deterministically afterwards.

Only five tools exist, on purpose (fewer tools -> fewer wrong picks by self-hosted models):
list_dir, read_file, write_file, patch_file, grep_search. There is no delete: merges and renames
leave a one-line "MOVED TO [[slug]]" stub that kwiki.lint.sweep_stubs removes after the run.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .lint import ROOT_FILES, SLUG_RULE, STUB, entity_type_of, frontmatter_of

READ_DEFAULT_LINES = 200
GREP_MAX_MATCHES = 100
FREEFORM_ROOT = {"_index", "escalations", "escalations-lower-priority"}  # no frontmatter required
PROTECTED = {"_schema.md"}  # seeded by the pipeline, never written by agents


class ToolError(Exception):
    """An error reported back to the model as the tool result (never raised past the runner)."""


@dataclass
class Mount:
    name: str
    base: Path
    writable: bool = False
    overlay: Path | None = None
    validate_markdown: bool = False  # enforce frontmatter/slug rules on writes (the wiki)
    allowed_entity_types: frozenset[str] | None = None  # if set, enforce metadata.type under entities/
    allowed_paths: set[str] | None = None
    denied_reads: frozenset[str] = frozenset()  # paths outside the read view: not read, not
    # listed, not searched — the increment's model never sees them

    def __post_init__(self):
        self.base = Path(self.base).resolve()
        self.base.mkdir(parents=True, exist_ok=True)
        if self.overlay is not None:
            self.overlay = Path(self.overlay).resolve()
            self.overlay.mkdir(parents=True, exist_ok=True)


@dataclass
class Sandbox:
    mounts: dict[str, Mount]
    written: set[str] = field(default_factory=set)  # virtual paths created or edited
    read_guard: Any = None  # a diff task's fence: reads beyond its reach are refused by the tool

    # --- construction helpers --------------------------------------------------------------------
    @classmethod
    def of(cls, *mounts: Mount) -> "Sandbox":
        return cls({m.name: m for m in mounts})

    @property
    def read_only(self) -> bool:
        return not any(m.writable for m in self.mounts.values())

    # --- path handling ---------------------------------------------------------------------------
    def _split(self, vpath: str) -> tuple[Mount, PurePosixPath]:
        raw = (vpath or "").strip().replace("\\", "/")
        if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
            raise ToolError(f"use a relative path starting with one of {self._mount_names()}, not '{vpath}'")
        parts = [p for p in PurePosixPath(raw).parts if p not in ("", ".")]
        if not parts:
            raise ToolError(f"path is empty; start with one of {self._mount_names()}")
        if any(p.startswith(".") or ":" in p for p in parts):
            raise ToolError("hidden and parent paths are not allowed")
        mount = self.mounts.get(parts[0])
        if mount is None:
            raise ToolError(f"unknown top-level directory '{parts[0]}'; available: {self._mount_names()}")
        return mount, PurePosixPath(*parts[1:]) if len(parts) > 1 else PurePosixPath()

    def _mount_names(self) -> str:
        return ", ".join(f"{n}/" for n in self.mounts)

    @staticmethod
    def _inside(root: Path, rel: PurePosixPath) -> Path:
        target = (root / rel).resolve()
        if target != root and root not in target.parents:
            raise ToolError("path escapes its directory")
        return target

    def _locate(self, mount: Mount, rel: PurePosixPath) -> str:
        """'dir', 'file', or 'missing' across the base and the overlay — a denied path is
        missing to whoever looks: it is not in the view at all."""
        if rel.as_posix() in mount.denied_reads:
            return "missing"
        kind = "missing"
        roots = [mount.base] + ([mount.overlay] if mount.overlay is not None else [])
        for root in roots:
            target = self._inside(root, rel)
            if target.is_dir():
                return "dir"
            if target.is_file():
                kind = "file"
        return kind

    def _read_target(self, mount: Mount, rel: PurePosixPath) -> Path:
        if mount.overlay is not None:
            over = self._inside(mount.overlay, rel)
            if over.exists():
                return over
        return self._inside(mount.base, rel)

    def _write_target(self, mount: Mount, rel: PurePosixPath) -> Path:
        if not mount.writable:
            raise ToolError(f"{mount.name}/ is read-only")
        if mount.allowed_paths is not None and rel.as_posix() not in mount.allowed_paths:
            raise ToolError("file is outside the scope of this update")
        if not str(rel) or str(rel) == ".":
            raise ToolError("give a file path, not a directory")
        root = mount.overlay if mount.overlay is not None else mount.base
        return self._inside(root, rel)

    def _iter_files(self, mount: Mount, rel: PurePosixPath):
        """Yield (relative posix path, real path) for every file under rel, overlay shadowing base."""
        seen: dict[str, Path] = {}
        roots = [mount.base] + ([mount.overlay] if mount.overlay is not None else [])
        for root in roots:  # later roots (the overlay) win
            start = self._inside(root, rel)
            if start.is_file():
                seen[str(rel)] = start
                continue
            if not start.is_dir():
                continue
            for p in start.rglob("*"):
                if (p.is_file() and p.resolve().is_relative_to(root)
                        and not any(s.startswith(".") for s in p.relative_to(root).parts)
                        and not p.name.endswith(".lock")):
                    seen[p.relative_to(root).as_posix()] = p
        yield from sorted(seen.items())

    # --- the five tools --------------------------------------------------------------------------
    def list_dir(self, path: str = ".") -> str:
        if (path or ".").strip() in (".", "", "/"):
            return "\n".join(
                f"{n}/  ({'read-write' if m.writable else 'read-only'})" for n, m in self.mounts.items()
            )
        mount, rel = self._split(path)
        entries: dict[str, str] = {}
        roots = [mount.base] + ([mount.overlay] if mount.overlay is not None else [])
        found_dir = False
        for root in roots:
            d = self._inside(root, rel)
            if not d.is_dir():
                continue
            found_dir = True
            for child in d.iterdir():
                if child.name.startswith(".") or child.name.endswith(".lock"):
                    continue
                if (rel / child.name).as_posix() in mount.denied_reads:
                    continue  # a denied file is not in the view: it is not listed
                if child.is_dir():
                    entries[child.name + "/"] = "dir"
                else:
                    entries[child.name] = f"{child.stat().st_size} bytes"
        if not found_dir:
            kind = self._locate(mount, rel)
            if kind == "file":
                return f"{path} is a file, not a directory. Use read_file on it, and do not list_dir this path again."
            return _missing_path_message(path)
        if not entries:
            return f"{path} is empty"
        return "\n".join(f"{name}  {info}" for name, info in sorted(entries.items()))

    def read_file(self, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        mount, rel = self._split(path)
        if self.read_guard is not None:
            end = end_line if end_line else start_line + READ_DEFAULT_LINES - 1
            self.read_guard.check(rel.as_posix(), int(start_line or 1), int(end))
        if rel.as_posix() in mount.denied_reads:
            raise ToolError(f"{path} is outside this task's view; the index is not the model's to read")
        target = self._read_target(mount, rel)
        if not target.is_file():
            raise ToolError(f"no such file: {path} (use list_dir or grep_search to find it)")
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        start = max(1, int(start_line or 1))
        end = int(end_line) if end_line else start + READ_DEFAULT_LINES - 1
        end = min(end, total)
        if total == 0:
            return f"[{path}: empty file]"
        if start > total:
            raise ToolError(f"{path} has only {total} lines")
        body = "\n".join(f"{i:>5}| {lines[i - 1]}" for i in range(start, end + 1))
        more = f" — {total - end} more lines, continue with start_line={end + 1}" if end < total else ""
        return f"[{path}: lines {start}-{end} of {total}{more}]\n{body}"

    def write_file(self, path: str, content: str) -> str:
        mount, rel = self._split(path)
        if rel.name in PROTECTED:
            raise ToolError(f"{path} is maintained by the pipeline; never edit it")
        content = _normalize_newlines(content)
        note = ""
        if mount.validate_markdown:
            rel, content, note = _normalize_wiki_write(rel, content)
            _validate_wiki_file(rel, content, allowed_entity_types=mount.allowed_entity_types)
        target = self._write_target(mount, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        existed = self._read_target(mount, rel).exists()
        target.write_text(content, encoding="utf-8")
        shown = f"{mount.name}/{rel.as_posix()}"
        self.written.add(shown)
        return f"{'overwrote' if existed else 'created'} {shown} ({len(content.encode())} bytes){note}"

    def patch_file(self, path: str, old_str: str, new_str: str) -> str:
        mount, rel = self._split(path)
        if rel.name in PROTECTED:
            raise ToolError(f"{path} is maintained by the pipeline; never edit it")
        source = self._read_target(mount, rel)
        if not source.is_file():
            raise ToolError(f"no such file: {path}; create it with write_file")
        text = source.read_text(encoding="utf-8", errors="replace")
        old_str, new_str = _normalize_newlines(old_str), _normalize_newlines(new_str)
        if not old_str:
            raise ToolError("old_str is empty; to append, pass the file's last line(s) as old_str")
        count = text.count(old_str)
        if count == 0:
            raise ToolError("old_str not found; read_file the exact lines first (whitespace matters)")
        if count > 1:
            raise ToolError(f"old_str occurs {count} times; include more surrounding text to make it unique")
        updated = text.replace(old_str, new_str, 1)
        return self.write_file(path, updated).replace("overwrote", "patched", 1)

    def grep_search(self, query: str, path: str = ".") -> str:
        if not query:
            raise ToolError("query is empty")
        scoped = (path or ".").strip() not in (".", "", "/")
        if scoped:
            mount, rel = self._split(path)
            if rel.as_posix() in mount.denied_reads:
                raise ToolError(f"{path} is outside this task's view; the index is not the model's to search")
            if self._locate(mount, rel) == "missing":
                return _missing_path_message(path)
            targets = [(mount, rel)]
        else:
            targets = [(m, PurePosixPath()) for m in self.mounts.values()]
        needle = query.lower()
        hits: list[str] = []
        for mount, rel in targets:
            for relpath, real in self._iter_files(mount, rel):
                if relpath in mount.denied_reads:
                    continue  # a denied file is not in the view: no match of it is said
                try:
                    lines = real.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    continue
                for i, line in enumerate(lines, 1):
                    if needle in line.lower():
                        hits.append(f"{mount.name}/{relpath}:{i}: {line.strip()[:240]}")
                        if len(hits) >= GREP_MAX_MATCHES:
                            return "\n".join(hits) + f"\n[stopped at {GREP_MAX_MATCHES} matches; narrow the query or path]"
        return "\n".join(hits) if hits else f"no matches for '{query}'"

    # --- OpenAI tool schemas + dispatch ----------------------------------------------------------
    def tool_specs(self) -> list[dict]:
        specs = [_spec("list_dir", LIST_DIR_DOC, {"path": _str("directory, e.g. 'wiki/entities' or '.'")}, []),
                 _spec("read_file", READ_DOC, {
                     "path": _str("file path, e.g. 'wiki/_index.md'"),
                     "start_line": {"type": "integer", "description": "first line (1-based), default 1"},
                     "end_line": {"type": "integer", "description": f"last line, default start_line+{READ_DEFAULT_LINES - 1}"},
                 }, ["path"]),
                 _spec("grep_search", GREP_DOC, {
                     "query": _str("case-insensitive literal text, e.g. a name or '[[some-slug]]'"),
                     "path": _str("directory or file to search, default '.' (everything)"),
                 }, ["query"])]
        if not self.read_only:
            specs[2:2] = [
                _spec("write_file", WRITE_DOC, {"path": _str("file path under wiki/"), "content": _str("full file content")},
                      ["path", "content"]),
                _spec("patch_file", PATCH_DOC, {
                    "path": _str("file path under wiki/"),
                    "old_str": _str("exact existing text, unique in the file"),
                    "new_str": _str("replacement text"),
                }, ["path", "old_str", "new_str"]),
            ]
        return specs

    def dispatch(self, name: str, args: dict) -> str:
        fn = {
            "list_dir": self.list_dir,
            "read_file": self.read_file,
            "grep_search": self.grep_search,
            **({} if self.read_only else {"write_file": self.write_file, "patch_file": self.patch_file}),
        }.get(name)
        if fn is None:
            raise ToolError(f"unknown tool '{name}'")
        try:
            return fn(**args)
        except TypeError as exc:  # wrong / missing argument names
            raise ToolError(f"bad arguments for {name}: {exc}") from None


# --- validation ------------------------------------------------------------------------------------


def _validate_wiki_file(
    rel: PurePosixPath,
    content: str,
    allowed_entity_types: frozenset[str] | None = None,
) -> None:
    """Reject a wiki write that breaks the layout rules, with a message the model can act on."""
    if rel.suffix != ".md":
        raise ToolError("wiki files must be Markdown (.md)")
    stem = rel.stem
    if STUB.match(content):
        return  # "MOVED TO [[slug]]" stubs are legal (organizer merges/renames)
    if stem not in ROOT_FILES and not SLUG_RULE.match(stem):
        raise ToolError(
            f"bad file name '{rel.name}': slugs are lowercase ASCII letters, digits and single hyphens "
            "(pinyin or English for Chinese names), e.g. 'order-service.md'. "
            "Do not retry this filename; choose one such slug and write it once."
        )
    if stem in FREEFORM_ROOT:
        return
    if not content.startswith("---\n"):
        raise ToolError("file must start with a YAML frontmatter block: '---\\nname: <slug>\\ndescription: ...\\n---'")
    if content.find("\n---", 4) == -1:
        raise ToolError("frontmatter block is not closed with a '---' line")
    fm = frontmatter_of(content)
    missing = [k for k in ("name", "description") if not fm.get(k, "").strip("\"' ")]
    if missing:
        raise ToolError(f"frontmatter is missing: {', '.join(missing)}")
    if stem != "SKILL" and fm["name"].strip("\"' ") != stem:
        raise ToolError(f"frontmatter name '{fm['name']}' must equal the file name stem '{stem}'")
    if allowed_entity_types and rel.parts and rel.parts[0] == "entities":
        etype = entity_type_of(content)
        if not etype or etype not in allowed_entity_types:
            allowed = " | ".join(sorted(allowed_entity_types))
            raise ToolError(
                f"invalid or missing metadata.type '{etype}' for entities/{rel.name}; "
                f"must be one of: {allowed}"
            )


def _normalize_newlines(text: str) -> str:
    return (text or "").replace("\r\n", "\n")


_ASCII_SLUG_SOURCE = re.compile(r"[A-Za-z0-9._ -]+")


def _canonicalize_stem(stem: str) -> str | None:
    """Fold case, dots, underscores and spaces into a legal slug. None when the name is not ASCII noise."""
    if not stem or not _ASCII_SLUG_SOURCE.fullmatch(stem):
        return None
    slug = re.sub(r"[._\s]+", "-", stem.lower())
    slug = re.sub(r"-+", "-", slug).strip("-")
    if not slug or slug == stem or not SLUG_RULE.match(slug):
        return None
    return slug


def _normalize_wiki_write(rel: PurePosixPath, content: str) -> tuple[PurePosixPath, str, str]:
    """Rewrite mechanically illegal slugs (qwen3.5.md, Foo_Bar.md) so the write succeeds on the first try."""
    if rel.suffix != ".md" or rel.stem in ROOT_FILES or rel.stem in FREEFORM_ROOT:
        return rel, content, ""
    new_stem = _canonicalize_stem(rel.stem)
    if new_stem is None:
        return rel, content, ""
    content = _rename_frontmatter_name(content, rel.stem, new_stem)
    rel = rel.with_name(new_stem + rel.suffix)
    note = f" (normalized to {rel.as_posix()}; keep using this path, do not write the old name again)"
    return rel, content, note


def _rename_frontmatter_name(content: str, old: str, new: str) -> str:
    """Point frontmatter name at the normalized stem when it was just the old file name in another spelling."""
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return content
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            break
        if not line.startswith("name:"):
            continue
        value = line.partition(":")[2].strip().strip("'\"")
        canon = value if SLUG_RULE.match(value) else _canonicalize_stem(value)
        if value == old or value == new or canon == new:
            lines[i] = f"name: {new}"
        break
    trailing = "\n" if content.endswith("\n") else ""
    return "\n".join(lines) + trailing


def _missing_path_message(path: str) -> str:
    return (
        f"{path} does not exist. Treat it as empty and do not list or search this path again. "
        "Source files sit directly in docs/ — there is no docs/<batch>/ subdirectory. "
        "wiki/entities, wiki/relations, wiki/metrics and wiki/open_questions appear after the first write_file."
    )


# --- schema helpers --------------------------------------------------------------------------------

LIST_DIR_DOC = (
    "List a directory: sub-directories end with '/', files show their size. '.' lists the top level. "
    "A missing directory is empty — do not list it again. Source files are directly under docs/, "
    "never docs/<batch>/; wiki/entities and the other wiki subdirectories appear after the first write_file."
)
READ_DOC = (
    f"Read a text file with line numbers, {READ_DEFAULT_LINES} lines at a time. "
    "For long files, continue with start_line as the result tells you; read the top of a file first."
)
WRITE_DOC = (
    "Create or overwrite a whole Markdown file in wiki/. Wiki pages must start with frontmatter "
    "(name = file stem, description). Prefer patch_file for changes to an existing file."
)
PATCH_DOC = "Replace one exact, unique occurrence of old_str with new_str in an existing file (targeted edit)."
GREP_DOC = "Find lines containing text (case-insensitive) across files; returns path:line: text."


def _str(desc: str) -> dict:
    return {"type": "string", "description": desc}


def _spec(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


def args_key(name: str, args: dict) -> str:
    """Stable key for repeat-call detection."""
    if name == "patch_file":
        # An edit and its exact undo form one cycle. Keep the original arguments for execution.
        old, new = args.get("old_str"), args.get("new_str")
        if isinstance(old, str) and isinstance(new, str) and old > new:
            args = {**args, "old_str": new, "new_str": old}
    return name + json.dumps(args, sort_keys=True, ensure_ascii=False)
