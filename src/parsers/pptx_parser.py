"""PPTX parser using python-pptx, extracting slide text, tables, and speaker notes."""

from __future__ import annotations

import gc
from pathlib import Path
from typing import Any

from pptx import Presentation

from ..models import (
    DocumentParseError,
    ParseOptions,
    RawParseOutput,
    normalize_markdown,
    render_markdown_table,
)


def parse_pptx(file_path: Path, options: ParseOptions) -> RawParseOutput:
    """Parse a PPTX presentation slide-by-slide including speaker notes and tables."""
    try:
        prs = Presentation(str(file_path))
    except Exception as exc:
        raise DocumentParseError(f"Failed to open PPTX file: {exc}", code="corrupt_pptx") from exc

    slide_sections: list[str] = []
    tables: list[dict[str, Any]] = []
    warnings: list[str] = []

    try:
        total_slides = len(prs.slides)
        for idx, slide in enumerate(prs.slides, start=1):
            parts: list[str] = []

            title_text = ""
            if slide.shapes.title and slide.shapes.title.has_text_frame:
                title_text = " ".join(slide.shapes.title.text.split())

            heading = f"## Slide {idx}: {title_text}" if title_text else f"## Slide {idx}"
            parts.append(heading)

            for shape in slide.shapes:
                if shape == slide.shapes.title:
                    continue

                if shape.has_text_frame:
                    lines: list[str] = []
                    for para in shape.text_frame.paragraphs:
                        txt = para.text.strip()
                        if txt:
                            indent = "  " * max(0, para.level or 0)
                            lines.append(f"{indent}- {txt}" if para.level else txt)
                    if lines:
                        parts.append("\n".join(lines))

                if shape.has_table:
                    raw_rows: list[list[str]] = []
                    for row in shape.table.rows:
                        cells = [" ".join(cell.text.split()) for cell in row.cells]
                        if any(cells):
                            raw_rows.append(cells)
                    if raw_rows:
                        headers = raw_rows[0]
                        body = raw_rows[1:]
                        if options.extract_tables:
                            tables.append(
                                {
                                    "index": len(tables),
                                    "location": f"slide {idx}",
                                    "headers": headers,
                                    "rows": body,
                                }
                            )
                        md_tbl = render_markdown_table(headers, body)
                        if md_tbl:
                            parts.append(md_tbl)

            # Extract speaker notes if present
            try:
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                    notes_text = normalize_markdown(slide.notes_slide.notes_text_frame.text)
                    if notes_text:
                        parts.append(f"### Speaker Notes\n\n{notes_text}")
            except Exception:
                pass

            if len(parts) > 1 or title_text:
                slide_sections.append("\n\n".join(parts))

        final_md = normalize_markdown("\n\n".join(slide_sections))
        status = "ok" if final_md or tables else "warning_empty"
        if status == "warning_empty":
            warnings.append("PPTX presentation contains no extractable text, tables, or notes.")

        return RawParseOutput(
            fmt="pptx",
            markdown=final_md,
            tables=tables,
            pages=max(1, total_slides),
            is_scanned_pdf=False,
            warnings=warnings,
            status=status,
        )
    finally:
        del prs
        gc.collect()
