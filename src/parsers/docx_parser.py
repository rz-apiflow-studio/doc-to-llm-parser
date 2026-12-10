"""DOCX parser using python-docx, preserving heading hierarchy and inline table order."""

from __future__ import annotations

import gc
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from ..models import (
    DocumentParseError,
    ParseOptions,
    RawParseOutput,
    normalize_markdown,
    render_markdown_table,
)


def _heading_prefix(style_name: str) -> str:
    lower = (style_name or "").strip().lower()
    if lower == "title":
        return "# "
    if lower.startswith("heading"):
        parts = lower.split()
        if len(parts) >= 2 and parts[1].isdigit():
            level = max(1, min(6, int(parts[1])))
            return "#" * level + " "
        return "## "
    if "list bullet" in lower:
        return "- "
    if "list number" in lower:
        return "1. "
    return ""


def parse_docx(file_path: Path, options: ParseOptions) -> RawParseOutput:
    """Parse a DOCX file into clean Markdown and structured JSON tables."""
    try:
        doc = Document(str(file_path))
    except Exception as exc:
        raise DocumentParseError(f"Failed to open DOCX file: {exc}", code="corrupt_docx") from exc

    md_parts: list[str] = []
    tables: list[dict[str, Any]] = []
    warnings: list[str] = []

    try:
        for child in doc.element.body.iterchildren():
            if isinstance(child, CT_P):
                para = Paragraph(child, doc)
                text = para.text.strip()
                if not text:
                    continue
                style_name = para.style.name if para.style else ""
                prefix = _heading_prefix(style_name)
                md_parts.append(f"{prefix}{text}")
            elif isinstance(child, CT_Tbl):
                tbl = Table(child, doc)
                raw_rows: list[list[str]] = []
                for row in tbl.rows:
                    cells = [" ".join(cell.text.split()) for cell in row.cells]
                    if any(cells):
                        raw_rows.append(cells)

                if not raw_rows:
                    continue

                headers = raw_rows[0]
                body = raw_rows[1:]
                if options.extract_tables:
                    tables.append(
                        {
                            "index": len(tables),
                            "location": f"table {len(tables) + 1}",
                            "headers": headers,
                            "rows": body,
                        }
                    )
                md_tbl = render_markdown_table(headers, body)
                if md_tbl:
                    md_parts.append(md_tbl)

        final_md = normalize_markdown("\n\n".join(md_parts))
        status = "ok" if final_md or tables else "warning_empty"
        if status == "warning_empty":
            warnings.append("DOCX document contains no extractable text or tables.")

        return RawParseOutput(
            fmt="docx",
            markdown=final_md,
            tables=tables,
            pages=1,
            is_scanned_pdf=False,
            warnings=warnings,
            status=status,
        )
    finally:
        del doc
        gc.collect()
