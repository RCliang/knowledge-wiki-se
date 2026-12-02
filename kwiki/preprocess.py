"""Corpus preparation: convert source files to provenance-stamped text, then pack them into batches.

normalize_any / normalize_docx and batch_documents are ported from upstream utilities.py. Differences:
  * PDFs use the text layer via pypdf instead of a Claude document block (scans / chart-heavy decks
    need a VLM transcription step: TODO, see docs/改造计划.md Phase 3);
  * every output file gets a `[SOURCE: ...]` header if it has none;
  * batches are sized by an estimated token budget (Config.batch_tokens * chars_per_token).
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

SUPPORTED = {".txt", ".md", ".docx", ".pdf", ".xlsx", ".pptx", ".eml", ".csv"}
DATE_IN_NAME = re.compile(r"(20\d{2}|19\d{2})[-_.]?(0[1-9]|1[0-2])(?:[-_.]?(0[1-9]|[12]\d|3[01]))?")
MIN_PDF_CHARS_PER_PAGE = 40  # below this the PDF is probably a scan


def doc_slug(file_name: str) -> str:
    """The schema's document slug: file name without .txt, non-alphanumerics -> one hyphen, lowercase."""
    stem = file_name[:-4] if file_name.lower().endswith(".txt") else file_name
    return re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-") or "doc"


