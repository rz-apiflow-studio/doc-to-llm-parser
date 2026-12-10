"""Format detection and unified document parsing dispatcher."""

from __future__ import annotations

import zipfile
from pathlib import Path

from ..models import DocumentParseError, ParseOptions, RawParseOutput
from .docx_parser import parse_docx
from .pdf_parser import parse_pdf
from .pptx_parser import parse_pptx
from .text_parser import parse_csv, parse_html, parse_plain_text
from .xlsx_parser import parse_xlsx

_EXT_MAP = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".pptx": "pptx",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".html": "html",
    ".htm": "html",
    ".md": "md",
    ".markdown": "md",
    ".txt": "txt",
}

_MIME_MAP = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/csv": "csv",
    "application/csv": "csv",
    "text/html": "html",
    "application/xhtml+xml": "html",
    "text/markdown": "md",
    "text/plain": "txt",
}


def detect_format(file_path: Path, filename: str, content_type: str | None = None) -> str:
    """Detect document format using magic bytes, filename extension, and Content-Type."""
    header = b""
    try:
        with file_path.open("rb") as f:
            header = f.read(16)
    except OSError:
        pass

    # 1. Magic byte detection for PDF and Office Open XML (ZIP-based)
    if header.startswith(b"%PDF-"):
        return "pdf"

    if header.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                names = set(zf.namelist())
                if any(n.startswith("word/") for n in names):
                    return "docx"
                if any(n.startswith("ppt/") for n in names):
                    return "pptx"
                if any(n.startswith("xl/") for n in names):
                    return "xlsx"
        except zipfile.BadZipFile:
            pass

    # 2. Extension fallback
    ext = Path(filename or "").suffix.lower()
    if ext in _EXT_MAP:
        return _EXT_MAP[ext]

    # 3. Content-Type header fallback
    if content_type:
        mime = content_type.split(";", 1)[0].strip().lower()
        if mime in _MIME_MAP:
            return _MIME_MAP[mime]

    # 4. Lightweight HTML sniffing
    lower_head = header.lstrip().lower()
    if lower_head.startswith((b"<!doctype html", b"<html")):
        return "html"

    return "unknown"


def parse_file_path(
    file_path: Path,
    *,
    filename: str,
    content_type: str | None = None,
    options: ParseOptions | None = None,
) -> RawParseOutput:
    """Detect format and dispatch to the appropriate memory-safe parser."""
    opts = options or ParseOptions()

    # Empty file guard
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise DocumentParseError(f"Cannot read file: {exc}") from exc

    fmt = detect_format(file_path, filename, content_type)
    if size == 0:
        return RawParseOutput(
            fmt=fmt if fmt != "unknown" else "txt",
            markdown="",
            tables=[],
            pages=0,
            is_scanned_pdf=False,
            warnings=["File is empty (0 bytes)."],
            status="warning_empty",
        )

    if fmt == "pdf":
        return parse_pdf(file_path, opts)
    if fmt == "docx":
        return parse_docx(file_path, opts)
    if fmt == "pptx":
        return parse_pptx(file_path, opts)
    if fmt == "xlsx":
        return parse_xlsx(file_path, opts)
    if fmt == "csv":
        return parse_csv(file_path, opts)
    if fmt == "html":
        return parse_html(file_path, opts)
    if fmt in ("txt", "md"):
        return parse_plain_text(file_path, fmt=fmt)

    raise DocumentParseError(
        f"Unsupported document format for '{filename}'. Supported formats: PDF, DOCX, PPTX, XLSX, CSV, HTML, TXT, MD.",
        code="unsupported_format",
    )
