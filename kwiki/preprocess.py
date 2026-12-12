"""Corpus preparation: convert source files to provenance-stamped text, then pack them into batches.

normalize_docx and batch_documents are ported from upstream utilities.py. Differences:
  * convert() returns a Document, which also reports what the conversion could not read;
  * PDFs use the text layer via pypdf; a page without one is a picture, rendered and transcribed;
  * pictures in PDF, Word and PowerPoint files go to the vision model and are replaced by its text;
  * every output file gets a `[SOURCE: ...]` header if it has none;
  * batches are sized by an estimated token budget (Config.batch_tokens * chars_per_token).
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import shutil
import unicodedata
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("kwiki.preprocess")

SUPPORTED = {".txt", ".md", ".docx", ".pdf", ".xlsx", ".pptx", ".eml", ".csv"}
DATE_IN_NAME = re.compile(r"(20\d{2}|19\d{2})[-_.]?(0[1-9]|1[0-2])(?:[-_.]?(0[1-9]|[12]\d|3[01]))?")
MIN_PDF_CHARS_PER_PAGE = 40  # below this a PDF page is probably a scan or a diagram
MIN_PICTURE_SIDE = 64  # pixels; smaller pictures are icons and bullets
MIN_INLINE_SIDE = 120  # on a page that has text, a picture smaller than this is decoration
MIN_INLINE_LONG_SIDE = 200
MIN_PICTURE_BYTES = 2_000  # for pictures Pillow cannot measure
PICTURE_TALLY = re.compile(r"pictures: (\d+) transcribed, (\d+) skipped\]")


@dataclass
class Document:
    text: str
    pictures: int = 0  # pictures the document carries
    transcribed: int = 0  # of them, the ones the vision model described

    @property
    def skipped(self) -> int:
        return self.pictures - self.transcribed


class Pictures:
    """The pictures of one document, in reading order. add() puts a marker in the text where a picture
    sits; resolve() has the vision model describe them and swaps each marker for the description, or for a
    note saying the picture was not read."""

    MARKER = re.compile("\ue000picture-(\\d+)\ue001")

    def __init__(self, vision):
        self.vision = vision
        self.blobs: list[bytes | None] = []  # None: a picture that cannot be sent anywhere
        self.seen: set[bytes] = set()
        self.descriptions: list[str | None] = []

    def add(self, data: bytes | None, inline: bool = False) -> str:
        """A marker standing for the picture; an empty string for one that carries no information (too
        small, or the same picture again). None registers a picture nothing can read, so it is counted."""
        if data is None:
            self.blobs.append(None)
            return self._mark(len(self.blobs) - 1)
        digest = hashlib.sha1(data).digest()
        if digest in self.seen:
            return ""
        self.seen.add(digest)
        if _decoration(data, inline):
            return ""
        self.blobs.append(data)
        return self._mark(len(self.blobs) - 1)

    def _mark(self, index: int) -> str:
        return f"\ue000picture-{index}\ue001"

    def resolve(self, text: str) -> str:
        """The text with every marker replaced. Call once, after the last add()."""
        if self.blobs and not self.descriptions:
            sendable = [blob for blob in self.blobs if blob is not None]
            texts = iter(self.vision.transcribe(sendable) if sendable and self.vision else [None] * len(sendable))
            self.descriptions = [next(texts) if blob is not None else None for blob in self.blobs]

        def swap(match):
            description = self.descriptions[int(match[1])]
            return f"[图片转写]\n{description}\n[/图片转写]" if description else "[图片未转写]"
        return self.MARKER.sub(swap, text)

    def document(self, text: str) -> Document:
        """The finished text, with every marker replaced, and what the pictures came to."""
        return Document(self.resolve(text), len(self.blobs), sum(1 for text in self.descriptions if text))


def _decoration(data: bytes, inline: bool) -> bool:
    """True for icons, bullets and letterheads. A page that has text gets a stricter test than a page that
    is itself a picture."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            short, long = sorted(image.size)
    except Exception:  # not something Pillow can open: judge by weight
        return len(data) < MIN_PICTURE_BYTES
    if short < MIN_PICTURE_SIDE:
        return True
    return inline and (short < MIN_INLINE_SIDE or long < MIN_INLINE_LONG_SIDE)