def normalize_docx(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    parts = []
    for para in doc.paragraphs:
        if not para.text.strip():
            continue
        style = para.style.name if para.style is not None else ""
        level = style.removeprefix("Heading ").strip() if style.startswith("Heading") else ""
        prefix = "#" * int(level) + " " if level.isdigit() else ""
        parts.append(prefix + para.text)
    for table in doc.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        if not rows:
            continue
        parts.append("| " + " | ".join(rows[0]) + " |")
        parts.append("|" + "---|" * len(rows[0]))
        for row in rows[1:]:
            parts.append("| " + " | ".join(row) + " |")
    return "\n\n".join(parts)


def normalize_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [(page.extract_text() or "").strip() for page in reader.pages]
    text_chars = sum(len(p) for p in pages)
    if pages and text_chars / len(pages) < MIN_PDF_CHARS_PER_PAGE:
        raise ValueError(
            f"{path.name}: almost no text layer ({text_chars} chars / {len(pages)} pages) - probably a scan; "
            "transcribe it with a VLM first (TODO) or provide a .txt/.md version"
        )
    return "\n\n".join(f"## Page {i}\n{p}" for i, p in enumerate(pages, 1) if p)


def normalize_any(path: str | Path) -> str:
    """One entry point per document type: extend it rather than filter. Anything unknown raises, so
    nothing is skipped silently. Office files are parsed in-process: treat a counterparty's files as
    untrusted input and convert them somewhere a malformed file can do no harm."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md", ".csv"):
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix == ".docx":
        return normalize_docx(path)
    if suffix == ".pdf":
        return normalize_pdf(path)
    if suffix == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
        parts = []
        for ws in wb.worksheets:
            parts.append(f"## Sheet: {ws.title}")
            for row in ws.iter_rows(values_only=True):
                cells = ["" if v is None else str(v) for v in row]
                if any(c.strip() for c in cells):
                    parts.append(" | ".join(cells))
        return "\n".join(parts)
    if suffix == ".pptx":
        from pptx import Presentation  # pip install python-pptx

        prs = Presentation(str(path))
        parts = []
        for i, slide in enumerate(prs.slides, 1):
            parts.append(f"## Slide {i}")
            for shape in slide.shapes:
                if shape.has_text_frame:
                    parts.append(shape.text_frame.text)
        return "\n".join(parts)
    if suffix == ".eml":
        import email
        import email.policy

        msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        hdr = "\n".join(f"{k}: {msg.get(k, '')}" for k in ("From", "To", "Date", "Subject"))
        body = msg.get_body(preferencelist=("plain", "html"))
        return hdr + "\n\n" + (body.get_content() if body else "")
    raise ValueError(f"unhandled document type: {path.name} - add a branch, don't skip it")


def provenance_header(path: Path) -> str:
    m = DATE_IN_NAME.search(path.stem)
    as_of = "-".join(g for g in m.groups() if g) if m else "unknown"
    return f"[SOURCE: {path.name} | type: {path.suffix.lower().lstrip('.')} | as-of: {as_of}]"


def preprocess_dir(raw_dir: Path, docs_dir: Path) -> list[Path]:
    """Convert every supported file under raw_dir into docs_dir/<doc-slug>.txt with a provenance header.
    Raises on the first file it cannot convert (fix or remove it: a silently skipped document would make
    the wiki answer as if it said nothing)."""
    raw_dir, docs_dir = Path(raw_dir), Path(docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)
    written, seen = [], {}
    for f in sorted(p for p in raw_dir.rglob("*") if p.is_file()):
        if f.suffix.lower() not in SUPPORTED:
            raise ValueError(f"unsupported file {f} - convert it or move it out of {raw_dir}")
        slug = doc_slug(f.stem + ".txt")
        if slug in seen:
            raise ValueError(f"{f.name} and {seen[slug].name} map to the same document slug '{slug}'; rename one")
        seen[slug] = f
        text = normalize_any(f).strip()
        if not text.startswith("[SOURCE:"):
            text = provenance_header(f) + "\n\n" + text
        out = docs_dir / f"{slug}.txt"
        out.write_text(text + "\n", encoding="utf-8")
        written.append(out)
    return written


def batch_documents(doc_files: list[Path], batch_chars: int) -> list[list[tuple[str, str]]]:
    """Pack documents into batches of about batch_chars characters: small files share a batch; a larger
    file is split into parts that keep its [SOURCE: ...] header plus "part n of N", one part per batch."""
    batches: list[list[tuple[str, str]]] = []
    current: list[tuple[str, str]] = []
    size = 0
    for f in doc_files:
        f = Path(f)
        text = f.read_text(encoding="utf-8", errors="replace")
        if len(text) > batch_chars:
            first = text.split("\n", 1)[0]
            has_header = first.startswith("[SOURCE:") and first.endswith("]")
            header = first[:-1] if has_header else f"[SOURCE: {f.name}"
            body = text[len(first):] if has_header else text
            pieces = _split_on_paragraphs(body, batch_chars)
            for n, piece in enumerate(pieces, 1):
                name = f"{f.stem}.part{n}.txt"
                batches.append([(name, f"{header} | part {n} of {len(pieces)}]\n\n{piece.strip()}\n")])
            continue
        if size + len(text) > batch_chars and current:
            batches.append(current)
            current, size = [], 0
        current.append((f.name, text))
        size += len(text)
    if current:
        batches.append(current)
    return batches


def _split_on_paragraphs(body: str, limit: int) -> list[str]:
    """Split near `limit` characters, preferring a blank line, then a newline, over a hard cut."""
    pieces, start = [], 0
    while start < len(body):
        end = min(start + limit, len(body))
        if end < len(body):
            cut = body.rfind("\n\n", start + limit // 2, end)
            if cut == -1:
                cut = body.rfind("\n", start + limit // 2, end)
            end = cut if cut != -1 else end
        pieces.append(body[start:end])
        start = end
    return [p for p in pieces if p.strip()]


def materialize_batches(batches: list[list[tuple[str, str]]], batches_dir: Path) -> list[Path]:
    """Write batches to batches_dir/batch-01/... (replacing what was there) and return the directories."""
    batches_dir = Path(batches_dir)
    if batches_dir.exists():
        shutil.rmtree(batches_dir)
    dirs = []
    for i, batch in enumerate(batches, 1):
        d = batches_dir / f"batch-{i:02d}"
        d.mkdir(parents=True)
        for name, text in batch:
            (d / name).write_text(text, encoding="utf-8")
        dirs.append(d)
    return dirs
