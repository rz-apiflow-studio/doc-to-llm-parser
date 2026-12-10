"""Memory-safe PDF parser powered by PyMuPDF (fitz), with table extraction and scanned PDF detection."""

from __future__ import annotations

import gc
from pathlib import Path
from typing import Any

import pymupdf

from ..models import (
    MAX_PDF_PAGES,
    SCANNED_PDF_MIN_CHARS_PER_PAGE,
    DocumentParseError,
    ParseOptions,
    RawParseOutput,
    normalize_markdown,
    render_markdown_table,
)


def _clean_table_matrix(raw_rows: list[list[Any]]) -> tuple[list[str], list[list[str]]]:
    """Normalize extracted PyMuPDF table cells into headers and string rows."""
    cleaned_rows: list[list[str]] = []
    for row in raw_rows:
        if row is None:
            continue
        cells = [("" if cell is None else " ".join(str(cell).split())) for cell in row]
        if any(cells):
            cleaned_rows.append(cells)

    if not cleaned_rows:
        return [], []

    headers = cleaned_rows[0]
    body = cleaned_rows[1:]
    return headers, body


def parse_pdf(file_path: Path, options: ParseOptions) -> RawParseOutput:
    """Parse a PDF file page-by-page while keeping memory strictly bounded."""
    try:
        doc = pymupdf.open(str(file_path))
    except Exception as exc:
        raise DocumentParseError(f"Failed to open PDF (corrupted or invalid format): {exc}", code="corrupt_pdf") from exc

    warnings: list[str] = []
    tables: list[dict[str, Any]] = []
    markdown_parts: list[str] = []

    try:
        if doc.is_encrypted:
            # Some PDFs are encrypted with an empty user password (print/copy restrictions only)
            auth_ok = False
            try:
                auth_ok = bool(doc.authenticate(""))
            except Exception:
                auth_ok = False
            if not auth_ok:
                raise DocumentParseError(
                    "PDF is password-protected/encrypted and cannot be parsed without a password.",
                    code="encrypted_pdf",
                )

        total_pages = len(doc)
        if total_pages == 0:
            return RawParseOutput(
                fmt="pdf",
                markdown="",
                tables=[],
                pages=0,
                is_scanned_pdf=False,
                warnings=["PDF contains 0 pages."],
                status="warning_empty",
            )

        page_limit = min(options.max_pages, MAX_PDF_PAGES)
        pages_to_process = min(total_pages, page_limit)
        if total_pages > page_limit:
            warnings.append(
                f"PDF has {total_pages} pages; truncated to {page_limit} pages to guarantee 512MB memory safety."
            )

        total_non_ws_chars = 0
        total_images = 0

        for page_idx in range(pages_to_process):
            page = doc.load_page(page_idx)
            page_num = page_idx + 1
            try:
                page_text = page.get_text("text") or ""
                non_ws_len = len("".join(page_text.split()))
                total_non_ws_chars += non_ws_len

                # Fast image count without decoding image pixel data
                try:
                    total_images += len(page.get_images(full=False))
                except Exception:
                    pass

                page_md_chunks: list[str] = []
                if pages_to_process > 1:
                    page_md_chunks.append(f"## Page {page_num}")

                stripped_text = normalize_markdown(page_text)
                if stripped_text:
                    page_md_chunks.append(stripped_text)

                if options.extract_tables:
                    try:
                        table_finder = page.find_tables()
                        found_tables = getattr(table_finder, "tables", None) or []
                    except Exception:
                        found_tables = []

                    for tbl in found_tables:
                        try:
                            matrix = tbl.extract()
                        except Exception:
                            continue
                        headers, body = _clean_table_matrix(matrix or [])
                        if not headers and not body:
                            continue

                        tables.append(
                            {
                                "index": len(tables),
                                "location": f"page {page_num}",
                                "headers": headers,
                                "rows": body,
                            }
                        )
                        md_tbl = render_markdown_table(headers, body)
                        if md_tbl:
                            page_md_chunks.append(md_tbl)

                if page_md_chunks:
                    markdown_parts.append("\n\n".join(page_md_chunks))
            finally:
                del page
                if (page_idx + 1) % 10 == 0:
                    gc.collect()

        avg_chars_per_page = total_non_ws_chars / max(1, pages_to_process)
        is_scanned = avg_chars_per_page < SCANNED_PDF_MIN_CHARS_PER_PAGE and total_images > 0

        if is_scanned:
            warnings.append(
                "Detected scanned or image-only PDF (average < 30 extractable characters/page with embedded images). "
                "OCR is intentionally omitted for speed and low memory usage. No document-parsed fee was charged. "
                "For scanned images, receipts, or OCR extraction, try our companion OCR Actor: "
                "https://apify.com/apiflow-studio/image-ocr-mcp"
            )
            return RawParseOutput(
                fmt="pdf",
                markdown=normalize_markdown("\n\n".join(markdown_parts)),
                tables=tables,
                pages=pages_to_process,
                is_scanned_pdf=True,
                warnings=warnings,
                status="warning_scanned_pdf",
            )

        final_md = normalize_markdown("\n\n".join(markdown_parts))
        status = "ok" if final_md or tables else "warning_empty"
        if status == "warning_empty":
            warnings.append("PDF contains no extractable text or tables.")

        return RawParseOutput(
            fmt="pdf",
            markdown=final_md,
            tables=tables,
            pages=pages_to_process,
            is_scanned_pdf=False,
            warnings=warnings,
            status=status,
        )
    finally:
        doc.close()
        gc.collect()