# --- conversion ------------------------------------------------------------------------------------


def convert(path, vision=None) -> Document:
    """One source file as a Document: its text, with every picture replaced by the vision model's
    description of it, and a count of the pictures that could not be read. extend this rather than
    filter: anything unknown raises, so nothing is skipped silently."""
    path, pictures, suffix = Path(path), Pictures(vision), Path(path).suffix.lower()
    if suffix in (".txt", ".md", ".csv"):
        return Document(path.read_text(encoding="utf-8", errors="replace"))
    if suffix == ".docx":
        return pictures.document(_docx(path, pictures))
    if suffix == ".pdf":
        pages = _pdf(path, pictures)
        # A transcribed scan has text, so whether the PDF is readable is decided after the pictures came back.
        chars = sum(len(pictures.MARKER.sub("", page).strip()) for page in pages)
        pages = [pictures.resolve(page) for page in pages]
        if pages and not any(pictures.descriptions) and chars / len(pages) < MIN_PDF_CHARS_PER_PAGE:
            raise ValueError(
                f"{path.name}: almost no text layer ({chars} chars / {len(pages)} pages)"
                " - probably a scan; point models.vision at a multimodal model, or provide a .txt/.md version")
        return pictures.document("\n\n".join(f"## Page {i}\n{page}" for i, page in enumerate(pages, 1) if page))
    if suffix == ".xlsx":
        return Document(_xlsx(path))
    if suffix == ".pptx":
        return pictures.document(_pptx(path, pictures))
    if suffix == ".eml":
        return Document(_eml(path))
    raise ValueError(f"unhandled document type: {path.name} - add a branch, don't skip it")


def normalize_any(path, vision=None) -> str:
    """convert() for callers that only want the text."""
    return convert(path, vision).text


def _pdf(path: Path, pictures: Pictures) -> list[str]:
    from pypdf import PdfReader

    pages, renderer = [], False  # False: rendering not attempted yet; None: it is unavailable
    try:
        for number, page in enumerate(PdfReader(str(path)).pages, 1):
            text = (page.extract_text() or "").strip()
            inline = len(text) >= MIN_PDF_CHARS_PER_PAGE
            blocks = [text] if text else []
            markers = [pictures.add(data, inline=inline) for data in _embedded(page)]
            blocks += [marker for marker in markers if marker]
            if not inline and not any(markers):
                # No text and no picture that could be taken out: the page itself is the picture.
                if renderer is False:
                    renderer = _page_renderer(path)
                blocks.append(pictures.add(renderer.page(number) if renderer else None))
            pages.append("\n".join(block for block in blocks if block).rstrip())
    finally:
        if renderer:
            renderer.close()
    return pages


def _embedded(page) -> list[bytes]:
    """The pictures a PDF page carries, in page order."""
    try:
        return [image.data for image in page.images]
    except Exception:  # pypdf gives up on some encodings; the page's text still stands
        return []


class _PageRenderer:
    """A PDF kept open to render its pages to JPEG."""

    def __init__(self, path: Path):
        import pypdfium2 as pdfium

        self.document = pdfium.PdfDocument(str(path))

    def page(self, number: int) -> bytes | None:
        page = self.document[number - 1]
        try:
            buffer = io.BytesIO()
            page.render(scale=2).to_pil().save(buffer, format="JPEG", quality=85)
            return buffer.getvalue()
        except Exception:
            return None
        finally:
            page.close()

    def close(self) -> None:
        self.document.close()


def _page_renderer(path: Path) -> _PageRenderer | None:
    """None where pypdfium2 is not installed or cannot open the file; such pages are then counted as
    pictures nobody read."""
    try:
        return _PageRenderer(path)
    except Exception as exc:
        log.warning("%s: pages cannot be rendered (%s: %s)", path.name, type(exc).__name__, exc)
        return None


def _docx_picture(doc, rid: str) -> bytes | None:
    try:
        return doc.part.related_parts[rid].blob
    except KeyError:  # a link to something that is not stored with the document
        return None


