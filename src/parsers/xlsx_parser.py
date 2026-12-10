"""XLSX parser using openpyxl(read_only=True, data_only=True) for streaming low-memory operation."""

from __future__ import annotations

import gc
from pathlib import Path
from typing import Any

import openpyxl

from ..models import (
    MAX_XLSX_ROWS_PER_SHEET,
    DocumentParseError,
    ParseOptions,
    RawParseOutput,
    normalize_markdown,
    render_markdown_table,
)


def _cell_to_str(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def parse_xlsx(file_path: Path, options: ParseOptions) -> RawParseOutput:
    """Parse an XLSX workbook in read_only streaming mode across all sheets."""
    try:
        wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
    except Exception as exc:
        raise DocumentParseError(f"Failed to open XLSX file: {exc}", code="corrupt_xlsx") from exc

    sections: list[str] = []
    tables: list[dict[str, Any]] = []
    warnings: list[str] = []

    try:
        sheet_names = list(wb.sheetnames)
        for sheet_name in sheet_names:
            ws = wb[sheet_name]
            rows_data: list[list[str]] = []
            truncated = False

            for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if row_idx >= MAX_XLSX_ROWS_PER_SHEET:
                    truncated = True
                    break
                cells = [_cell_to_str(c) for c in row]
                # Trim trailing empty cells
                while cells and not cells[-1]:
                    cells.pop()
                if any(cells):
                    rows_data.append(cells)

            if truncated:
                warnings.append(
                    f"Sheet '{sheet_name}' exceeded {MAX_XLSX_ROWS_PER_SHEET} rows and was truncated."
                )

            if not rows_data:
                continue

            max_cols = max(len(r) for r in rows_data)
            normalized = [r + [""] * (max_cols - len(r)) for r in rows_data]
            headers = normalized[0]
            body = normalized[1:]

            if options.extract_tables:
                tables.append(
                    {
                        "index": len(tables),
                        "location": f"sheet:{sheet_name}",
                        "headers": headers,
                        "rows": body,
                    }
                )

            md_tbl = render_markdown_table(headers, body)
            if md_tbl:
                sections.append(f"## Sheet: {sheet_name}\n\n{md_tbl}")

        final_md = normalize_markdown("\n\n".join(sections))
        status = "ok" if final_md or tables else "warning_empty"
        if status == "warning_empty":
            warnings.append("XLSX workbook contains no non-empty cells.")

        return RawParseOutput(
            fmt="xlsx",
            markdown=final_md,
            tables=tables,
            pages=max(1, len(sheet_names)),
            is_scanned_pdf=False,
            warnings=warnings,
            status=status,
        )
    finally:
        wb.close()
        gc.collect()
