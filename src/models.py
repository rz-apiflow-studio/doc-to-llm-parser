"""Shared constants, data structures, and exceptions."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Hard safety limits for 512MB RAM operation
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_PDF_PAGES = 300
MAX_XLSX_ROWS_PER_SHEET = 50_000
MAX_CSV_ROWS = 50_000
SCANNED_PDF_MIN_CHARS_PER_PAGE = 30
DEFAULT_TIMEOUT_SECONDS = 30
MAX_REDIRECTS = 5

# PPE Billing thresholds
FREE_PAGES_INCLUDED = 20
EXTRA_PAGES_STEP = 20


class ParserBaseError(Exception):
    """Base error with a machine-readable error code."""

    def __init__(self, message: str, code: str = "parse_error") -> None:
        super().__init__(message)
        self.code = code


class SSRFBlockedError(ParserBaseError):
    """Raised when a URL targets a forbidden scheme or private/internal network."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="ssrf_blocked")


class InvalidURLError(ParserBaseError):
    """Raised when a URL is syntactically invalid or missing a host."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="invalid_url")


class FileTooLargeError(ParserBaseError):
    """Raised when a downloaded or decoded file exceeds MAX_FILE_SIZE_BYTES."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="file_too_large")


class DownloadError(ParserBaseError):
    """Raised when fetching a remote URL fails."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="download_error")


class DocumentParseError(ParserBaseError):
    """Raised when a document cannot be parsed (corrupted, encrypted, unsupported)."""

    def __init__(self, message: str, code: str = "document_parse_error") -> None:
        super().__init__(message, code=code)


@dataclass
class ParseOptions:
    """Configuration options for parsing a single document."""

    extract_tables: bool = True
    enable_chunking: bool = False
    chunk_size: int = 1000
    chunk_overlap: int = 200
    max_pages: int = MAX_PDF_PAGES
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        self.max_pages = max(1, min(int(self.max_pages), MAX_PDF_PAGES))
        self.chunk_size = max(100, min(int(self.chunk_size), 32000))
        self.chunk_overlap = max(0, min(int(self.chunk_overlap), self.chunk_size - 1))
        self.timeout_seconds = max(5, min(int(self.timeout_seconds), 120))


@dataclass
class RawParseOutput:
    """Intermediate output returned by format-specific parsers."""

    fmt: str
    markdown: str
    tables: list[dict[str, Any]] = field(default_factory=list)
    pages: int = 1
    is_scanned_pdf: bool = False
    warnings: list[str] = field(default_factory=list)
    status: str = "ok"


def estimate_tokens(text: str) -> int:
    """Fast, zero-dependency LLM token estimate (~4 chars per token)."""
    if not text:
        return 0
    return max(1, round(len(text) / 4))


def normalize_markdown(text: str) -> str:
    """Normalize line endings, strip null bytes, and collapse excessive blank lines."""
    if not text:
        return ""
    cleaned = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    # Strip trailing spaces on each line
    cleaned = "\n".join(line.rstrip() for line in cleaned.split("\n"))
    # Collapse 3+ consecutive newlines into 2
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def escape_md_cell(value: Any) -> str:
    """Escape a cell value for safe rendering inside a Markdown table."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("|", "\\|")


def render_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    """Render headers and rows as a clean GFM Markdown table."""
    if not headers and not rows:
        return ""
    col_count = max(
        len(headers),
        max((len(r) for r in rows), default=0),
    )
    if col_count == 0:
        return ""

    norm_headers = [escape_md_cell(headers[i] if i < len(headers) else "") for i in range(col_count)]
    lines = [
        "| " + " | ".join(norm_headers) + " |",
        "| " + " | ".join(["---"] * col_count) + " |",
    ]
    for row in rows:
        norm_row = [escape_md_cell(row[i] if i < len(row) else "") for i in range(col_count)]
        lines.append("| " + " | ".join(norm_row) + " |")
    return "\n".join(lines)


def build_document_result(
    *,
    source: str,
    filename: str,
    raw: RawParseOutput,
    chunks: list[dict[str, Any]],
    processing_ms: int,
) -> dict[str, Any]:
    """Assemble the standardized output dictionary for Dataset / HTTP / MCP."""
    md = normalize_markdown(raw.markdown)
    char_count = len(md)
    tokens = estimate_tokens(md)

    return {
        "source": source,
        "filename": filename,
        "status": raw.status,
        "format": raw.fmt,
        "markdown": md,
        "tables": raw.tables,
        "chunks": chunks,
        "metadata": {
            "format": raw.fmt,
            "pages": raw.pages,
            "charCount": char_count,
            "estimatedTokens": tokens,
            "tableCount": len(raw.tables),
            "chunkCount": len(chunks),
            "isScannedPdf": raw.is_scanned_pdf,
            "warnings": raw.warnings,
            "processingMs": max(0, int(processing_ms)),
        },
        "error": None,
    }


def build_error_result(
    *,
    source: str,
    filename: str,
    error_message: str,
    processing_ms: int,
    fmt: str = "unknown",
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Assemble a standardized error result without crashing the Actor."""
    return {
        "source": source,
        "filename": filename,
        "status": "error",
        "format": fmt,
        "markdown": "",
        "tables": [],
        "chunks": [],
        "metadata": {
            "format": fmt,
            "pages": 0,
            "charCount": 0,
            "estimatedTokens": 0,
            "tableCount": 0,
            "chunkCount": 0,
            "isScannedPdf": False,
            "warnings": warnings or [],
            "processingMs": max(0, int(processing_ms)),
        },
        "error": error_message,
    }
