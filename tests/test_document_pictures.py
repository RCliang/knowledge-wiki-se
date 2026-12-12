"""Document conversion: what a file says, including what sits in its pictures, and an honest count of what
could not be read."""
import io
from types import SimpleNamespace

import httpx
import pytest
import yaml
from PIL import Image

from kwiki import preprocess
from kwiki.config import Config, ModelConfig
from kwiki.server import create_app
from kwiki.vision import GIVE_UP_AFTER, Vision

from test_pipeline_e2e import ScriptedLLM, _resp

DESCRIPTION = "图中文字：订单服务超时 3 秒"
TRANSCRIBED = f"[图片转写]\n{DESCRIPTION}\n[/图片转写]"
BOX = """<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml" id="box" style="width:200pt;height:50pt">
<v:textbox><w:txbxContent><w:p><w:r><w:t>盒子里的文字</w:t></w:r></w:p></w:txbxContent></v:textbox>
</v:shape></w:pict></w:r>"""


def picture(width=400, height=300) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (30, 90, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def pptx(path, pictures=(400,)) -> None:
    """A one-slide deck: a title, the given pictures (by width), a table, a chart and speaker notes."""
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(Inches(1), Inches(0.5), Inches(6), Inches(0.8)).text_frame.text = "订单服务设计"
    for i, width in enumerate(pictures):
        slide.shapes.add_picture(io.BytesIO(picture(width)), Inches(1), Inches(1.5 + 1.5 * i))
    table = slide.shapes.add_table(2, 2, Inches(5), Inches(1.5), Inches(4), Inches(1)).table
    for cell, value in zip((table.cell(0, 0), table.cell(0, 1), table.cell(1, 0), table.cell(1, 1)),
                           ("服务", "超时", "订单|服务", "3 秒\n含重试")):
        cell.text = value
    data = CategoryChartData()
    data.categories = ["Q1", "Q2"]
    data.add_series("订单量", (120, 135.5))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(5), Inches(6), Inches(2.5), data)
    slide.notes_slide.notes_text_frame.text = "这一页讲的是超时口径"
    prs.save(path)


def docx(path, *widths) -> None:
    """A Word file: a heading, prose, one paragraph per picture, a text box, a table and an icon."""
    from docx import Document as WordDocument
    from docx.oxml import parse_xml
    from docx.shared import Inches

    doc = WordDocument()
    doc.add_heading("订单服务设计", level=1)
    doc.add_paragraph("正文第一段。")
    for n, width in enumerate(widths, 1):
        doc.add_paragraph(f"第 {n} 张图：").add_run().add_picture(io.BytesIO(picture(width)), width=Inches(3))
    doc.paragraphs[-1]._p.append(parse_xml(BOX))
    table = doc.add_table(rows=2, cols=2)
    for cell, value in zip((table.cell(0, 0), table.cell(0, 1), table.cell(1, 0), table.cell(1, 1)),
                           ("服务", "超时", "订单", "3 秒")):
        cell.text = value
    doc.save(path)


class FakeVision:
    """Stands in for the multimodal endpoint at the preprocess boundary."""

    def __init__(self, read=True):
        self.read, self.batches = read, []

    def transcribe(self, pictures):
        self.batches.append(len(pictures))
        return [DESCRIPTION if self.read else None for _ in pictures]


# --- the endpoint ----------------------------------------------------------------------------------


class Endpoint:
    """An OpenAI-compatible chat endpoint that only ever sees pictures."""

    def __init__(self, error=None):
        self.error, self.requests = error, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, model, messages, **kwargs):
        text, image = messages[0]["content"]
        self.requests.append((model, text["type"], image["type"], image["image_url"]["url"]))
        if self.error:
            raise self.error
        return _resp(f"<think>looking</think>{DESCRIPTION}")


def vision(endpoint, concurrency=1, max_per_doc=50):
    return Vision(lambda: ModelConfig(model="vl-model"), lambda _: endpoint, concurrency, max_per_doc)


