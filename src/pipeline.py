"""Unified document parsing pipeline for both Batch and Standby HTTP/MCP modes."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from .billing import BillingManager
from .chunker import chunk_markdown
from .models import (
    MAX_FILE_SIZE_BYTES,
    ParseOptions,
    ParserBaseError,
    build_document_result,
    build_error_result,
)
from .parsers import parse_file_path
from .security import FetchedFile, decode_base64_to_tempfile, download_url_to_tempfile


async def _parse_fetched_file(
    fetched: FetchedFile,
    *,
    source: str,
    options: ParseOptions,
    start_time: float,
    billing: BillingManager | None = None,
) -> dict[str, Any]:
    try:
        raw = await asyncio.to_thread(
            parse_file_path,
            fetched.path,
            filename=fetched.filename,
            content_type=fetched.content_type,
            options=options,
        )

        chunks: list[dict[str, Any]] = []
        if options.enable_chunking and raw.markdown:
            chunks = chunk_markdown(
                raw.markdown,
                chunk_size=options.chunk_size,
                chunk_overlap=options.chunk_overlap,
            )

        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        result = build_document_result(
            source=source,
            filename=fetched.filename,
            raw=raw,
            chunks=chunks,
            processing_ms=elapsed_ms,
        )
        if billing is not None:
            await billing.charge_for_result(result)
        return result
    finally:
        fetched.cleanup()


async def process_url_document(
    url: str,
    *,
    options: ParseOptions | None = None,
    billing: BillingManager | None = None,
    max_bytes: int = MAX_FILE_SIZE_BYTES,
    skip_ssrf_check: bool = False,
) -> dict[str, Any]:
    """Download a document from URL (with SSRF defense & 50MB cap) and parse it."""
    opts = options or ParseOptions()
    start = time.perf_counter()
    source_str = str(url or "").strip()

    try:
        fetched = await download_url_to_tempfile(
            source_str,
            max_bytes=max_bytes,
            timeout_seconds=opts.timeout_seconds,
            skip_ssrf_check=skip_ssrf_check,
        )
        return await _parse_fetched_file(
            fetched,
            source=source_str,
            options=opts,
            start_time=start,
            billing=billing,
        )
    except ParserBaseError as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return build_error_result(
            source=source_str,
            filename=source_str.rsplit("/", 1)[-1] or "document",
            error_message=str(exc),
            processing_ms=elapsed_ms,
        )
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return build_error_result(
            source=source_str,
            filename=source_str.rsplit("/", 1)[-1] or "document",
            error_message=f"Unexpected error: {exc}",
            processing_ms=elapsed_ms,
        )


async def process_base64_document(
    b64_data: str,
    *,
    filename: str = "inline_document",
    content_type: str | None = None,
    options: ParseOptions | None = None,
    billing: BillingManager | None = None,
    max_bytes: int = MAX_FILE_SIZE_BYTES,
) -> dict[str, Any]:
    """Decode an inline Base64 document (<= 50MB) and parse it."""
    opts = options or ParseOptions()
    start = time.perf_counter()
    source_str = f"base64://{filename or 'inline_document'}"

    try:
        fetched = decode_base64_to_tempfile(
            b64_data,
            filename=filename,
            content_type=content_type,
            max_bytes=max_bytes,
        )
        return await _parse_fetched_file(
            fetched,
            source=source_str,
            options=opts,
            start_time=start,
            billing=billing,
        )
    except ParserBaseError as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return build_error_result(
            source=source_str,
            filename=filename or "inline_document",
            error_message=str(exc),
            processing_ms=elapsed_ms,
        )
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return build_error_result(
            source=source_str,
            filename=filename or "inline_document",
            error_message=f"Unexpected error: {exc}",
            processing_ms=elapsed_ms,
        )
