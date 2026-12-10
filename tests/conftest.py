"""Pytest fixtures generating real binary documents (PDF, DOCX, PPTX, XLSX, CSV, HTML)."""

from __future__ import annotations

import base64
from pathlib import Path

import docx
import pymupdf
import openpyxl
import pytest
from PIL import Image
from pptx import Presentation
from pptx.util import Inches


@pytest.fixture
def sample_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "sample.pdf"
    doc = pymupdf.open()
    for i in range(1, 4):
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            f"Quarterly Engineering Report - Page {i}\n"
            f"This document verifies clean text extraction for LLM and RAG pipelines.\n"
            f"Key metric on page {i}: Latency remained under 50 milliseconds.",
            fontsize=12,
        )
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture
def table_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "with_table.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 50), "Financial Summary Table", fontsize=14)

    # Draw a real 3x3 bordered table so PyMuPDF find_tables() detects it reliably
    x_coords = [72, 200, 340, 480]
    y_coords = [80, 110, 140, 170]
    shape = page.new_shape()
    for y in y_coords:
        shape.draw_line((x_coords[0], y), (x_coords[-1], y))
    for x in x_coords:
        shape.draw_line((x, y_coords[0]), (x, y_coords[-1]))
    shape.finish(color=(0, 0, 0), width=1)
    shape.commit()

    rows = [
        ["Quarter", "Revenue", "Status"],
        ["Q1 2026", "$1.2M", "Closed"],
        ["Q2 2026", "$1.8M", "Active"],
    ]
    for r_idx, row in enumerate(rows):
        for c_idx, cell in enumerate(row):
            page.insert_text((x_coords[c_idx] + 8, y_coords[r_idx] + 20), cell, fontsize=11)

    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture
def scanned_pdf(tmp_path: Path) -> Path:
    img_path = tmp_path / "scan_page.png"
    img = Image.new("RGB", (400, 300), color=(240, 240, 240))
    img.save(str(img_path))

    path = tmp_path / "scanned.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(pymupdf.Rect(50, 50, 450, 350), filename=str(img_path))
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture
def encrypted_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "encrypted.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Confidential content behind password.")
    doc.save(
        str(path),
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="secret123",
        owner_pw="owner456",
    )
    doc.close()
    return path


@pytest.fixture
def corrupt_pdf(tmp_path: Path) -> Path:
    path = tmp_path / "corrupt.pdf"
    path.write_bytes(b"%PDF-1.7\nThis is definitely not a valid xref table or PDF body\x00\xff\xfe")
    return path


@pytest.fixture
def sample_docx(tmp_path: Path) -> Path:
    path = tmp_path / "sample.docx"
    document = docx.Document()
    document.add_heading("AutoStudio Architecture", level=1)
    document.add_paragraph("Memory-safe document parsing for modern AI agents.")

    table = document.add_table(rows=3, cols=2)
    data = [
        ("Component", "Library"),
        ("PDF", "PyMuPDF"),
        ("Excel", "openpyxl"),
    ]
    for r_idx, (c1, c2) in enumerate(data):
        table.cell(r_idx, 0).text = c1
        table.cell(r_idx, 1).text = c2

    document.add_paragraph("Conclusion: Ready for production.")
    document.save(str(path))
    return path


@pytest.fixture
def sample_pptx(tmp_path: Path) -> Path:
    path = tmp_path / "sample.pptx"
    prs = Presentation()

    slide1 = prs.slides.add_slide(prs.slide_layouts[1])
    slide1.shapes.title.text = "Product Roadmap"
    slide1.placeholders[1].text = "Ship Actor #1\nEnable Standby MCP"
    slide1.notes_slide.notes_text_frame.text = "Remember to highlight the 512MB RAM cap."

    slide2 = prs.slides.add_slide(prs.slide_layouts[5])
    slide2.shapes.title.text = "Metrics"
    tbl_shape = slide2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(5), Inches(1.5))
    tbl = tbl_shape.table
    tbl.cell(0, 0).text = "Metric"
    tbl.cell(0, 1).text = "Value"
    tbl.cell(1, 0).text = "Cold Start"
    tbl.cell(1, 1).text = "< 1s"

    prs.save(str(path))
    return path


@pytest.fixture
def sample_xlsx(tmp_path: Path) -> Path:
    path = tmp_path / "sample.xlsx"
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "Revenue"
    ws1.append(["Month", "MRR", "Users"])
    ws1.append(["Jan", 1200, 45])
    ws1.append(["Feb", 2400, 90])

    ws2 = wb.create_sheet(title="Summary")
    ws2.append(["KPI", "Target"])
    ws2.append(["Uptime", "99.9%"])

    wb.save(str(path))
    wb.close()
    return path


@pytest.fixture
def sample_csv(tmp_path: Path) -> Path:
    path = tmp_path / "data.csv"
    path.write_text("name,role,score\nAlice,Engineer,98\nBob,Auditor,99\n", encoding="utf-8")
    return path


@pytest.fixture
def sample_html(tmp_path: Path) -> Path:
    path = tmp_path / "page.html"
    path.write_text(
        """<!DOCTYPE html>
<html>
<head>
  <title>API Documentation</title>
  <script>console.log('should be stripped');</script>
  <style>body { color: red; }</style>
</head>
<body>
  <h1>Overview</h1>
  <p>Parse documents cleanly for RAG.</p>
  <ul>
    <li>Fast</li>
    <li>Memory-safe</li>
  </ul>
  <table>
    <tr><th>Endpoint</th><th>Method</th></tr>
    <tr><td>/parse</td><td>POST</td></tr>
    <tr><td>/mcp</td><td>POST</td></tr>
  </table>
</body>
</html>""",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def empty_file(tmp_path: Path) -> Path:
    path = tmp_path / "empty.txt"
    path.write_bytes(b"")
    return path


def to_base64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")