def test_pictures_go_to_the_configured_model_and_come_back_as_text():
    endpoint = Endpoint()
    assert vision(endpoint, concurrency=2).transcribe([picture(), picture(640, 480)]) == [DESCRIPTION] * 2
    assert [model for model, _, _, _ in endpoint.requests] == ["vl-model"] * 2
    assert {(text, image) for _, text, image, _ in endpoint.requests} == {("text", "image_url")}
    assert all(url.startswith("data:image/jpeg;base64,") for _, _, _, url in endpoint.requests)
    assert Vision.from_config(Config(transcribe_images=False), lambda _: endpoint) is None
    assert Vision.from_config(Config(), lambda _: endpoint).model() == Config().model_for("vision")


def test_a_failing_endpoint_costs_the_pictures_and_nothing_else():
    endpoint = Endpoint(error=RuntimeError("text-only model"))
    assert vision(endpoint).transcribe([picture()] * 10) == [None] * 10
    assert len(endpoint.requests) == GIVE_UP_AFTER  # it stops asking once it is clear nobody is reading


def test_pictures_past_the_per_document_cap_are_reported_not_sent():
    endpoint = Endpoint()
    assert vision(endpoint, max_per_doc=2).transcribe([picture()] * 3) == [DESCRIPTION, DESCRIPTION, None]
    assert len(endpoint.requests) == 2


# --- PowerPoint and Word ---------------------------------------------------------------------------


def test_pptx_reads_tables_charts_pictures_and_notes(tmp_path):
    path = tmp_path / "design.pptx"
    pptx(path)
    fake = FakeVision()
    document = preprocess.convert(path, fake)
    for expected in ("## Slide 1\n", "订单服务设计", "| 服务 | 超时 |", "| 订单\\|服务 | 3 秒<br>含重试 |",
                     "| 系列 | Q1 | Q2 |", "| 订单量 | 120 | 135.5 |", TRANSCRIBED,
                     "演讲者备注：\n这一页讲的是超时口径"):
        assert expected in document.text, (expected, document.text)
    assert (document.pictures, document.transcribed, fake.batches) == (1, 1, [1])


def test_docx_keeps_pictures_in_place_and_reads_text_boxes(tmp_path):
    path = tmp_path / "design.docx"
    docx(path, 400)
    fake = FakeVision()
    document = preprocess.convert(path, fake)
    text = document.text
    assert text.startswith("# 订单服务设计\n")
    assert (document.pictures, fake.batches) == (1, [1])
    in_order = ["# 订单服务设计", "正文第一段。", f"第 1 张图：\n{TRANSCRIBED}", "[文本框] 盒子里的文字",
                "| 服务 | 超时 |\n|---|---|\n| 订单 | 3 秒 |"]
    positions = [text.index(expected) for expected in in_order]
    assert positions == sorted(positions), text


def test_icons_and_repeated_pictures_are_not_worth_a_call(tmp_path):
    path = tmp_path / "design.docx"
    docx(path, 400, 20, 400)  # a diagram, an icon, the same diagram again
    fake = FakeVision()
    document = preprocess.convert(path, fake)
    assert (document.pictures, fake.batches) == (1, [1])
    assert document.text.count("[图片转写]") == 1


# --- PDF -------------------------------------------------------------------------------------------


def test_scanned_pdf_is_transcribed_page_by_page(tmp_path):
    path = tmp_path / "scan.pdf"
    pages = [Image.new("RGB", (1240, 1754), color) for color in ("white", "black")]
    pages[0].save(path, save_all=True, append_images=pages[1:])
    with pytest.raises(ValueError, match="probably a scan"):
        preprocess.convert(path)  # without a vision model a scan is still refused, not silently empty
    fake = FakeVision()
    document = preprocess.convert(path, fake)
    assert document.text == f"## Page 1\n{TRANSCRIBED}\n\n## Page 2\n{TRANSCRIBED}"
    assert (document.pictures, document.transcribed, fake.batches) == (2, 2, [2])


