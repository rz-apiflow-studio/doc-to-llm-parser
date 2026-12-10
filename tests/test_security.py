"""Automated security tests: SSRF defense, IP pinning (DNS rebinding), redirect blocking, 50MB caps."""

from __future__ import annotations

import socket
from contextlib import asynccontextmanager

import pytest
from aiohttp import web

from src.models import FileTooLargeError, InvalidURLError, SSRFBlockedError
from src.pipeline import process_url_document
from src.security import (
    ValidatedTarget,
    decode_base64_to_tempfile,
    download_url_to_tempfile,
    resolve_and_validate_url,
    validate_url_ssrf,
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1/secret.pdf",
        "http://localhost/admin",
        "http://[::1]/internal",
        "http://10.0.0.1/private.docx",
        "http://172.16.0.5/internal.xlsx",
        "http://192.168.1.10/router.html",
        "http://100.64.0.1/cgnat.pdf",
        "http://0.0.0.0/zero.pdf",
    ],
)
async def test_ssrf_blocks_loopback_and_private_ips(blocked_url: str) -> None:
    with pytest.raises(SSRFBlockedError):
        await validate_url_ssrf(blocked_url)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metadata_url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://169.254.169.254/computeMetadata/v1/",
        "http://metadata.google.internal/computeMetadata/v1/",
    ],
)
async def test_ssrf_blocks_cloud_metadata_169_254(metadata_url: str) -> None:
    with pytest.raises(SSRFBlockedError):
        await validate_url_ssrf(metadata_url)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_scheme_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/file.pdf",
        "gopher://127.0.0.1:6379/_INFO",
        "javascript:alert(1)",
    ],
)
async def test_ssrf_blocks_non_http_schemes(bad_scheme_url: str) -> None:
    with pytest.raises(SSRFBlockedError):
        await validate_url_ssrf(bad_scheme_url)


@pytest.mark.asyncio
async def test_invalid_url_handled_gracefully() -> None:
    with pytest.raises(InvalidURLError):
        await validate_url_ssrf("http:///missing-host.pdf")

    result = await process_url_document("not-a-valid-url")
    assert result["status"] == "error"
    assert result["error"] is not None


@pytest.mark.asyncio
async def test_ssrf_dns_pinning_eliminates_toctou(monkeypatch: pytest.MonkeyPatch) -> None:
    """P0-2 regression guard: verify httpx connects to pinned IP with Host & TLS sni_hostname."""
    def fake_getaddrinfo(host, port, type=0):
        assert host == "docs.example.com"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr("src.security.socket.getaddrinfo", fake_getaddrinfo)

    target = await resolve_and_validate_url("https://docs.example.com/reports/q1.pdf?v=2")
    assert target.pinned_ip == "93.184.216.34"
    assert target.pinned_url == "https://93.184.216.34/reports/q1.pdf?v=2"
    assert target.host_header == "docs.example.com"

    captured: dict = {}

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "text/plain"}

        async def aiter_bytes(self, chunk_size: int = 65536):
            yield b"pinned-ok"

    @asynccontextmanager
    async def fake_stream(self, method, url, headers=None, extensions=None):
        captured["method"] = method
        captured["url"] = url
        captured["headers"] = headers
        captured["extensions"] = extensions
        yield FakeResponse()

    monkeypatch.setattr("src.security.httpx.AsyncClient.stream", fake_stream)

    fetched = await download_url_to_tempfile("https://docs.example.com/reports/q1.pdf?v=2")
    try:
        assert captured["url"] == "https://93.184.216.34/reports/q1.pdf?v=2"
        assert captured["headers"] == {"Host": "docs.example.com"}
        assert captured["extensions"] == {"sni_hostname": "docs.example.com"}
        assert fetched.filename == "q1.pdf"
        assert fetched.path.read_bytes() == b"pinned-ok"
    finally:
        fetched.cleanup()


@pytest.mark.asyncio
async def test_ssrf_rejects_mixed_public_and_private_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject DNS responses that mix a public IP with a private/metadata IP."""
    def fake_getaddrinfo(host, port, type=0):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port)),
        ]

    monkeypatch.setattr("src.security.socket.getaddrinfo", fake_getaddrinfo)
    with pytest.raises(SSRFBlockedError):
        await resolve_and_validate_url("https://rebind.attacker.example/doc.pdf")


@pytest.mark.asyncio
async def test_streaming_download_blocks_over_50mb_limit() -> None:
    """Verify streaming download aborts immediately when streamed bytes exceed max_bytes."""
    limit_bytes = 256 * 1024  # 256 KB test cap exercising the exact same 50MB streaming guard

    async def big_stream(_request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(status=200, headers={"Content-Type": "application/pdf"})
        await resp.prepare(_request)
        chunk = b"A" * 65536
        for _ in range(10):  # 640 KB > 256 KB without Content-Length header
            await resp.write(chunk)
        await resp.write_eof()
        return resp

    app = web.Application()
    app.router.add_get("/huge.pdf", big_stream)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        with pytest.raises(FileTooLargeError):
            await download_url_to_tempfile(
                f"http://127.0.0.1:{port}/huge.pdf",
                max_bytes=limit_bytes,
                skip_ssrf_check=True,
            )
    finally:
        await runner.cleanup()


def test_base64_blocks_over_50mb() -> None:
    # ~52 MB of base64-encoded length (> 50MB decoded) rejected before decoding
    oversized_b64 = "A" * (70 * 1024 * 1024)
    with pytest.raises(FileTooLargeError):
        decode_base64_to_tempfile(oversized_b64, filename="huge.pdf")


@pytest.mark.asyncio
async def test_redirect_to_metadata_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify HTTP redirects pointing to 169.254.169.254 are blocked on the redirect hop."""
    async def redirect_handler(_request: web.Request) -> web.Response:
        raise web.HTTPFound(location="http://169.254.169.254/latest/meta-data/")

    app = web.Application()
    app.router.add_get("/start", redirect_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    real_resolve = resolve_and_validate_url

    async def selective_resolve(url: str) -> ValidatedTarget:
        if url.startswith(f"http://127.0.0.1:{port}/start"):
            return ValidatedTarget(
                url=url,
                scheme="http",
                hostname="127.0.0.1",
                port=port,
                pinned_ip="127.0.0.1",
                host_header=f"127.0.0.1:{port}",
                pinned_url=url,
            )
        return await real_resolve(url)

    monkeypatch.setattr("src.security.resolve_and_validate_url", selective_resolve)

    try:
        with pytest.raises(SSRFBlockedError):
            await download_url_to_tempfile(f"http://127.0.0.1:{port}/start")
    finally:
        await runner.cleanup()
