"""Main Apify Actor entrypoint supporting both Batch and Standby HTTP/MCP modes."""

from __future__ import annotations

import asyncio
import gc
import logging
import os
from typing import Any

from apify import Actor

from .billing import BillingManager
from .models import MAX_PDF_PAGES, ParseOptions
from .pipeline import process_base64_document, process_url_document
from .server import run_standby_server

logger = logging.getLogger(__name__)

DEFAULT_STANDBY_PORT = 4321


def resolve_standby_port() -> int:
    """Resolve Standby server port: ACTOR_STANDBY_PORT -> APIFY_CONTAINER_PORT -> 4321."""
    raw = os.environ.get("ACTOR_STANDBY_PORT") or os.environ.get("APIFY_CONTAINER_PORT")
    if raw:
        try:
            port = int(raw)
            if 1 <= port <= 65535:
                return port
        except ValueError:
            pass
    return DEFAULT_STANDBY_PORT


async def _run_batch(actor_input: dict[str, Any], billing: BillingManager) -> None:
    urls = actor_input.get("urls") or []
    files = actor_input.get("files") or []

    if not isinstance(urls, list):
        urls = [urls]
    if not isinstance(files, list):
        files = []

    options = ParseOptions(
        extract_tables=bool(actor_input.get("extractTables", True)),
        enable_chunking=bool(actor_input.get("enableChunking", False)),
        chunk_size=int(actor_input.get("chunkSize", 1000)),
        chunk_overlap=int(actor_input.get("chunkOverlap", 200)),
        max_pages=int(actor_input.get("maxPages", MAX_PDF_PAGES)),
        timeout_seconds=int(actor_input.get("timeoutSeconds", 30)),
    )

    if not urls and not files:
        Actor.log.warning("No 'urls' or 'files' provided in input. Nothing to parse.")
        return

    # Process sequentially to keep peak RAM strictly within 512MB
    for raw_url in urls:
        url = str(raw_url).strip()
        if not url:
            continue
        Actor.log.info("Parsing URL: %s", url)
        result = await process_url_document(url, options=options, billing=billing)
        await Actor.push_data(result)
        gc.collect()

    for idx, item in enumerate(files):
        if not isinstance(item, dict):
            continue
        filename = str(item.get("filename") or f"inline_file_{idx + 1}")
        b64 = item.get("base64")
        content_type = item.get("contentType")
        Actor.log.info("Parsing inline Base64 file: %s", filename)
        result = await process_base64_document(
            "" if b64 is None else str(b64),
            filename=filename,
            content_type=content_type,
            options=options,
            billing=billing,
        )
        await Actor.push_data(result)
        gc.collect()


async def main() -> None:
    """Apify Actor lifecycle entry point."""
    async with Actor:
        billing = BillingManager(charge_fn=Actor.charge)
        await billing.charge_actor_start()

        is_standby = os.environ.get("APIFY_META_ORIGIN", "").upper() == "STANDBY"
        if is_standby:
            port = resolve_standby_port()
            Actor.log.info("Starting Actor in Standby HTTP + MCP mode on port %d", port)
            await run_standby_server(port=port, billing=billing)
        else:
            actor_input = await Actor.get_input() or {}
            await _run_batch(actor_input, billing)


if __name__ == "__main__":
    asyncio.run(main())