def _docx(path: Path, pictures: Pictures) -> str:
    """Office files are parsed in-process: treat a counterparty's file as untrusted input and convert it
    somewhere a malformed file can do no harm."""
    from docx import Document as WordDocument
    from docx.oxml.ns import qn

    doc = WordDocument(str(path))
    parts = []
    for para in doc.paragraphs:
        style = para.style.name if para.style is not None else ""
        level = style.removeprefix("Heading ").strip() if style.startswith("Heading") else ""
        heading = "#" * int(level) + " " if level.isdigit() else ""
        blocks = [heading + para.text] if para.text.strip() else []
        blocks += [pictures.add(_docx_picture(doc, rid), inline=True) for rid in para._p.xpath(".//a:blip/@r:embed")]
        # A text box is stored twice (once per Word generation), hence the de-duplication.
        boxes = dict.fromkeys("".join(t.text or "" for t in box.iter(qn("w:t")))
                              for box in para._p.xpath(".//w:txbxContent"))
        blocks += [f"[文本框] {box}" for box in boxes if box.strip()]
        if any(block.strip() for block in blocks):  # a paragraph and its pictures stay together
            parts.append("\n".join(block for block in blocks if block.strip()))
    for table in doc.tables:
        rows = [[cell.text for cell in row.cells] for row in table.rows]
        parts.append(_table(rows))
        parts += [pictures.add(_docx_picture(doc, rid), inline=True) for rid in table._tbl.xpath(".//a:blip/@r:embed")]
    return "\n\n".join(part for part in parts if part.strip())


def _pptx(path: Path, pictures: Pictures) -> str:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    slides = []
    for number, slide in enumerate(Presentation(str(path)).slides, 1):
        blocks = []
        for shape in _shapes(slide.shapes, MSO_SHAPE_TYPE):
            if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                blocks.append(pictures.add(shape.image.blob))
            elif getattr(shape, "has_table", False) and shape.has_table:
                blocks.append(_table([[cell.text for cell in row.cells] for row in shape.table.rows]))
            elif getattr(shape, "has_chart", False) and shape.has_chart:
                blocks.append(_chart(shape.chart))
            if shape.has_text_frame and shape.text_frame.text.strip():
                blocks.append(shape.text_frame.text.strip())
        if _notes(slide):
            blocks.append("演讲者备注：\n" + _notes(slide))
        slides.append(f"## Slide {number}\n" + "\n".join(block for block in blocks if block.strip()))
    return "\n\n".join(slides)


def _shapes(shapes, group_type):
    """Every shape of a slide, groups opened up."""
    for shape in shapes:
        if shape.shape_type == group_type:
            yield from _shapes(shape.shapes, group_type)
        else:
            yield shape


def _notes(slide) -> str:
    if not slide.has_notes_slide or slide.notes_slide.notes_text_frame is None:
        return ""
    return slide.notes_slide.notes_text_frame.text.strip()


def _chart(chart) -> str:
    """A chart's own data as a table: more faithful than any reading of its picture."""
    try:
        categories = [str(category.label) for category in chart.plots[0].categories]
        rows = [["系列", *categories]]
        rows += [[str(series.name), *(_number(value) for value in series.values)] for series in chart.series]
        return _table(rows)
    except Exception:  # maps, bubbles and 3-D charts do not fit a table
        return "[图表数据无法解析]"


def _number(value) -> str:
    return "" if value is None else str(int(value)) if float(value).is_integer() else f"{value:g}"


