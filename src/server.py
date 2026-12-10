"""Standby HTTP + MCP JSON-RPC 2.0 server powered by aiohttp."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from aiohttp import web

from . import __version__
from .billing import BillingManager
from .models import MAX_PDF_PAGES, ParseOptions
from .pipeline import process_base64_document, process_url_document

logger = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2024-11-05"
DEFAULT_MAX_CONCURRENCY = 2
DEFAULT_CLIENT_MAX_SIZE = 72 * 1024 * 1024  # ~72MB to accommodate 50MB Base64 (~67MB encoded)
PARSE_SEMAPHORE_KEY = web.AppKey("parse_semaphore", asyncio.Semaphore)

MCP_TOOLS = [
    {
        "name": "parse_document",
        "description": (
            "Parse a PDF, DOCX, PPTX, XLSX, CSV, HTML, TXT, or Markdown document from a public URL "
            "or Base64 payload into clean LLM-ready Markdown, structured JSON tables, and optional RAG chunks."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Public HTTP/HTTPS URL of the document to parse (max 50 MB).",
                },
                "base64": {
                    "type": "string",
                    "description": "Base64-encoded document content (raw or data URI, max 50 MB decoded).",
                },
                "filename": {
                    "type": "string",
                    "description": "Filename with extension (recommended when using base64 input).",
                },
                "contentType": {
                    "type": "string",
                    "description": "Optional MIME type hint.",
                },
                "extractTables": {
                    "type": "boolean",
                    "default": True,
                    "description": "Extract structured JSON tables.",
                },
                "enableChunking": {
                    "type": "boolean",
                    "default": False,
                    "description": "Split Markdown into RAG chunks.",
                },
                "chunkSize": {
                    "type": "integer",
                    "default": 1000,
                    "description": "Target chunk size in characters.",
                },
                "chunkOverlap": {
                    "type": "integer",
                    "default": 200,
                    "description": "Overlap between consecutive chunks in characters.",
                },
                "maxPages": {
                    "type": "integer",
                    "default": MAX_PDF_PAGES,
                    "description": "Max PDF pages to process (capped at 300).",
                },
            },
        },
    }
]


def _parse_int_field(payload: dict[str, Any], key: str, default: int) -> int:
    val = payload.get(key, default)
    if val is None:
        return default
    if isinstance(val, bool):
        raise ValueError(f"Field '{key}' must be an integer, got boolean.")
    try:
        return int(val)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Field '{key}' must be a valid integer, got {val!r}.") from exc


def _options_from_payload(payload: dict[str, Any]) -> ParseOptions:
    return ParseOptions(
        extract_tables=bool(payload.get("extractTables", True)),
        enable_chunking=bool(payload.get("enableChunking", False)),
        chunk_size=_parse_int_field(payload, "chunkSize", 1000),
        chunk_overlap=_parse_int_field(payload, "chunkOverlap", 200),
        max_pages=_parse_int_field(payload, "maxPages", MAX_PDF_PAGES),
        timeout_seconds=_parse_int_field(payload, "timeoutSeconds", 30),
    )


async def _execute_parse_request(
    payload: dict[str, Any],
    billing: BillingManager | None,
    semaphore: asyncio.Semaphore,
) -> tuple[int, dict[str, Any]]:
    url = payload.get("url")
    b64 = payload.get("base64")

    if not url and b64 is None:
        return 400, {"error": "Provide either 'url' or 'base64' in the request payload."}

    try:
        options = _options_from_payload(payload)
    except ValueError as exc:
        return 400, {"error": str(exc)}

    async with semaphore:
        if url:
            result = await process_url_document(str(url), options=options, billing=billing)
        else:
            result = await process_base64_document(
                str(b64),
                filename=str(payload.get("filename") or "inline_document"),
                content_type=payload.get("contentType"),
                options=options,
                billing=billing,
            )

    status_code = 200 if result.get("status") != "error" else 422
    return status_code, result


def _jsonrpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def create_app(
    billing: BillingManager | None = None,
    *,
    max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
    client_max_size: int = DEFAULT_CLIENT_MAX_SIZE,
) -> web.Application:
    """Create the aiohttp Standby HTTP + MCP JSON-RPC web application."""
    app = web.Application(client_max_size=client_max_size)
    parse_semaphore = asyncio.Semaphore(max(1, int(max_concurrency)))
    app[PARSE_SEMAPHORE_KEY] = parse_semaphore

    async def handle_root(request: web.Request) -> web.Response:
        # Case-insensitive header presence check (even if header value is empty string)
        if "x-apify-container-server-readiness-probe" in request.headers:
            return web.json_response({"status": "ready"}, status=200)
        return web.json_response(
            {
                "service": "doc-to-llm-parser",
                "version": __version__,
                "endpoints": {
                    "health": "GET /health",
                    "parse": "POST /parse",
                    "mcp": "POST /mcp",
                },
            }
        )

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "service": "doc-to-llm-parser",
                "version": __version__,
            }
        )

    async def handle_parse(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
        except web.HTTPRequestEntityTooLarge:
            return web.json_response({"error": "Request payload too large."}, status=413)
        except Exception:
            return web.json_response({"error": "Invalid JSON request body."}, status=400)

        if not isinstance(payload, dict):
            return web.json_response({"error": "Request body must be a JSON object."}, status=400)

        status_code, result = await _execute_parse_request(payload, billing, parse_semaphore)
        return web.json_response(result, status=status_code)

    async def handle_mcp(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except web.HTTPRequestEntityTooLarge:
            return web.json_response(
                _jsonrpc_error(None, -32600, "Request payload too large."),
                status=413,
            )
        except Exception:
            return web.json_response(_jsonrpc_error(None, -32700, "Parse error: invalid JSON"), status=400)

        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0" or "method" not in body:
            return web.json_response(
                _jsonrpc_error(
                    body.get("id") if isinstance(body, dict) else None,
                    -32600,
                    "Invalid JSON-RPC 2.0 request",
                ),
                status=400,
            )

        req_id = body.get("id")
        method = str(body.get("method"))
        params = body.get("params") or {}

        if method == "initialize":
            return web.json_response(
                _jsonrpc_result(
                    req_id,
                    {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "serverInfo": {
                            "name": "doc-to-llm-parser",
                            "version": __version__,
                        },
                        "capabilities": {
                            "tools": {"listChanged": False},
                        },
                    },
                )
            )

        if method == "notifications/initialized":
            return web.Response(status=202)

        if method == "ping":
            return web.json_response(_jsonrpc_result(req_id, {}))

        if method == "tools/list":
            return web.json_response(_jsonrpc_result(req_id, {"tools": MCP_TOOLS}))

        if method == "tools/call":
            if not isinstance(params, dict):
                return web.json_response(_jsonrpc_error(req_id, -32602, "Invalid params"), status=400)

            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if tool_name != "parse_document":
                return web.json_response(
                    _jsonrpc_error(req_id, -32601, f"Unknown tool '{tool_name}'"),
                    status=404,
                )
            if not isinstance(arguments, dict):
                return web.json_response(_jsonrpc_error(req_id, -32602, "Tool arguments must be an object"), status=400)

            status_code, result = await _execute_parse_request(arguments, billing, parse_semaphore)
            if status_code == 400:
                return web.json_response(
                    _jsonrpc_error(req_id, -32602, result.get("error", "Invalid params")),
                    status=400,
                )

            is_error = status_code >= 400 or result.get("status") == "error"
            return web.json_response(
                _jsonrpc_result(
                    req_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(result, ensure_ascii=False),
                            }
                        ],
                        "isError": is_error,
                    },
                )
            )

        return web.json_response(_jsonrpc_error(req_id, -32601, f"Method not found: {method}"), status=404)

    app.router.add_get("/", handle_root)
    app.router.add_get("/health", handle_health)
    app.router.add_post("/parse", handle_parse)
    app.router.add_post("/mcp", handle_mcp)
    return app


async def run_standby_server(port: int, billing: BillingManager | None = None) -> None:
    """Start the Standby HTTP/MCP server and run until cancelled."""
    app = create_app(billing=billing)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=port)
    await site.start()
    logger.info("Standby HTTP/MCP server listening on 0.0.0.0:%d", port)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
