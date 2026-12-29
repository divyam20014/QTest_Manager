"""Text extraction and chunking for the knowledge base (ADR-230).

Pure functions: bytes in, blocks and chunks out, no database. The rule throughout is
"report, never guess": a PDF page without a text layer (a scan) is listed as unreadable
instead of being skipped silently or invented, and a file that cannot be read raises
`ExtractionError` with a reason a person can act on.

- PDF: `pypdf`, page by page, so every chunk keeps its page number for citations.
- DOCX: the standard library zip module plus `defusedxml` (no native XML library; entity
  expansion and external entities are refused). The unzipped size is checked first.
- TXT / MD: UTF-8 text split on blank lines; Markdown `#` lines are headings.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from defusedxml import ElementTree as SafeET

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".txt", ".md")
# A page with fewer letters and digits than this has no usable text layer.
_MIN_PAGE_ALNUM = 10
_MAX_HEADING_CHARS = 120
_MAX_DOCX_ENTRIES = 2000
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_NUMBERED_HEADING = re.compile(r"^(section\s+\d+|clause\s+\d+|\d+(\.\d+)*\.?)\s+\S", re.I)


class ExtractionError(Exception):
    """The file cannot be read; the message says why, in words a person can act on."""


@dataclass
class Block:
    text: str
    page: int | None = None
    heading: bool = False


@dataclass
class Extracted:
    blocks: list[Block] = field(default_factory=list)
    page_count: int | None = None
    unreadable_pages: list[int] = field(default_factory=list)


@dataclass
class Chunk:
    seq: int
    page: int | None
    section: str | None
    text: str


def extract(file_name: str, contents: bytes, *, max_pages: int, max_unzipped: int) -> Extracted:
    extension = Path(file_name).suffix.lower()
    if extension == ".pdf":
        return _extract_pdf(contents, max_pages)
    if extension == ".docx":
        return _extract_docx(contents, max_unzipped)
    if extension in (".txt", ".md"):
        return _extract_text(contents, markdown=extension == ".md")
    raise ExtractionError(f"Files of type '{extension or '(none)'}' cannot be read")


# --- PDF ---------------------------------------------------------------------------------


def _looks_like_heading(line: str) -> bool:
    if not line or len(line) > _MAX_HEADING_CHARS or line.endswith((".", ",", ";", ":")):
        return False
    if _NUMBERED_HEADING.match(line):
        return True
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters)


def _paragraphs(text: str) -> list[str]:
    """Lines joined into paragraphs; a blank line ends a paragraph."""
    out: list[str] = []
    current: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            if current:
                out.append(" ".join(current))
                current = []
            continue
        if _looks_like_heading(line):
            if current:
                out.append(" ".join(current))
                current = []
            out.append(line)
            continue
        current.append(line)
    if current:
        out.append(" ".join(current))
    return out


def _extract_pdf(contents: bytes, max_pages: int) -> Extracted:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(contents))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractionError("The PDF is password-protected; upload an unprotected copy")
        pages = reader.pages
        count = len(pages)
    except ExtractionError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        raise ExtractionError("The PDF is damaged or not a valid PDF") from exc
    if count > max_pages:
        raise ExtractionError(f"The PDF has {count} pages; the limit is {max_pages}")

    result = Extracted(page_count=count)
    for number, page in enumerate(pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 -- one bad page must not lose the others
            text = ""
        if sum(c.isalnum() for c in text) < _MIN_PAGE_ALNUM:
            result.unreadable_pages.append(number)
            continue
        for para in _paragraphs(text):
            result.blocks.append(Block(para, page=number, heading=_looks_like_heading(para)))
    return result


# --- DOCX --------------------------------------------------------------------------------


def _docx_paragraph_text(p) -> str:
    parts: list[str] = []
    for node in p.iter():
        if node.tag == f"{_W}t" and node.text:
            parts.append(node.text)
        elif node.tag == f"{_W}tab":
            parts.append(" ")
        elif node.tag in (f"{_W}br", f"{_W}cr"):
            parts.append(" ")
    return " ".join("".join(parts).split())


def _docx_is_heading(p) -> bool:
    style = p.find(f"{_W}pPr/{_W}pStyle")
    value = (style.get(f"{_W}val") or "") if style is not None else ""
    return value.lower().startswith(("heading", "title"))


def _extract_docx(contents: bytes, max_unzipped: int) -> Extracted:
    try:
        archive = zipfile.ZipFile(io.BytesIO(contents))
        infos = archive.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise ExtractionError("The DOCX file is damaged or not a valid Word document") from exc
    if len(infos) > _MAX_DOCX_ENTRIES or sum(i.file_size for i in infos) > max_unzipped:
        raise ExtractionError("The DOCX file expands to more than the allowed size")
    try:
        xml = archive.read("word/document.xml")
    except KeyError as exc:
        raise ExtractionError("The file is not a Word document (no document body)") from exc
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ExtractionError("The DOCX file is damaged") from exc
    try:
        root = SafeET.fromstring(xml)
    except Exception as exc:  # defusedxml raises its own errors for unsafe XML
        raise ExtractionError("The Word document could not be parsed safely") from exc

    body = root.find(f"{_W}body")
    result = Extracted()
    if body is None:
        return result
    for element in body:
        if element.tag == f"{_W}p":
            text = _docx_paragraph_text(element)
            if text:
                result.blocks.append(Block(text, heading=_docx_is_heading(element)))
        elif element.tag == f"{_W}tbl":
            for row in element.iter(f"{_W}tr"):
                cells = [
                    " ".join(_docx_paragraph_text(p) for p in cell.iter(f"{_W}p")).strip()
                    for cell in row.iter(f"{_W}tc")
                ]
                line = " | ".join(c for c in cells if c)
                if line:
                    result.blocks.append(Block(line))
    return result


# --- text --------------------------------------------------------------------------------


def _extract_text(contents: bytes, *, markdown: bool) -> Extracted:
    try:
        text = contents.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExtractionError("The text file is not UTF-8") from exc
    result = Extracted()
    for raw in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        lines = [line for line in raw.split("\n") if line.strip()]
        if not lines:
            continue
        if markdown and lines[0].lstrip().startswith("#"):
            result.blocks.append(Block(lines[0].lstrip("# ").strip(), heading=True))
            lines = lines[1:]
        if lines:
            result.blocks.append(Block(" ".join(" ".join(lines).split())))
    return result


# --- chunking ----------------------------------------------------------------------------


def _split_long(text: str, limit: int) -> list[str]:
    """A paragraph longer than the limit, split at sentence ends where possible."""
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        while len(sentence) > limit:  # one enormous "sentence": hard split
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:limit])
            sentence = sentence[limit:]
        if current and len(current) + 1 + len(sentence) > limit:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def chunk(blocks: list[Block], target_chars: int) -> list[Chunk]:
    """Packs paragraphs into chunks of about `target_chars`. A chunk never spans two pages
    (so its citation is exact) and carries the nearest heading above it as its section."""
    chunks: list[Chunk] = []
    section: str | None = None
    page: int | None = None
    parts: list[str] = []
    size = 0

    def flush() -> None:
        nonlocal parts, size
        if parts:
            chunks.append(Chunk(len(chunks) + 1, page, section, "\n\n".join(parts)))
        parts, size = [], 0

    for block in blocks:
        if block.heading:
            flush()
            section = block.text[:300]
            page = block.page
            continue
        if block.page != page:
            flush()
            page = block.page
        for piece in _split_long(block.text, target_chars):
            if parts and size + len(piece) > target_chars:
                flush()
            parts.append(piece)
            size += len(piece) + 2
    flush()
    return chunks
