"""PDF and DOCX parsers without layout models (ADR-0034). Install with the ``lite-parsers`` extra.

``PypdfParser`` reads the text layer of a PDF page by page with pypdf. It keeps page offsets,
but it does no OCR and does not rebuild tables or columns. ``DocxParser`` reads a DOCX with
python-docx and writes Markdown: headings, list items and tables, in document order.

The bootstrap uses these parsers only when Docling is not installed (ADR-0010 stays the
default). Both conversions are CPU-bound and run in a worker thread.
"""

from __future__ import annotations

import asyncio
import re
from io import BytesIO
from typing import Any

from vlade_rag.core.application.mime import DOCX, PDF
from vlade_rag.core.domain import InvalidArgument, ParsedDocument, RawDocument

_HEADING_STYLE = re.compile(r"^heading\s*(\d)$", re.IGNORECASE)
_TRAILING_SPACE = re.compile(r"[ \t]+\n")


class PypdfParser:
    mime_types = frozenset({PDF})

    def _convert(self, raw: RawDocument) -> ParsedDocument:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        try:
            reader = PdfReader(BytesIO(raw.data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise InvalidArgument(f"'{raw.filename}' is a PDF protected by a password.")
            pages = [_clean(page.extract_text() or "") for page in reader.pages]
            title = _pdf_title(reader)
        except InvalidArgument:
            raise
        except (PyPdfError, ValueError, KeyError, TypeError, OSError) as exc:
            raise InvalidArgument(f"pypdf could not read '{raw.filename}': {exc}") from exc
        if not any(pages):
            raise InvalidArgument(
                f"'{raw.filename}' has no text layer. A scanned PDF needs OCR: install the "
                '"docling" extra.'
            )
        starts: list[int] = []
        offset = 0
        for page in pages:
            starts.append(offset)
            offset += len(page) + 2
        return ParsedDocument(text="\n\n".join(pages), title=title, page_starts=tuple(starts))

    async def parse(self, raw: RawDocument) -> ParsedDocument:
        return await asyncio.to_thread(self._convert, raw)


class DocxParser:
    mime_types = frozenset({DOCX})

    def _convert(self, raw: RawDocument) -> ParsedDocument:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        try:
            document = docx.Document(BytesIO(raw.data))
        except Exception as exc:  # python-docx raises zip, XML and package errors
            raise InvalidArgument(f"python-docx could not read '{raw.filename}': {exc}") from exc
        blocks: list[str] = []
        first_heading: str | None = None
        for child in document.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                block, level = _paragraph(Paragraph(child, document))
                if block and level and first_heading is None:
                    first_heading = block.lstrip("#").strip()
            elif tag == "tbl":
                block = _table(Table(child, document))
            else:
                continue
            if block:
                blocks.append(block)
        title = (document.core_properties.title or "").strip() or first_heading
        return ParsedDocument(text="\n\n".join(blocks), title=title)

    async def parse(self, raw: RawDocument) -> ParsedDocument:
        return await asyncio.to_thread(self._convert, raw)


def _clean(text: str) -> str:
    return _TRAILING_SPACE.sub("\n", text).strip()


def _pdf_title(reader: Any) -> str | None:
    try:
        title = reader.metadata.title if reader.metadata else None
    except Exception:  # broken metadata must not stop the text extraction
        return None
    if not title:
        return None
    return str(title).strip() or None


def _paragraph(paragraph: Any) -> tuple[str, int]:
    """Markdown of one paragraph and its heading level (0 for body text)."""
    text = paragraph.text.strip()
    if not text:
        return "", 0
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    if style.lower() == "title":
        return f"# {text}", 1
    match = _HEADING_STYLE.match(style)
    if match:
        level = min(int(match.group(1)), 6)
        return f"{'#' * level} {text}", level
    numbered = paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None
    if numbered or style.lower().startswith("list"):
        return f"- {text}", 0
    return text, 0


def _table(table: Any) -> str:
    rows = [[_cell(cell.text) for cell in row.cells] for row in table.rows]
    rows = [row for row in rows if any(row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def lite_parsers() -> list[Any]:
    """The light parsers whose library is installed."""
    import importlib.util

    parsers: list[Any] = []
    if importlib.util.find_spec("pypdf") is not None:
        parsers.append(PypdfParser())
    if importlib.util.find_spec("docx") is not None:
        parsers.append(DocxParser())
    return parsers