def _table(rows: list[list]) -> str:
    """Rows of cells as a Markdown table; ragged rows are padded, pipes and line breaks in a cell escaped."""
    rows = [[str(cell).strip().replace("|", "\\|").replace("\n", "<br>") for cell in row] for row in rows]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    lines = ["| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows]
    lines.insert(1, "|" + "---|" * width)
    return "\n".join(lines)


def _xlsx(path: Path) -> str:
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


def _eml(path: Path) -> str:
    import email
    import email.policy

    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    hdr = "\n".join(f"{k}: {msg.get(k, '')}" for k in ("From", "To", "Date", "Subject"))
    body = msg.get_body(preferencelist=("plain", "html"))
    return hdr + "\n\n" + (body.get_content() if body else "")


# --- provenance and batching -----------------------------------------------------------------------


NAME_CODE = 8  # hex digits that end the slug of a name the schema's alphabet cannot hold


def doc_slug(file_name: str) -> str:
    """The schema's document slug: file name without .txt, non-alphanumerics -> one hyphen, lowercase.
    The schema holds ASCII letters and digits only, so a name written in another script comes down to
    little or nothing: a Chinese file name without an English word in it is "doc". Where letters or
    digits were dropped, the slug ends in a short code of the whole name, so that the same name always
    gives the same slug and two names do not share one."""
    stem = file_name[:-4] if file_name.lower().endswith(".txt") else file_name
    stem = unicodedata.normalize("NFC", stem).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", stem).strip("-") or "doc"
    if any(letter.isalnum() and not letter.isascii() for letter in stem):
        slug += "-" + hashlib.sha1(stem.encode("utf-8")).hexdigest()[:NAME_CODE]
    return slug


LOCAL_SOURCE = re.compile(r"^\[SOURCE: (.*) \| type: \w+ \| as-of: ")


def local_sources(docs_dir: Path) -> dict[str, str]:
    """The file each document under docs_dir was converted from, by document slug. It is on the first
    line that provenance_header writes; a synced document starts differently, so it is left out."""
    found = {}
    for path in sorted(Path(docs_dir).glob("*.txt")):
        try:
            with path.open(encoding="utf-8") as stream:
                first = stream.readline()
        except OSError:
            continue
        named = LOCAL_SOURCE.match(first)
        if named:
            found[path.stem] = named.group(1)
    return found


def provenance_header(path: Path, document: Document | None = None) -> str:
    m = DATE_IN_NAME.search(path.stem)
    as_of = "-".join(g for g in m.groups() if g) if m else "unknown"
    header = f"[SOURCE: {path.name} | type: {path.suffix.lower().lstrip('.')} | as-of: {as_of}]"
    if document and document.pictures:
        header = header[:-1] + f" | pictures: {document.transcribed} transcribed, {document.skipped} skipped]"
    return header


def conversion_note(document: Document) -> str:
    """What the conversion could and could not read, for the agents that will work from the text."""
    if not document.pictures:
        return ""
    read = f"{document.transcribed} 处图片内容由视觉模型转写，可能存在识别误差"
    lost = f"{document.skipped} 处图片未能转写，其内容缺失" if document.skipped else ""
    return "[提取说明] 本文档由自动转换生成：" + "；".join(part for part in (read, lost) if part) + "。"


def stamp(path: Path, document: Document) -> str:
    """A document ready for the corpus: the provenance header and the conversion note in front of its
    text. A text that already carries a `[SOURCE: ...]` header is left alone."""
    text = document.text.strip()
    if text.startswith("[SOURCE:"):
        return text
    return "\n\n".join(filter(None, (provenance_header(path, document), conversion_note(document)))) + "\n\n" + text


def stamped(path, vision=None) -> str:
    """convert() and stamp() in one go: what lands in data_room/docs."""
    return stamp(Path(path), convert(path, vision))


def picture_counts(header: str) -> dict[str, int] | None:
    """The tally in a document's first line, for a document whose conversion involved pictures."""
    found = PICTURE_TALLY.search(header)
    return dict(zip(("transcribed", "skipped"), map(int, found.groups()))) if found else None


def preprocess_dir(raw_dir: Path, docs_dir: Path, vision=None) -> list[Path]:
    """Convert every supported file under raw_dir into docs_dir/<doc-slug>.txt with a provenance header.
    Raises on the first file it cannot convert (fix or remove it: a silently skipped document would make
    the wiki answer as if it said nothing)."""
    raw_dir, docs_dir = Path(raw_dir), Path(docs_dir)
    docs_dir.mkdir(parents=True, exist_ok=True)
    # A file converted before keeps the name its document was given, whatever the rule for new names is.
    given = {source: slug for slug, source in local_sources(docs_dir).items()}
    written, seen = [], {}
    for f in sorted(p for p in raw_dir.rglob("*") if p.is_file()):
        if f.suffix.lower() not in SUPPORTED:
            raise ValueError(f"unsupported file {f} - convert it or move it out of {raw_dir}")
        slug = given.get(f.name) or doc_slug(f.stem + ".txt")
        if slug in seen:
            raise ValueError(f"{f.name} and {seen[slug].name} map to the same document slug '{slug}'; rename one")
        seen[slug] = f
        out = docs_dir / f"{slug}.txt"
        out.write_text(stamped(f, vision) + "\n", encoding="utf-8")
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
