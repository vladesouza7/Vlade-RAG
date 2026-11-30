"""Light PDF and DOCX parsers (ADR-0034), with files built in the test."""

from __future__ import annotations

import asyncio
from io import BytesIO

import pytest

pytest.importorskip("pypdf")
pytest.importorskip("docx")

from vlade_rag.core.application.mime import DOCX, PDF
from vlade_rag.core.domain import InvalidArgument, RawDocument
from vlade_rag.ingestion.parsers.lite import DocxParser, PypdfParser


def make_pdf(pages: list[str], title: str | None = None) -> bytes:
    """A minimal PDF with one line of Helvetica text per page (empty string: blank page)."""
    objects: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font = 3 + 2 * len(pages)
    for i, text in enumerate(pages):
        content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1") if text else b""
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    info = None
    if title:
        objects.append(f"<< /Title ({title}) >>".encode("latin-1"))
        info = len(objects)
    out = BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    trailer = f"<< /Size {len(objects) + 1} /Root 1 0 R" + (f" /Info {info} 0 R" if info else "")
    out.write(f"trailer\n{trailer} >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def _parse(parser: object, name: str, mime: str, data: bytes):  # type: ignore[no-untyped-def]
    raw = RawDocument(filename=name, mime_type=mime, data=data)
    return asyncio.run(parser.parse(raw))  # type: ignore[attr-defined]


def test_pdf_pages_keep_offsets_and_title() -> None:
    data = make_pdf(["Prazo de entrega: 5 dias uteis.", "", "Garantia de 90 dias."], "Manual")
    parsed = _parse(PypdfParser(), "manual.pdf", PDF, data)
    assert parsed.title == "Manual"
    assert len(parsed.page_starts) == 3  # the blank page keeps its number
    start = parsed.text.index("Garantia")
    assert parsed.page_at(start) == 3
    assert parsed.page_at(parsed.text.index("Prazo")) == 1


def test_pdf_without_text_layer_asks_for_ocr() -> None:
    with pytest.raises(InvalidArgument, match="no text layer"):
        _parse(PypdfParser(), "scan.pdf", PDF, make_pdf(["", ""]))


def test_broken_and_protected_pdfs_are_invalid() -> None:
    with pytest.raises(InvalidArgument):
        _parse(PypdfParser(), "broken.pdf", PDF, b"%PDF-1.4\nnot really a pdf")
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(BytesIO(make_pdf(["Segredo."]))))
    writer.encrypt(user_password="secret", algorithm="RC4-128")
    protected = BytesIO()
    writer.write(protected)
    with pytest.raises(InvalidArgument, match="password"):
        _parse(PypdfParser(), "secret.pdf", PDF, protected.getvalue())


def test_docx_becomes_markdown_in_document_order() -> None:
    import docx

    document = docx.Document()
    document.core_properties.title = "Política"
    document.add_heading("Entrega", level=1)
    document.add_paragraph("O prazo é de 5 dias úteis.")
    document.add_paragraph("Pedido confirmado", style="List Bullet")
    document.add_heading("Tabela", level=2)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Região", "Prazo"
    table.cell(1, 0).text, table.cell(1, 1).text = "Sul | Norte", "5 dias"
    document.add_paragraph("")
    buffer = BytesIO()
    document.save(buffer)

    parsed = _parse(DocxParser(), "politica.docx", DOCX, buffer.getvalue())
    assert parsed.title == "Política"
    assert parsed.text == (
        "# Entrega\n\nO prazo é de 5 dias úteis.\n\n- Pedido confirmado\n\n## Tabela\n\n"
        "| Região | Prazo |\n|---|---|\n| Sul \\| Norte | 5 dias |"
    )
    assert parsed.page_starts == ()


def test_docx_title_falls_back_to_first_heading_and_bad_files_are_invalid() -> None:
    import docx

    document = docx.Document()
    document.add_heading("Garantia", level=1)
    buffer = BytesIO()
    document.save(buffer)
    assert _parse(DocxParser(), "g.docx", DOCX, buffer.getvalue()).title == "Garantia"
    with pytest.raises(InvalidArgument):
        _parse(DocxParser(), "bad.docx", DOCX, b"PK\x03\x04 not a docx")


def test_bootstrap_uses_light_parsers_without_docling() -> None:
    import importlib.util

    from vlade_rag.bootstrap import default_parsers

    if importlib.util.find_spec("docling") is not None:
        pytest.skip("Docling is installed: it takes PDF and DOCX")
    by_mime = {m: type(p).__name__ for p in default_parsers() for m in p.mime_types}
    assert by_mime[PDF] == "PypdfParser"
    assert by_mime[DOCX] == "DocxParser"
