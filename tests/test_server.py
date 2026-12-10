"""Automated tests for Standby HTTP (/health, /parse) and MCP JSON-RPC (/mcp) endpoints."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from aiohttp import web

from src.billing import BillingManager
from src.server import create_app
from tests.conftest import to_base64


@pytest.fixture
async def standby_url():
    events: list[tuple[str, int]] = []

    async def fake_charge(*, event_name: str, count: int = 1) -> None:
        events.append((event_name, count))

    app = create_app(billing=BillingManager(charge_fn=fake_charge))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}", events
    await runner.cleanup()


@pytest.mark.asyncio
async def test_standby_health_and_readiness(standby_url) -> None:
    base_url, _ = standby_url
    async with httpx.AsyncClient() as client:
        r_health = await client.get(f"{base_url}/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        # Case-insensitive presence check even when header value is empty
        r_ready = await client.get(
            f"{base_url}/",
            headers={"X-Apify-Container-Server-Readiness-Probe": ""},
        )
        assert r_ready.status_code == 200
        assert r_ready.json()["status"] == "ready"


@pytest.mark.asyncio
async def test_standby_parse_base64_and_ssrf_rejection(standby_url, sample_docx: Path) -> None:
    base_url, events = standby_url
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{base_url}/parse",
            json={
                "filename": "sample.docx",
                "base64": to_base64(sample_docx),
                "enableChunking": True,
                "chunkSize": 200,
                "chunkOverlap": 40,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["format"] == "docx"
        assert len(data["tables"]) == 1
        assert len(data["chunks"]) >= 1
        assert ("document-parsed", 1) in events

        # SSRF URL must be rejected cleanly with HTTP 422
        ssrf_resp = await client.post(
            f"{base_url}/parse",
            json={"url": "http://169.254.169.254/latest/meta-data/"},
        )
        assert ssrf_resp.status_code == 422
        assert ssrf_resp.json()["status"] == "error"
        assert "blocked" in ssrf_resp.json()["error"].lower()


@pytest.mark.asyncio
async def test_standby_invalid_numeric_params_return_400(standby_url) -> None:
    """P0-3 regression guard: invalid numeric params return 400 (never 500)."""
    base_url, _ = standby_url
    async with httpx.AsyncClient() as client:
        r1 = await client.post(
            f"{base_url}/parse",
            json={"filename": "a.txt", "base64": "aGVsbG8=", "chunkSize": "not-an-int"},
        )
        assert r1.status_code == 400
        assert "chunkSize" in r1.json()["error"]

        r2 = await client.post(
            f"{base_url}/parse",
            json={"filename": "a.txt", "base64": "aGVsbG8=", "maxPages": True},
        )
        assert r2.status_code == 400
        assert "maxPages" in r2.json()["error"]

        r3 = await client.post(
            f"{base_url}/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "parse_document",
                    "arguments": {"filename": "a.txt", "base64": "aGVsbG8=", "chunkOverlap": "bad"},
                },
            },
        )
        assert r3.status_code == 400
        assert r3.json()["error"]["code"] == -32602


@pytest.mark.asyncio
async def test_standby_payload_too_large_returns_413() -> None:
    """P0-3 regression guard: body exceeding client_max_size returns HTTP 413 (not 400)."""
    app = create_app(client_max_size=1024)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        async with httpx.AsyncClient() as client:
            big_body = json.dumps({"filename": "big.txt", "base64": "A" * 2048})
            r_parse = await client.post(
                f"http://127.0.0.1:{port}/parse",
                content=big_body,
                headers={"Content-Type": "application/json"},
            )
            assert r_parse.status_code == 413

            r_mcp = await client.post(
                f"http://127.0.0.1:{port}/mcp",
                content=big_body,
                headers={"Content-Type": "application/json"},
            )
            assert r_mcp.status_code == 413
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_standby_concurrency_semaphore_limits_parallel_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    """P0-3 regression guard: asyncio.Semaphore(2) caps concurrent document parses."""
    active = 0
    peak = 0

    async def slow_parse(*_args, **_kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.08)
        active -= 1
        return {
            "source": "base64://t.txt",
            "filename": "t.txt",
            "status": "ok",
            "format": "txt",
            "markdown": "ok",
            "tables": [],
            "chunks": [],
            "metadata": {"pages": 1, "isScannedPdf": False, "warnings": [], "processingMs": 1},
            "error": None,
        }

    monkeypatch.setattr("src.server.process_base64_document", slow_parse)

    app = create_app(max_concurrency=2)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        async with httpx.AsyncClient() as client:
            payload = {"filename": "t.txt", "base64": "aGVsbG8="}
            responses = await asyncio.gather(
                *[client.post(f"http://127.0.0.1:{port}/parse", json=payload) for _ in range(5)]
            )
            assert all(r.status_code == 200 for r in responses)
            assert peak <= 2
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_mcp_initialize_tools_list_and_tools_call(standby_url, sample_pdf: Path) -> None:
    base_url, events = standby_url
    async with httpx.AsyncClient() as client:
        # 1. initialize
        r_init = await client.post(
            f"{base_url}/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert r_init.status_code == 200
        init_json = r_init.json()
        assert init_json["result"]["serverInfo"]["name"] == "doc-to-llm-parser"

        # 2. tools/list
        r_list = await client.post(
            f"{base_url}/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        assert r_list.status_code == 200
        tools = r_list.json()["result"]["tools"]
        assert any(t["name"] == "parse_document" for t in tools)

        # 3. tools/call
        r_call = await client.post(
            f"{base_url}/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "parse_document",
                    "arguments": {
                        "filename": "sample.pdf",
                        "base64": to_base64(sample_pdf),
                        "enableChunking": True,
                        "chunkSize": 300,
                        "chunkOverlap": 50,
                    },
                },
            },
        )
        assert r_call.status_code == 200
        call_res = r_call.json()["result"]
        assert call_res["isError"] is False
        parsed = json.loads(call_res["content"][0]["text"])
        assert parsed["status"] == "ok"
        assert parsed["metadata"]["pages"] == 3
        assert len(parsed["chunks"]) >= 1
        assert ("document-parsed", 1) in events