def test_text_pages_stay_as_they_are_and_picture_pages_are_rendered(tmp_path):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    path = tmp_path / "mixed.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)  # a real text layer
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 72 720 Td (Hello text layer, with enough characters to count as a page.) Tj ET")
    page[NameObject("/Contents")] = stream.flate_encode()
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
        NameObject("/F1"): DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                             NameObject("/Subtype"): NameObject("/Type1"),
                                             NameObject("/BaseFont"): NameObject("/Helvetica")})})})
    writer.add_blank_page(width=595, height=842)  # nothing on it: no text, no picture to take out
    writer.write(path)

    fake = FakeVision()
    document = preprocess.convert(path, fake)
    assert document.text.startswith("## Page 1\nHello text layer, with enough characters to count as a page.")
    assert document.text.endswith(f"## Page 2\n{TRANSCRIBED}")
    assert (document.pictures, fake.batches) == (1, [1])


# --- what the corpus learns about it ---------------------------------------------------------------


def test_the_header_and_note_tell_what_was_and_was_not_read(tmp_path):
    path = tmp_path / "设计 v2_2026-04-10.pptx"
    pptx(path)
    read = preprocess.stamped(path, FakeVision())
    assert read.splitlines()[0] == ("[SOURCE: 设计 v2_2026-04-10.pptx | type: pptx | as-of: 2026-04-10"
                                    " | pictures: 1 transcribed, 0 skipped]")
    assert read.splitlines()[2] == "[提取说明] 本文档由自动转换生成：1 处图片内容由视觉模型转写，可能存在识别误差。"
    assert preprocess.picture_counts(read.splitlines()[0]) == {"transcribed": 1, "skipped": 0}

    blind = preprocess.stamped(path, FakeVision(read=False))
    assert blind.splitlines()[0].endswith("| pictures: 0 transcribed, 1 skipped]")
    assert "1 处图片未能转写，其内容缺失" in blind and "[图片未转写]" in blind
    assert preprocess.picture_counts(blind.splitlines()[0]) == {"transcribed": 0, "skipped": 1}

    plain = tmp_path / "notes.md"
    plain.write_text("plain text\n", encoding="utf-8")
    assert preprocess.stamped(plain) == "[SOURCE: notes.md | type: md | as-of: unknown]\n\nplain text"


@pytest.mark.asyncio
async def test_upload_transcribes_pictures_and_the_corpus_list_counts_them(tmp_path):
    class Seeing(ScriptedLLM):
        """ScriptedLLM that also answers the picture requests, as a multimodal endpoint would."""

        def __init__(self):
            super().__init__()
            self.pictures = []

        async def _create(self, messages, tools=None, **kwargs):
            content = messages[0]["content"]
            if isinstance(content, list):
                self.pictures.append(content[1]["image_url"]["url"])
                return _resp(DESCRIPTION)
            return await super()._create(messages, tools, **kwargs)

    model = Seeing()
    settings = tmp_path / "config.yaml"
    settings.write_text(yaml.safe_dump({"workspace": str(tmp_path / "ws"), "max_images_per_doc": 2,
                                        "default_model": {"api_key": "test-key"}}), encoding="utf-8")
    app = create_app(settings, client_factory=lambda _: model)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        deck = tmp_path / "design.pptx"
        pptx(deck, (400, 420, 440))  # three different pictures: the third is past the cap
        assert (await api.post("/api/docs/upload", files={"file": ("design.pptx", deck.read_bytes())})).is_success
        record = next(r for r in (await api.get("/api/docs")).json() if r["doc_slug"] == "design")
        assert record["pictures"] == {"transcribed": 2, "skipped": 1}  # the third is past the cap
        assert len(model.pictures) == 2
        stored = (tmp_path / "ws/data_room/docs/design.txt").read_text(encoding="utf-8")
        assert stored.splitlines()[0].endswith("| pictures: 2 transcribed, 1 skipped]")
        assert DESCRIPTION in stored and "[图片未转写]" in stored
