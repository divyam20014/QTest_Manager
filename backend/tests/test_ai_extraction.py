"""Knowledge-base text extraction and chunking (ADR-230). Pure functions, no database.

PDFs are generated with reportlab so they are real PDFs with a text layer; a page drawn with
no text stands in for a scanned page."""

import io
import zipfile

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.services.ai import extraction
from app.services.ai.extraction import Block, ExtractionError

LIMITS = {"max_pages": 50, "max_unzipped": 5 * 1024 * 1024}


def make_pdf(pages: list[list[str]], *, encrypt: str | None = None) -> bytes:
    """One list of lines per page; an empty list makes a page with no text layer."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4, encrypt=encrypt)
    for lines in pages:
        y = 800
        for line in lines:
            pdf.drawString(50, y, line)
            y -= 16
        if not lines:
            pdf.rect(50, 400, 200, 200, fill=1)  # an "image" and no text
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def make_docx(body: str, *, extra: dict[str, bytes] | None = None, xml: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(
            "word/document.xml",
            xml or f'<?xml version="1.0"?><w:document {_W}><w:body>{body}</w:body></w:document>',
        )
        for name, data in (extra or {}).items():
            archive.writestr(name, data)
    return buffer.getvalue()


def para(text: str, style: str | None = None) -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{ppr}<w:r><w:t>{text}</w:t></w:r></w:p>"


# --- PDF ---------------------------------------------------------------------------------


def test_pdf_pages_keep_their_numbers_and_headings() -> None:
    pdf = make_pdf(
        [
            ["SECTION 1 ELIGIBILITY", "The owner-driver must hold a valid driving licence."],
            ["2. Personal accident cover", "Compulsory PA cover applies to the owner-driver."],
        ]
    )
    result = extraction.extract("policy.pdf", pdf, **LIMITS)
    assert result.page_count == 2 and result.unreadable_pages == []
    headings = [(b.text, b.page) for b in result.blocks if b.heading]
    assert headings == [("SECTION 1 ELIGIBILITY", 1), ("2. Personal accident cover", 2)]
    body = [b for b in result.blocks if not b.heading]
    assert body[0].page == 1 and "driving licence" in body[0].text
    assert body[1].page == 2 and "Compulsory PA cover" in body[1].text


def test_a_page_without_a_text_layer_is_reported_not_guessed() -> None:
    pdf = make_pdf([["Page one has text about the no claim bonus."], [], ["Page three text."]])
    result = extraction.extract("scan.pdf", pdf, **LIMITS)
    assert result.unreadable_pages == [2]
    assert {b.page for b in result.blocks} == {1, 3}


def test_password_protected_damaged_and_oversized_pdfs_fail_with_a_reason() -> None:
    with pytest.raises(ExtractionError, match="password-protected"):
        extraction.extract("locked.pdf", make_pdf([["secret"]], encrypt="pw"), **LIMITS)
    with pytest.raises(ExtractionError, match="damaged"):
        extraction.extract("broken.pdf", b"%PDF-1.4\nthis is not really a pdf", **LIMITS)
    with pytest.raises(ExtractionError, match="limit is 1"):
        extraction.extract(
            "long.pdf", make_pdf([["a page"], ["b page"]]), max_pages=1, max_unzipped=1
        )


# --- DOCX --------------------------------------------------------------------------------


def test_docx_headings_paragraphs_and_tables() -> None:
    body = (
        para("Motor Policy Wording", "Title")
        + para("Eligibility", "Heading1")
        + para("The vehicle must be registered in India.")
        + "<w:tbl><w:tr><w:tc>"
        + para("Vehicle age")
        + "</w:tc><w:tc>"
        + para("Depreciation")
        + "</w:tc></w:tr><w:tr><w:tc>"
        + para("Up to 6 months")
        + "</w:tc><w:tc>"
        + para("5%")
        + "</w:tc></w:tr></w:tbl>"
    )
    result = extraction.extract("wording.docx", make_docx(body), **LIMITS)
    assert [(b.text, b.heading) for b in result.blocks] == [
        ("Motor Policy Wording", True),
        ("Eligibility", True),
        ("The vehicle must be registered in India.", False),
        ("Vehicle age | Depreciation", False),
        ("Up to 6 months | 5%", False),
    ]
    assert result.page_count is None and all(b.page is None for b in result.blocks)


def test_docx_zip_bomb_broken_zip_and_missing_body_are_refused() -> None:
    bomb = make_docx(para("x"), extra={"word/media/zeros.bin": b"\0" * (2 * 1024 * 1024)})
    with pytest.raises(ExtractionError, match="expands"):
        extraction.extract("bomb.docx", bomb, max_pages=10, max_unzipped=1024 * 1024)
    with pytest.raises(ExtractionError, match="damaged"):
        extraction.extract("broken.docx", b"PK\x03\x04 not a zip", **LIMITS)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "hello")
    with pytest.raises(ExtractionError, match="not a Word document"):
        extraction.extract("other.docx", buffer.getvalue(), **LIMITS)


def test_docx_with_entity_expansion_is_refused() -> None:
    laughs = (
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
        '<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
        f"<w:document {_W}><w:body><w:p><w:r><w:t>&lol2;</w:t></w:r></w:p></w:body></w:document>"
    )
    with pytest.raises(ExtractionError, match="parsed safely"):
        extraction.extract("lolz.docx", make_docx("", xml=laughs), **LIMITS)


# --- text --------------------------------------------------------------------------------


def test_markdown_headings_and_text_paragraphs() -> None:
    text = "# Renewal\nNCB is lost after a claim.\nIt resets to zero.\n\n## Grace period\n\nNinety days."
    blocks = extraction.extract("notes.md", text.encode(), **LIMITS).blocks
    assert [(b.text, b.heading) for b in blocks] == [
        ("Renewal", True),
        ("NCB is lost after a claim. It resets to zero.", False),
        ("Grace period", True),
        ("Ninety days.", False),
    ]
    with pytest.raises(ExtractionError, match="UTF-8"):
        extraction.extract("latin.txt", "café".encode("latin-1"), **LIMITS)
    with pytest.raises(ExtractionError, match="cannot be read"):
        extraction.extract("sheet.xlsx", b"PK", **LIMITS)


# --- chunking ----------------------------------------------------------------------------


def test_chunks_never_span_pages_and_carry_the_nearest_heading() -> None:
    blocks = [
        Block("Eligibility", page=1, heading=True),
        Block("A" * 300, page=1),
        Block("B" * 300, page=1),
        Block("C" * 300, page=2),
        Block("Claims", page=2, heading=True),
        Block("D" * 300, page=2),
    ]
    chunks = extraction.chunk(blocks, target_chars=1000)
    assert [(c.page, c.section, c.text[0]) for c in chunks] == [
        (1, "Eligibility", "A"),
        (2, "Eligibility", "C"),
        (2, "Claims", "D"),
    ]
    assert [c.seq for c in chunks] == [1, 2, 3]
    assert "B" * 300 in chunks[0].text


def test_chunks_stay_near_the_target_size_and_long_paragraphs_are_split() -> None:
    sentence = "The insured must notify the insurer of any accident within seven days. "
    blocks = [Block(sentence * 60, page=None)]  # ~4,300 characters in one paragraph
    chunks = extraction.chunk(blocks, target_chars=1200)
    assert len(chunks) >= 4
    assert all(len(c.text) <= 1200 for c in chunks)
    assert "".join(c.text for c in chunks).replace(" ", "") == (sentence * 60).replace(" ", "")
    assert extraction.chunk([Block("x" * 5000)], target_chars=1000)[0].text == "x" * 1000
