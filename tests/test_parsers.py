"""Automated tests for all document format parsers and edge cases."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from src.models import ParseOptions
from src.parsers import parse_file_path
from src.pipeline import process_base64_document
from tests.conftest import to_base64


def test_parse_normal_pdf(sample_pdf: Path) -> None:
    raw = parse_file_path(sample_pdf, filename="sample.pdf")
    assert raw.status == "ok"
    assert raw.fmt == "pdf"
    assert raw.pages == 3
    assert raw.is_scanned_pdf is False
    assert "Quarterly Engineering Report - Page 1" in raw.markdown
    assert "Quarterly Engineering Report - Page 3" in raw.markdown


def test_parse_pdf_with_table(table_pdf: Path) -> None:
    raw = parse_file_path(table_pdf, filename="with_table.pdf", options=ParseOptions(extract_tables=True))
    assert raw.status == "ok"
    assert raw.fmt == "pdf"
    assert len(raw.tables) >= 1
    first_table = raw.tables[0]
    assert first_table["location"] == "page 1"
    assert "Quarter" in first_table["headers"]
    assert any("Q1 2026" in row for row in first_table["rows"])


def test_parse_scanned_pdf_free_fallback(scanned_pdf: Path) -> None:
    raw = parse_file_path(scanned_pdf, filename="scanned.pdf")
    assert raw.status == "warning_scanned_pdf"
    assert raw.fmt == "pdf"
    assert raw.is_scanned_pdf is True
    assert any("scanned" in w.lower() for w in raw.warnings)


@pytest.mark.asyncio
async def test_parse_encrypted_pdf_graceful(encrypted_pdf: Path) -> None:
    result = await process_base64_document(to_base64(encrypted_pdf), filename="encrypted.pdf")
    assert result["status"] == "error"
    assert result["error"] is not None
    assert "encrypted" in result["error"].lower() or "password" in result["error"].lower()


@pytest.mark.asyncio
async def test_parse_corrupt_pdf_graceful(corrupt_pdf: Path) -> None:
    result = await process_base64_document(to_base64(corrupt_pdf), filename="corrupt.pdf")
    assert result["status"] == "error"
    assert result["error"] is not None
    assert "pdf" in result["error"].lower()


def test_parse_pdf_page_limit_truncation(tmp_path: Path) -> None:
    path = tmp_path / "ten_pages.pdf"
    doc = pymupdf.open()
    for i in range(10):
        p = doc.new_page()
        p.insert_text((72, 72), f"Page {i + 1} has plenty of readable text for validation testing.")
    doc.save(str(path))
    doc.close()

    raw = parse_file_path(path, filename="ten_pages.pdf", options=ParseOptions(max_pages=4))
    assert raw.status == "ok"
    assert raw.pages == 4
    assert any("truncated to 4 pages" in w for w in raw.warnings)


def test_parse_docx_with_table(sample_docx: Path) -> None:
    raw = parse_file_path(sample_docx, filename="sample.docx")
    assert raw.status == "ok"
    assert raw.fmt == "docx"
    assert "# AutoStudio Architecture" in raw.markdown
    assert "Conclusion: Ready for production." in raw.markdown
    assert len(raw.tables) == 1
    assert raw.tables[0]["headers"] == ["Component", "Library"]
    assert ["PDF", "PyMuPDF"] in raw.tables[0]["rows"]


def test_parse_pptx_with_speaker_notes_and_table(sample_pptx: Path) -> None:
    raw = parse_file_path(sample_pptx, filename="sample.pptx")
    assert raw.status == "ok"
    assert raw.fmt == "pptx"
    assert raw.pages == 2
    assert "## Slide 1: Product Roadmap" in raw.markdown
    assert "### Speaker Notes" in raw.markdown
    assert "512MB RAM cap" in raw.markdown
    assert len(raw.tables) == 1
    assert raw.tables[0]["location"] == "slide 2"
    assert raw.tables[0]["headers"] == ["Metric", "Value"]


def test_parse_xlsx_multi_sheet_read_only(sample_xlsx: Path) -> None:
    raw = parse_file_path(sample_xlsx, filename="sample.xlsx")
    assert raw.status == "ok"
    assert raw.fmt == "xlsx"
    assert raw.pages == 2
    assert "## Sheet: Revenue" in raw.markdown
    assert "## Sheet: Summary" in raw.markdown
    assert len(raw.tables) == 2
    assert raw.tables[0]["location"] == "sheet:Revenue"
    assert raw.tables[0]["headers"] == ["Month", "MRR", "Users"]
    assert raw.tables[1]["location"] == "sheet:Summary"


def test_parse_csv(sample_csv: Path) -> None:
    raw = parse_file_path(sample_csv, filename="data.csv")
    assert raw.status == "ok"
    assert raw.fmt == "csv"
    assert len(raw.tables) == 1
    assert raw.tables[0]["headers"] == ["name", "role", "score"]
    assert ["Bob", "Auditor", "99"] in raw.tables[0]["rows"]
    assert "| name | role | score |" in raw.markdown


def test_parse_html_strips_scripts_and_extracts_table(sample_html: Path) -> None:
    raw = parse_file_path(sample_html, filename="page.html")
    assert raw.status == "ok"
    assert raw.fmt == "html"
    assert "should be stripped" not in raw.markdown
    assert "color: red" not in raw.markdown
    assert "# Overview" in raw.markdown
    assert "- Fast" in raw.markdown
    assert len(raw.tables) == 1
    assert raw.tables[0]["headers"] == ["Endpoint", "Method"]


def test_parse_txt_and_markdown(tmp_path: Path) -> None:
    md_path = tmp_path / "guide.md"
    md_path.write_text("# Hello\r\n\r\n\r\nWorld\n", encoding="utf-8")
    raw = parse_file_path(md_path, filename="guide.md")
    assert raw.status == "ok"
    assert raw.fmt == "md"
    assert raw.markdown == "# Hello\n\nWorld"


def test_parse_empty_file(empty_file: Path) -> None:
    raw = parse_file_path(empty_file, filename="empty.txt")
    assert raw.status == "warning_empty"
    assert raw.markdown == ""
    assert raw.tables == []
    assert any("empty" in w.lower() for w in raw.warnings)
